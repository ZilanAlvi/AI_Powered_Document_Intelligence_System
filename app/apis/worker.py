from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from app.apis.services import jobs
from app.db import repository
from app.reporting.report import process_document
from app.security import public_error


logger = logging.getLogger(__name__)

POLL_SECONDS = float(os.getenv("WORKER_POLL_SECONDS", "2"))
WORKER_PROCESSES = max(1, int(os.getenv("WORKER_PROCESSES", "1")))
WORKER_NAME = os.getenv("WORKER_NAME", "worker")
HEARTBEAT_SECONDS = 30
RECOVERY_INTERVAL_SECONDS = 60


class JobWorker:
    def __init__(self, pool, concurrency: int | None = None):
        self.pool = pool
        self.concurrency = max(1, concurrency or int(os.getenv("WORKER_CONCURRENCY", "1")))
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._last_recovery = 0.0
        self._recovery_lock = threading.Lock()
        self.current_jobs: dict[str, dict] = {}


    def start(self):
        self._stop.clear()
        self._recover_stale(force=True)

        for number in range(self.concurrency):
            thread = threading.Thread(
                target=self._loop, name=f"job-worker-{number + 1}", daemon=True
            )
            thread.start()
            self._threads.append(thread)

        logger.info("Job worker started (%d thread(s)).", self.concurrency)

    def stop(self, timeout: float = 10.0):
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout)
        self._threads.clear()

    @property
    def alive(self) -> bool:
        return any(thread.is_alive() for thread in self._threads)


    def _loop(self):
        while not self._stop.is_set():
            try:
                self._recover_stale()
                job = self._claim()
            except Exception:
                logger.exception("Could not read the job queue; retrying.")
                self._stop.wait(POLL_SECONDS * 5)
                continue

            if job is None:
                self._stop.wait(POLL_SECONDS)
                continue

            self._run(job)

    def _recover_stale(self, force: bool = False):
        with self._recovery_lock:
            if not force and time.monotonic() - self._last_recovery < RECOVERY_INTERVAL_SECONDS:
                return
            self._last_recovery = time.monotonic()

        with self.pool.connection() as conn:
            count = jobs.recover_stale(conn)

        if count:
            logger.warning("Re-queued %d job(s) left running by a stopped worker.", count)

    def _claim(self) -> dict | None:
        with self.pool.connection() as conn:
            return jobs.claim_next(conn)

    def _run(self, job: dict):
        job_id, document_id = job["id"], job["document_id"]
        key = str(job_id)
        self.current_jobs[key] = {"job_id": key, "document_id": str(document_id),
                                  "started": time.time()}

        beating = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat, args=(job_id, beating), daemon=True
        )
        heartbeat.start()

        def on_stage(stage: str):
            self.current_jobs[key]["stage"] = stage
            with self.pool.connection() as conn:
                jobs.set_stage(conn, job_id, stage)

        ok, error, failed_stage = False, None, None
        started = time.perf_counter()

        try:
            with self.pool.connection() as conn:
                row = conn.execute(
                    "select storage_path, filename from documents where id = %s",
                    (document_id,),
                ).fetchone()

            if row is None:
                raise LookupError(f"Document {document_id} no longer exists.")

            path = Path(row[0] or "")

            if not row[0] or not path.is_file():
                failed_stage = "ingestion"
                raise FileNotFoundError(f"Stored file is missing: {row[0]}")

            logger.info("Job %s: processing %s (attempt %d/%d).",
                        job_id, row[1], job["attempt"], job["max_attempts"])

            with self.pool.connection() as conn:
                report = process_document(path, conn, document_id,
                                          job_id=job_id, on_stage=on_stage)

            ok = report.get("status") != "ERROR"
            error = report.get("error")
            failed_stage = report.get("failed_stage")

        except Exception as exc:
            logger.exception("Job %s crashed.", job_id)
            error = public_error(f"{type(exc).__name__}: {exc}")
            failed_stage = failed_stage or "worker"

        finally:
            beating.set()
            self.current_jobs.pop(key, None)

        try:
            with self.pool.connection() as conn:
                outcome = jobs.finish_job(conn, job, ok, error, failed_stage)
                if outcome != "succeeded":
                    repository.add_event(
                        conn, document_id, "job", "failed",
                        time.perf_counter() - started,
                        {"error": error, "stage": failed_stage, "outcome": outcome,
                         "attempt": job["attempt"]},
                        job_id=job_id,
                    )
        except Exception:
            logger.exception("Could not record the result of job %s.", job_id)
            return

        logger.info("Job %s: %s in %.1fs.", job_id, outcome, time.perf_counter() - started)

    def _heartbeat(self, job_id, done: threading.Event):
        while not done.wait(HEARTBEAT_SECONDS):
            try:
                with self.pool.connection() as conn:
                    jobs.heartbeat(conn, job_id)
            except Exception:
                logger.warning("Heartbeat failed for job %s.", job_id, exc_info=True)


class WorkerProcesses:
    RESTART_DELAYS = (2, 5, 15, 30, 60)

    def __init__(self, count: int):
        self.count = count
        self.slots: list[dict] = []
        self._stop = threading.Event()
        self._monitor: threading.Thread | None = None

    def _spawn(self, slot: dict):
        env = os.environ.copy()
        env.update({"WORKER_NAME": slot["name"], "WORKER_PROCESSES": "1", "PYTHONUNBUFFERED": "1",
                    PARENT_PID_ENV: str(os.getpid())})
        slot["process"] = subprocess.Popen([sys.executable, "-m", "app.apis.worker", "--child"], env=env,
                                           stdin=subprocess.DEVNULL)
        slot["started"] = time.time()
        logger.info("Started %s (pid %d).", slot["name"], slot["process"].pid)

    def start(self) -> "WorkerProcesses":
        self._stop.clear()
        self.slots = [{"name": f"worker-{number + 1}", "restarts": 0, "next_start": 0.0}
                      for number in range(self.count)]
        for slot in self.slots:
            self._spawn(slot)
        self._monitor = threading.Thread(target=self._watch, name="worker-supervisor", daemon=True)
        self._monitor.start()
        logger.info("%d worker processes started (each with its own OCR engine).", self.count)
        return self

    def _watch(self):
        while not self._stop.wait(2):
            for slot in self.slots:
                process = slot.get("process")
                if process is None or process.poll() is None:
                    continue
                if not slot["next_start"]:
                    quick = time.time() - slot["started"] > 120
                    if quick:
                        slot["restarts_in_a_row"] = 0
                    delay = self.RESTART_DELAYS[min(slot.get("restarts_in_a_row", 0), len(self.RESTART_DELAYS) - 1)]
                    slot["next_start"] = time.time() + delay
                    logger.warning("%s exited with code %s; restarting in %ds.", slot["name"], process.returncode, delay)
                elif time.time() >= slot["next_start"]:
                    slot["restarts"] += 1
                    slot["restarts_in_a_row"] = slot.get("restarts_in_a_row", 0) + 1
                    slot["next_start"] = 0.0
                    self._spawn(slot)

    def stop(self, timeout: float = 15.0):
        self._stop.set()
        for slot in self.slots:
            process = slot.get("process")
            if process is not None and process.poll() is None:
                process.terminate()
        for slot in self.slots:
            process = slot.get("process")
            if process is None:
                continue
            try:
                process.wait(timeout)
            except subprocess.TimeoutExpired:
                process.kill()

    @property
    def alive(self) -> bool:
        return any(slot.get("process") is not None and slot["process"].poll() is None for slot in self.slots)

    def status(self) -> list[dict]:
        return [{"name": slot["name"],
                 "pid": slot["process"].pid if slot.get("process") else None,
                 "alive": bool(slot.get("process")) and slot["process"].poll() is None,
                 "restarts": slot["restarts"]}
                for slot in self.slots]


PARENT_PID_ENV = "WORKER_PARENT_PID"


def wait_for_process_exit(pid: int, poll_seconds: float = 2.0):
    # Not via a stdin pipe: on Windows a blocked stdin read stalls DLL loads and froze the workers.
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        SYNCHRONIZE, INFINITE = 0x00100000, 0xFFFFFFFF

        handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return
        try:
            kernel32.WaitForSingleObject(handle, INFINITE)
        finally:
            kernel32.CloseHandle(handle)
        return

    while os.getppid() == pid:
        time.sleep(poll_seconds)


def _stop_when_parent_exits(worker: JobWorker):
    parent = os.getenv(PARENT_PID_ENV)
    if not parent or not parent.isdigit():
        return

    def watch():
        wait_for_process_exit(int(parent))
        logger.warning("%s: supervisor exited; stopping.", WORKER_NAME)
        worker.stop()

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def _run_single(child: bool = False):
    from app.apis.deps import close_pool, open_pool

    worker = JobWorker(open_pool())
    worker.start()
    if child:
        _stop_when_parent_exits(worker)
    try:
        while worker.alive:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Stopping %s...", WORKER_NAME)
    finally:
        worker.stop()
        close_pool()


def main():
    parser = argparse.ArgumentParser(description="Process queued documents.")
    parser.add_argument("--processes", type=int, default=WORKER_PROCESSES,
                        help="worker processes, each with its own OCR engine (default WORKER_PROCESSES or 1)")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format=f"%(asctime)s | %(levelname)s | {WORKER_NAME} | %(name)s | %(message)s")

    if args.child or args.processes <= 1:
        _run_single(child=args.child)
        return

    supervisor = WorkerProcesses(args.processes).start()
    try:
        while not supervisor._stop.is_set():
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Stopping %d worker processes...", args.processes)
    finally:
        supervisor.stop()


if __name__ == "__main__":
    main()
