"""
System evaluation on the labeled dataset (Task 7).

Runs the REAL system end to end: the API in its own process, background
workers as separate processes, the shared PostgreSQL queue, OCR, Gemini
extraction, validation, storage and search indexing. Each round uploads
the whole dataset in one bulk request (as a user would during a big
upload) and waits until every document is processed.

    python -m app.evaluation.evaluate                   # rounds with 1, 2 and 4 workers
    python -m app.evaluation.evaluate --workers 1       # one round (accuracy only)
    python -m app.evaluation.evaluate --limit 10        # quick check on 10 files

Reported (app/evaluation/reports/):
  * extraction accuracy per field, overall, per format, line items
    (from the first round; later rounds show run-to-run agreement)
  * validation status accuracy (PASSED / NEEDS REVIEW / FAILED)
  * processing time per stage and end to end (median, p95)
  * document success rate and failure rate (+ retries, error messages)
  * throughput per worker count (documents per minute under bulk upload)
  * extraction precision, recall, F1 and hallucination rate
  * chat (RAG) on 40 labeled questions, asked through POST /ask while the
    first round's documents are in the database: context precision, context
    recall, answer faithfulness (LLM judge, JUDGE_API_KEY) and answer
    correctness (see app/evaluation/metrics/)

Isolation: test documents are named evaltest_* and are deleted after each
round; real documents are never touched. Before starting it refuses to
run when another worker would compete for the queue (the API on
localhost:8000 running its in-process worker, or real jobs waiting).

Settings used for the run (only for the processes it starts):
  RUN_WORKER=false             the API process does not process jobs
  JOB_RETRY_DELAY_SECONDS=5    retries after 5 s instead of 30 s, so
                               failing files do not stretch the run
  RATE_LIMIT_ENABLED=false     the evaluation's own API is not rate-limited
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx

from app.db.repository import connect
from app.evaluation import metrics
from app.evaluation.common import (
    REPORTS_DIR, WORK_DIR, cleanup_test_documents, foreign_active_jobs,
)
from app.evaluation.dataset.generate import FILES_DIR, LABELS_PATH, PREFIX
from app.evaluation.dataset.generate import main as generate_dataset
from app.evaluation.dataset.questions import QUESTIONS_PATH
from app.evaluation.dataset.questions import main as generate_questions
from app.evaluation.metrics.correctness import answer as correctness
from app.evaluation.metrics.faithfulness import judge
from app.evaluation.metrics.faithfulness.extraction import extraction_faithfulness
from app.evaluation.metrics.precision import context as context_precision
from app.evaluation.metrics.precision.extraction import extraction_precision
from app.evaluation.metrics.recall import context as context_recall
from app.evaluation.metrics.recall.extraction import extraction_recall, f1

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STAGES = ["ingestion", "extraction", "validation", "storage", "indexing"]
DONE = {"completed", "failed"}


class Cancelled(Exception):
    pass


class PreflightError(RuntimeError):
    def __init__(self, problems: list[str]):
        super().__init__(" ".join(problems))
        self.problems = problems


def _emit(progress, event: str, **data):
    if progress is not None:
        try:
            progress(event, **data)
        except Exception:
            pass


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def log(message: str):
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def free_port(preferred: int) -> int:
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def child_env(upload_dir: Path) -> dict:
    env = os.environ.copy()
    env.update({
        "RUN_WORKER": "false",
        "RATE_LIMIT_ENABLED": "false",
        "UPLOAD_DIR": str(upload_dir),
        "JOB_RETRY_DELAY_SECONDS": "5",
        "WORKER_POLL_SECONDS": "0.5",
        "WORKER_CONCURRENCY": "1",
        "WORKER_PROCESSES": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTHONWARNINGS": "ignore",
    })
    return env


def start(command: list[str], env: dict, log_path: Path) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(log_path, "w", encoding="utf-8")
    return subprocess.Popen(command, cwd=PROJECT_ROOT, env=env, stdout=handle,
                            stderr=subprocess.STDOUT)


def stop(processes: list[subprocess.Popen]):
    for process in processes:
        if process.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                               capture_output=True, check=False)
            else:
                process.terminate()
    for process in processes:
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()


def wait_for_api(base: str, process: subprocess.Popen, seconds: int = 90):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The API process exited; see app/evaluation/.work/logs/api.log")
        try:
            if httpx.get(f"{base}/health", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError("The API did not become healthy in time.")


def preflight(force: bool):
    problems = []

    try:
        health = httpx.get("http://localhost:8000/health", timeout=3).json()
        if (health.get("worker") or {}).get("mode") == "in-process":
            problems.append(
                "The API on localhost:8000 runs an in-process worker that would take "
                "evaluation jobs. Stop it (Ctrl+C) or start it with RUN_WORKER=false."
            )
    except (httpx.HTTPError, ValueError):
        pass

    with connect() as conn:
        busy = foreign_active_jobs(conn)
    if busy:
        problems.append(
            f"Real documents are being processed ({busy}); the evaluation workers would "
            "pick them up and the timing would be distorted. Wait until they finish."
        )

    if problems and not force:
        raise PreflightError(problems)
    for problem in problems:
        log(f"WARNING (ignored with --force): {problem}")


def upload_files(client: httpx.Client, files: list[Path], batch: int | None = None,
                 progress=None, cancel=None) -> dict:
    if not batch:
        result = upload_all(client, files)
        _emit(progress, "upload", uploaded=len(files), total=len(files),
              rejected=result.get("rejected", 0))
        return result

    merged = {"queued": 0, "duplicates": 0, "rejected": 0, "documents": []}
    for start_index in range(0, len(files), batch):
        _check_cancel(cancel)
        part = upload_all(client, files[start_index:start_index + batch])
        for key in ("queued", "duplicates", "rejected"):
            merged[key] += part.get(key, 0)
        merged["documents"] += part["documents"]
        _emit(progress, "upload", uploaded=min(len(files), start_index + batch), total=len(files),
              rejected=merged["rejected"])
    return merged


def upload_all(client: httpx.Client, files: list[Path]) -> dict:
    handles = [open(path, "rb") for path in files]
    try:
        response = client.post(
            "/documents", params={"force": "true"},
            files=[("files", (path.name, handle)) for path, handle in zip(files, handles)],
            timeout=600,
        )
    finally:
        for handle in handles:
            handle.close()
    if response.status_code not in (200, 202, 400):
        raise RuntimeError(f"Upload failed: {response.status_code} {response.text[:300]}")
    return response.json()


def wait_until_done(client: httpx.Client, ids: set[str], timeout_minutes: float,
                    progress=None, cancel=None) -> dict:
    deadline = time.time() + timeout_minutes * 60
    last_report = 0.0
    while True:
        _check_cancel(cancel)
        statuses = {}
        offset = 0
        while True:
            listing = client.get("/documents", params={"filename": PREFIX, "limit": 200, "offset": offset}).json()
            statuses.update({item["id"]: item["status"] for item in listing["items"] if item["id"] in ids})
            offset += 200
            if offset >= listing.get("total", 0):
                break
        counts = Counter(statuses.values())
        _emit(progress, "processing", total=len(ids), counts=dict(counts))
        if all(status in DONE for status in statuses.values()) and len(statuses) == len(ids):
            log(f"  all {len(ids)} done: {dict(counts)}")
            return statuses
        if time.time() - last_report > 20:
            log(f"  progress: {dict(counts)}")
            last_report = time.time()
        if time.time() > deadline:
            log(f"  TIMEOUT after {timeout_minutes} min: {dict(counts)}")
            return statuses
        time.sleep(2)


def collect(client: httpx.Client, document_id: str, status: str) -> dict:
    detail = client.get(f"/documents/{document_id}").json()
    result = None
    if status == "completed":
        response = client.get(f"/documents/{document_id}/result")
        if response.status_code == 200:
            result = response.json()
    return {"detail": detail, "result": result}


def run_round(base: str, workers: int, files: list[Path], env: dict,
              timeout_minutes: float, progress=None, cancel=None, upload_batch: int | None = None) -> dict:
    log(f"Round with {workers} worker process(es): starting workers")
    worker_processes = [
        start([sys.executable, "-m", "app.apis.worker"], env,
              WORK_DIR / "logs" / f"worker{workers}_{number + 1}.log")
        for number in range(workers)
    ]
    try:
        with httpx.Client(base_url=base, timeout=60) as client:
            log(f"  uploading {len(files)} files" + (f" in batches of {upload_batch}" if upload_batch else " in one request"))
            _emit(progress, "phase", phase="uploading", workers=workers)
            started = time.time()
            upload = upload_files(client, files, upload_batch, progress, cancel)
            upload_seconds = time.time() - started
            accepted = {item["document_id"]: item["filename"]
                        for item in upload["documents"] if item.get("document_id")}
            log(f"  upload took {upload_seconds:.1f}s: {upload['queued']} queued, "
                f"{upload['rejected']} rejected")

            _emit(progress, "phase", phase="processing", workers=workers)
            statuses = wait_until_done(client, set(accepted), timeout_minutes, progress, cancel)
            wall = time.time() - started
            _emit(progress, "phase", phase="collecting results", workers=workers)

            documents = {}
            for document_id, filename in accepted.items():
                documents[filename] = {
                    "document_id": document_id,
                    "status": statuses.get(document_id, "missing"),
                    **collect(client, document_id, statuses.get(document_id, "")),
                }
            rejected = {item["filename"]: item.get("error")
                        for item in upload["documents"] if item["status"] == "rejected"}
    finally:
        stop(worker_processes)

    return {"workers": workers, "upload_seconds": upload_seconds, "wall_seconds": wall,
            "documents": documents, "rejected": rejected}


def _time(value):
    return datetime.fromisoformat(value) if value else None


def stage_durations(events: list[dict]) -> dict:
    durations = {}
    for event in events:
        if event["stage"] in STAGES and event["status"] == "succeeded" and event["duration_ms"] is not None:
            durations[event["stage"]] = event["duration_ms"] / 1000
    return durations


def label_for(filename: str, labels: dict) -> dict:
    label = labels.get(filename) or labels.get(filename.removeprefix(PREFIX))
    if label:
        return label
    return {"file": filename, "kind": "uploaded", "format": filename.rsplit(".", 1)[-1].lower(),
            "variant": "uploaded", "layout": None, "scenario": None, "expected_outcome": None,
            "expected_status": None, "expected": None}


def analyse_round(round_data: dict, labels: dict) -> dict:
    rows, scores, status_pairs = [], [], []
    starts, ends = [], []

    for filename, doc in round_data["documents"].items():
        label = label_for(filename, labels)
        job = doc["detail"].get("job") or {}
        queued, began, finished = (_time(job.get(key)) for key in ("queued_at", "started_at", "finished_at"))
        events = doc["detail"].get("events") or []
        first_queue = min((_time(e["at"]) for e in events if e["stage"] == "queue"), default=queued)
        if first_queue:
            starts.append(first_queue)
        if finished:
            ends.append(finished)

        row = {
            "file": filename, "kind": label["kind"], "format": label["format"],
            "variant": label["variant"], "scenario": label["scenario"],
            "expected_outcome": label["expected_outcome"],
            "outcome": "processed" if doc["status"] == "completed" else doc["status"],
            "attempts": job.get("attempt"),
            "error": (doc["detail"].get("error_message") or job.get("error")),
            "failed_stage": next((e["stage"] for e in reversed(events) if e["status"] == "failed"
                                  and e["stage"] in STAGES), None),
            "processing_seconds": (finished - began).total_seconds() if finished and began else None,
            "latency_seconds": (finished - first_queue).total_seconds() if finished and first_queue else None,
            **{f"{stage}_seconds": value for stage, value in stage_durations(events).items()},
        }

        if doc["result"] and label.get("expected"):
            score = metrics.score_document(metrics.predicted_values(doc["result"]), label["expected"])
            score["file"] = filename
            score["format"] = label["format"]
            score["kind"] = label["kind"]
            scores.append(score)
            row["fields_correct"] = f"{score['fields_correct']}/{score['fields_scored']}"
            row["wrong_fields"] = ", ".join(name for name, item in score["fields"].items() if not item["correct"])
            if score["line_items"]:
                row["line_items_correct"] = (f"{score['line_items']['correct_items']}/"
                                             f"{score['line_items']['expected']}")
        if doc["result"]:
            row["status"] = doc["result"].get("status")
            if label.get("expected_status"):
                status_pairs.append((label["expected_status"], row["status"]))
        rows.append(row)

    for filename, error in round_data["rejected"].items():
        label = label_for(filename, labels)
        rows.append({"file": filename, "kind": label.get("kind"), "format": label.get("format"),
                     "variant": label.get("variant"), "scenario": label.get("scenario"),
                     "expected_outcome": label.get("expected_outcome"), "outcome": "rejected",
                     "error": error})

    accepted = [row for row in rows if row["outcome"] != "rejected"]
    valid = [row for row in accepted if row["kind"] in ("generated", "real", "labeled")]
    with_expected_outcome = [row for row in rows if row.get("expected_outcome")]
    span = (max(ends) - min(starts)).total_seconds() if starts and ends else None
    processed = sum(row["outcome"] == "processed" for row in accepted)

    by_format = defaultdict(list)
    for score in scores:
        by_format[score["format"]].append(score)

    extracted = [{"file": filename, "predicted": metrics.predicted_values(doc["result"]),
                  "expected": label_for(filename, labels)["expected"]}
                 for filename, doc in round_data["documents"].items()
                 if doc["result"] and label_for(filename, labels).get("expected")]
    counts = metrics.count_outcomes(extracted)
    precision = extraction_precision(counts=counts)
    recall = extraction_recall(counts=counts)
    extraction_pr = {
        "documents": len(extracted),
        "precision": precision,
        "recall": recall,
        "f1": f1(precision["overall"]["precision"], recall["overall"]["recall"]),
        "f1_per_field": {name: f1(precision["per_field"][name]["precision"], recall["per_field"][name]["recall"])
                         for name in metrics.FIELDS},
        "line_items_f1": f1(precision["line_items"]["precision"], recall["line_items"]["recall"]),
        "faithfulness": extraction_faithfulness(extracted),
    }

    return {
        "workers": round_data["workers"],
        "rows": rows,
        "scores": scores,
        "extraction": extraction_pr,
        "field_accuracy": metrics.field_accuracy(scores),
        "field_accuracy_generated": metrics.field_accuracy([s for s in scores if s["kind"] == "generated"]),
        "field_accuracy_by_format": {fmt: metrics.field_accuracy(items)["_overall"]
                                     for fmt, items in sorted(by_format.items())},
        "line_items": metrics.line_item_accuracy(scores),
        "status_accuracy": metrics.ratio(sum(a == b for a, b in status_pairs), len(status_pairs)),
        "status_confusion": Counter(f"{a} -> {b}" for a, b in status_pairs),
        "outcomes": {
            "uploaded": len(rows),
            "rejected_at_upload": len(rows) - len(accepted),
            "accepted": len(accepted),
            "processed": processed,
            "failed": sum(row["outcome"] == "failed" for row in accepted),
            "unfinished": sum(row["outcome"] not in ("processed", "failed") for row in accepted),
            "success_rate": metrics.ratio(processed, len(accepted)),
            "failure_rate": metrics.ratio(sum(row["outcome"] == "failed" for row in accepted), len(accepted)),
            "valid_invoices": len(valid),
            "valid_invoice_success_rate": metrics.ratio(
                sum(row["outcome"] == "processed" for row in valid), len(valid)),
            "expected_outcome_match": metrics.ratio(
                sum(row["outcome"] == row["expected_outcome"] for row in with_expected_outcome),
                len(with_expected_outcome)),
            "retried_documents": sum((row.get("attempts") or 0) > 1 for row in accepted),
        },
        "timing": {
            **{stage: metrics.timing_stats([row.get(f"{stage}_seconds") for row in accepted
                                            if row["outcome"] == "processed"]) for stage in STAGES},
            "processing": metrics.timing_stats([row["processing_seconds"] for row in accepted
                                                if row["outcome"] == "processed"]),
            "latency_upload_to_done": metrics.timing_stats([row["latency_seconds"] for row in accepted
                                                            if row["outcome"] == "processed"]),
        },
        "timing_by_format": {
            fmt: metrics.timing_stats([row["processing_seconds"] for row in accepted
                                       if row["format"] == fmt and row["outcome"] == "processed"])
            for fmt in sorted({row["format"] for row in accepted})
        },
        "throughput": {
            "workers": round_data["workers"],
            "documents": len(accepted),
            "upload_seconds": round(round_data["upload_seconds"], 1),
            "processing_span_seconds": round(span, 1) if span else None,
            "documents_per_minute": round(len(accepted) / span * 60, 2) if span else None,
        },
        "errors": Counter(row["error"].split(":")[0] for row in accepted if row.get("error")
                          and row["outcome"] == "failed"),
    }


RATE_LIMITED = ("429", "rate", "quota", "resource_exhausted", "503", "unavailable")


def ask_question(base: str, question: dict, attempts: int = 3) -> dict:
    with httpx.Client(base_url=base, timeout=240) as client:
        for attempt in range(1, attempts + 1):
            started = time.time()
            response = client.post("/ask", json={"question": question["question"], "mode": "hybrid", "limit": 5})
            seconds = time.time() - started
            if response.status_code == 200:
                break
            limited = any(token in response.text.lower() for token in RATE_LIMITED)
            if not limited or attempt == attempts:
                return {"error": f"{response.status_code}: {response.text[:200]}", "seconds": seconds,
                        "attempts": attempt}
            time.sleep(15 * attempt)
        body = response.json()
        if body.get("conversation_id"):
            client.delete(f"/conversations/{body['conversation_id']}")
    return {"answer": body["answer"], "sources": body.get("sources") or [],
            "answer_source": body.get("answer_source"), "model": body.get("model"),
            "seconds": seconds, "attempts": attempt}


def judge_with_retry(answer: str, passages: list[dict], attempts: int = 4) -> dict:
    for attempt in range(1, attempts + 1):
        try:
            return judge.judge_faithfulness(answer, passages)
        except Exception as exc:
            limited = any(token in str(exc).lower() for token in RATE_LIMITED)
            if not limited or attempt == attempts:
                raise
            time.sleep(15 * attempt)


def run_rag(base: str, questions: list[dict], parallel: int = 2, progress=None, cancel=None) -> dict:
    import threading

    log(f"Chat evaluation: {len(questions)} questions through POST /ask")
    counter = {"asked": 0, "judged": 0}
    lock = threading.Lock()
    _emit(progress, "phase", phase="chat")
    _emit(progress, "chat", asked=0, judged=0, total=len(questions))

    def ask(question):
        _check_cancel(cancel)
        item = ask_question(base, question)
        with lock:
            counter["asked"] += 1
            _emit(progress, "chat", asked=counter["asked"], judged=counter["judged"], total=len(questions))
        return item

    with ThreadPoolExecutor(parallel) as pool:
        answers = list(pool.map(ask, questions))

    use_judge = judge.judge_configured()
    log(f"  judging faithfulness with {judge.judge_model()}" if use_judge
        else "  JUDGE_API_KEY not set: faithfulness is skipped")

    _emit(progress, "phase", phase="judging")

    def judged(item):
        _check_cancel(cancel)
        try:
            if not use_judge or "answer" not in item:
                return None
            try:
                return judge_with_retry(item["answer"], item["sources"])
            except Exception as exc:
                return {"faithfulness": None, "error": f"{type(exc).__name__}: {exc}", "claims": [],
                        "supported": 0, "total": 0}
        finally:
            with lock:
                counter["judged"] += 1
                _emit(progress, "chat", asked=counter["asked"], judged=counter["judged"], total=len(questions))

    with ThreadPoolExecutor(parallel) as pool:
        verdicts = list(pool.map(judged, answers))

    rows = []
    for question, item, verdict in zip(questions, answers, verdicts):
        passages = item.get("sources") or []
        answer = item.get("answer") or ""
        relevant = [PREFIX + name if not name.startswith(PREFIX) else name
                    for name in question.get("relevant_files") or []]
        expected = question.get("expected") or None
        rows.append({
            "id": question.get("id") or f"q{len(rows) + 1:02d}", "type": question.get("type") or "custom",
            "question": question["question"],
            "answer": answer, "error": item.get("error"), "answer_source": item.get("answer_source"),
            "model": item.get("model"), "attempts": item.get("attempts"),
            "seconds": round(item["seconds"], 2),
            "expected": expected,
            "retrieved_files": [context_precision.passage_file(passage) for passage in passages],
            "relevant_files": relevant,
            "context_precision": context_precision.context_precision(passages, relevant),
            "context_recall": context_recall.context_recall(passages, question.get("context_facts") or []),
            "correctness": (None if not expected else
                            correctness.answer_correctness(answer, expected) if answer
                            else {"correct": False, "score": 0.0, "kind": "error"}),
            "faithfulness": verdict,
        })

    types = [row["type"] for row in rows]
    by_type = {}
    for kind in dict.fromkeys(types):
        group = [row for row in rows if row["type"] == kind]
        by_type[kind] = {
            "questions": len(group),
            "context_precision": context_precision.summarize([r["context_precision"] for r in group])["context_precision"],
            "context_recall": context_recall.summarize([r["context_recall"] for r in group])["context_recall"],
            "faithfulness": judge.summarize([r["faithfulness"] for r in group])["faithfulness"],
            "correctness": correctness.summarize([r["correctness"] for r in group if r["correctness"]])["accuracy"],
        }

    return {
        "questions": len(rows),
        "errors": sum(1 for row in rows if row["error"]),
        "answered_by_fallback": sum(1 for row in rows if str(row.get("model") or "").startswith("fallback:")),
        "retried": sum(1 for row in rows if (row.get("attempts") or 1) > 1),
        "judge_model": judge.judge_model() if use_judge else None,
        "answer_model": os.getenv("ANSWER_MODEL") or os.getenv("LLM_MODEL"),
        "context_precision": context_precision.summarize([row["context_precision"] for row in rows]),
        "context_recall": context_recall.summarize([row["context_recall"] for row in rows]),
        "faithfulness": judge.summarize([row["faithfulness"] for row in rows]),
        "correctness": correctness.summarize([row["correctness"] for row in rows], types),
        "scored": {
            "context_precision": sum(1 for row in rows if row["context_precision"] is not None),
            "context_recall": sum(1 for row in rows if row["context_recall"] is not None),
            "correctness": sum(1 for row in rows if row["correctness"] is not None),
        },
        "by_type": by_type,
        "answer_seconds": metrics.timing_stats([row["seconds"] for row in rows]),
        "rows": rows,
    }


def agreement(first: dict, other: dict) -> float | None:
    left = {score["file"]: score for score in first["scores"]}
    same = total = 0
    for score in other["scores"]:
        base = left.get(score["file"])
        if not base:
            continue
        for name, item in score["fields"].items():
            if name in base["fields"]:
                total += 1
                same += base["fields"][name]["correct"] == item["correct"]
    return metrics.ratio(same, total)


def pct(value) -> str:
    return "–" if value is None else f"{value * 100:.1f}%"


def secs(stats: dict | None, key: str = "median") -> str:
    return "–" if not stats else f"{stats[key]:.2f}s"


def write_report(rounds: list[dict], labels: dict, started: datetime, path: Path, rag: dict | None = None):
    main = rounds[0]
    out = main["outcomes"]
    acc = main["field_accuracy"]
    lines_acc = main["line_items"]
    model = os.getenv("LLM_MODEL", "?")
    kinds = Counter(label["kind"] for label in labels.values())

    md = [
        "# Evaluation report",
        "",
        f"Run: {started:%Y-%m-%d %H:%M} · extraction model: `{model}` · "
        f"dataset: {len(labels)} files ({kinds['generated']} generated invoices, "
        f"{kinds['real']} real invoices, {kinds['broken']} broken / non-invoice files)",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Extraction accuracy (all scored fields) | **{pct(acc['_overall']['accuracy'])}** "
        f"({acc['_overall']['correct']}/{acc['_overall']['scored']}) |",
        f"| Documents with every field correct | {pct(acc['_documents_fully_correct']['accuracy'])} "
        f"({acc['_documents_fully_correct']['correct']}/{acc['_documents_fully_correct']['scored']}) |",
        f"| Line items fully correct | {pct(lines_acc['item_accuracy'])} "
        f"({lines_acc['items_correct']}/{max(lines_acc['items_expected'], lines_acc['items_predicted'])}) |",
        f"| Validation status correct | {pct(main['status_accuracy'])} |",
        f"| Document success rate (accepted files) | **{pct(out['success_rate'])}** "
        f"({out['processed']}/{out['accepted']}) |",
        f"| Failure rate (accepted files) | **{pct(out['failure_rate'])}** ({out['failed']}/{out['accepted']}) |",
        f"| Success rate on valid invoices | {pct(out['valid_invoice_success_rate'])} |",
        f"| Outcome as expected (incl. broken files) | {pct(out['expected_outcome_match'])} |",
        f"| Processing time per document (median / p95) | {secs(main['timing']['processing'])} / "
        f"{secs(main['timing']['processing'], 'p95')} |",
        f"| Throughput with {main['workers']} worker(s) | "
        f"{main['throughput']['documents_per_minute']} documents/min |",
        f"| Extraction precision / recall / F1 | {pct(main['extraction']['precision']['overall']['precision'])} / "
        f"{pct(main['extraction']['recall']['overall']['recall'])} / {pct(main['extraction']['f1'])} |",
        f"| Extraction hallucination rate | {pct(main['extraction']['faithfulness']['hallucination_rate'])} |",
    ]
    if rag:
        md += [
            f"| Chat: context precision / context recall | {pct(rag['context_precision']['context_precision'])} / "
            f"{pct(rag['context_recall']['context_recall'])} |",
            f"| Chat: faithfulness (judge `{rag['judge_model']}`) | {pct(rag['faithfulness']['faithfulness'])} |",
            f"| Chat: answer correctness | {pct(rag['correctness']['accuracy'])} "
            f"({rag['questions']} questions) |",
        ]
    md += [
        "",
        "## Extraction accuracy per field",
        "",
        "| Field | All documents | Generated invoices only |",
        "|---|---|---|",
    ]
    generated = main["field_accuracy_generated"]
    for name in metrics.FIELDS:
        md.append(f"| {name} | {pct(acc[name]['accuracy'])} ({acc[name]['correct']}/{acc[name]['scored']}) | "
                  f"{pct(generated[name]['accuracy'])} |")

    ex = main["extraction"]
    md += ["", "## Extraction precision, recall and hallucinations", "",
           f"Over the {ex['documents']} documents that produced a result. Precision: extracted values that are "
           "correct. Recall: printed values that were extracted correctly. Hallucination: values returned "
           "for fields the document does not have.", "",
           "| Field | Precision | Recall | F1 | Hallucination rate |", "|---|---|---|---|---|"]
    halluc = ex["faithfulness"]["per_field"]
    for name in metrics.FIELDS:
        md.append(f"| {name} | {pct(ex['precision']['per_field'][name]['precision'])} | "
                  f"{pct(ex['recall']['per_field'][name]['recall'])} | {pct(ex['f1_per_field'][name])} | "
                  f"{pct((halluc.get(name) or {}).get('hallucination_rate'))} |")
    md.append(f"| **all fields** | **{pct(ex['precision']['overall']['precision'])}** | "
              f"**{pct(ex['recall']['overall']['recall'])}** | **{pct(ex['f1'])}** | "
              f"**{pct(ex['faithfulness']['hallucination_rate'])}** |")
    md.append(f"| line items | {pct(ex['precision']['line_items']['precision'])} | "
              f"{pct(ex['recall']['line_items']['recall'])} | {pct(ex['line_items_f1'])} | "
              f"{pct(ex['faithfulness']['line_items']['invented_rate'])} invented |")
    if ex["faithfulness"]["examples"]:
        md += ["", "Invented values: " + "; ".join(
            f"{item['file']} {item['field']}={item['invented_value']}" for item in ex["faithfulness"]["examples"][:10])]

    if rag:
        md += ["", "## Chat (RAG) evaluation", "",
               f"{rag['questions']} labeled questions asked through `POST /ask` (answer model "
               f"`{rag['answer_model']}`, judge `{rag['judge_model']}`), {rag['errors']} request errors, "
               f"{rag.get('answered_by_fallback', 0)} answered by the fallback model, "
               f"{rag.get('retried', 0)} retried after a rate limit. "
               f"Answer time median {secs(rag['answer_seconds'])}, p95 {secs(rag['answer_seconds'], 'p95')}.", "",
               "| Metric | Score | How |", "|---|---|---|",
               f"| Context precision | {pct(rag['context_precision']['context_precision'])} | retrieved passages from "
               "the right document, rank-weighted (code) |",
               f"| Context recall | {pct(rag['context_recall']['context_recall'])} | needed facts present in the "
               f"retrieved passages ({rag['context_recall'].get('facts_found')}/{rag['context_recall'].get('facts')}) (code) |",
               f"| Faithfulness | {pct(rag['faithfulness']['faithfulness'])} | answer claims supported by the passages "
               f"({rag['faithfulness'].get('unsupported_claims', '–')} unsupported of "
               f"{rag['faithfulness'].get('claims', '–')}) (LLM judge) |",
               f"| Answer correctness | {pct(rag['correctness']['accuracy'])} | expected value in the answer (code) |",
               f"| Refusal accuracy | {pct(rag['correctness'].get('refusal_accuracy'))} | says \"not found\" "
               "instead of inventing (code) |",
               "", "| Question type | Questions | Context precision | Context recall | Faithfulness | Correct |",
               "|---|---|---|---|---|---|"]
        for kind, item in rag["by_type"].items():
            md.append(f"| {kind} | {item['questions']} | {pct(item['context_precision'])} | "
                      f"{pct(item['context_recall'])} | {pct(item['faithfulness'])} | {pct(item['correctness'])} |")
        problems = [row for row in rag["rows"] if (row["correctness"] and not row["correctness"]["correct"])
                    or (row["faithfulness"] and (row["faithfulness"].get("faithfulness") or 1) < 1)]
        if problems:
            md += ["", "### Questions with a wrong or unfaithful answer", "",
                   "| Question | Correct | Faithfulness | Answer | Unsupported claims |", "|---|---|---|---|---|"]
            for row in problems:
                unsupported = "; ".join(claim["claim"] for claim in (row["faithfulness"] or {}).get("claims", [])
                                        if not claim["supported"])
                answer = (row["answer"] or row["error"] or "").replace("\n", " ").replace("|", "/")[:160]
                verdict = "–" if not row["correctness"] else ("yes" if row["correctness"]["correct"] else "no")
                md.append(f"| {row['question']} | {verdict} | "
                          f"{pct((row['faithfulness'] or {}).get('faithfulness'))} | {answer} | "
                          f"{unsupported.replace('|', '/')[:140] or '–'} |")

    md += ["", "### By file format", "", "| Format | Field accuracy | Processing time (median) |", "|---|---|---|"]
    for fmt, value in main["field_accuracy_by_format"].items():
        md.append(f"| {fmt} | {pct(value['accuracy'])} ({value['correct']}/{value['scored']}) | "
                  f"{secs(main['timing_by_format'].get(fmt))} |")

    md += ["", "### Line items", "",
           f"- Documents with the right number of line items: {pct(lines_acc['count_correct'])}",
           f"- Items expected / extracted / fully correct: {lines_acc['items_expected']} / "
           f"{lines_acc['items_predicted']} / {lines_acc['items_correct']}",
           "- Per column: " + ", ".join(f"{name} {pct(value)}"
                                        for name, value in lines_acc["field_accuracy"].items()),
           "", "### Validation status (expected -> actual)", ""]
    md += [f"- {pair}: {count}" for pair, count in sorted(main["status_confusion"].items())]

    md += ["", "## Processing time (successful documents, first round)", "",
           "| Stage | Median | p95 | Max |", "|---|---|---|---|"]
    for stage in STAGES + ["processing", "latency_upload_to_done"]:
        stats = main["timing"].get(stage)
        label = {"processing": "**whole pipeline (one document)**",
                 "latency_upload_to_done": "upload -> done (includes queue wait)"}.get(stage, stage)
        md.append(f"| {label} | {secs(stats)} | {secs(stats, 'p95')} | {secs(stats, 'max')} |")

    md += ["", "## Success and failure", "",
           f"- Uploaded {out['uploaded']} files: {out['rejected_at_upload']} rejected at upload, "
           f"{out['accepted']} accepted.",
           f"- Accepted: {out['processed']} processed, {out['failed']} failed, "
           f"{out['unfinished']} unfinished; {out['retried_documents']} needed a retry.",
           "", "| File | Expected | Outcome | Failed stage | Attempts | Error |", "|---|---|---|---|---|---|"]
    for row in main["rows"]:
        if row["outcome"] != "processed" or row["expected_outcome"] != "processed":
            md.append(f"| {row['file']} | {row['expected_outcome']} | {row['outcome']} | "
                      f"{row.get('failed_stage') or '–'} | {row.get('attempts') or '–'} | "
                      f"{(row.get('error') or '–')[:110]} |")

    md += ["", "## Bulk upload / throughput", "",
           "| Worker processes | Documents | Upload request | Processing span | Documents/min | "
           "Median latency | p95 latency | Failed | Field accuracy | Agreement with round 1 |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for item in rounds:
        t = item["throughput"]
        md.append(
            f"| {item['workers']} | {t['documents']} | {t['upload_seconds']}s | "
            f"{t['processing_span_seconds']}s | {t['documents_per_minute']} | "
            f"{secs(item['timing']['latency_upload_to_done'])} | "
            f"{secs(item['timing']['latency_upload_to_done'], 'p95')} | {item['outcomes']['failed']} | "
            f"{pct(item['field_accuracy']['_overall']['accuracy'])} | "
            f"{'–' if item is main else pct(agreement(main, item))} |")

    md += ["", "## Documents with extraction errors (first round)", "",
           "| File | Format | Fields correct | Wrong fields | Line items correct |", "|---|---|---|---|---|"]
    for row in main["rows"]:
        if row.get("wrong_fields"):
            md.append(f"| {row['file']} | {row['format']}/{row['variant']} | {row['fields_correct']} | "
                      f"{row['wrong_fields']} | {row.get('line_items_correct', '–')} |")

    md += ["", "## Method", "",
           "- The dataset is generated by `app/evaluation/dataset/generate.py` (fixed seed) with the "
           "printed values as labels; the two real invoices are labeled by hand. Fields the document "
           "itself leaves ambiguous are not scored.",
           "- Each round uploads all files in ONE request to the real API and runs N worker processes "
           "on the PostgreSQL job queue; nothing is mocked. Accuracy, status and timing come from the "
           "first round; later rounds measure throughput and how consistent the results are.",
           "- Field rules: see `app/evaluation/metrics.py` (text case/punctuation-insensitive, numbers "
           "within 0.01, any valid reading of a date, missing values must stay empty).",
           "- Retries were set to 5 s (instead of 30 s) for this run so that failing files do not "
           "dominate the wall time.",
           "- Per-document details: `results.json` and `documents.csv` next to this report."]

    path.write_text("\n".join(md) + "\n", encoding="utf-8")


def write_csv(rows: list[dict], path: Path):
    columns = ["file", "kind", "format", "variant", "scenario", "expected_outcome", "outcome", "status",
               "fields_correct", "wrong_fields", "line_items_correct", "attempts", "failed_stage",
               "processing_seconds", "latency_seconds"] + [f"{stage}_seconds" for stage in STAGES] + ["error"]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: (round(value, 3) if isinstance(value, float) else value)
                             for key, value in row.items()})


def run_evaluation(files: list[Path], labels: dict, questions: list[dict] | None,
                   worker_counts: list[int], *, progress=None, cancel=None, force: bool = False,
                   timeout_minutes: float = 45, port: int = 8765, upload_batch: int | None = None,
                   inputs: dict | None = None) -> str | None:
    preflight(force)

    started = datetime.now()
    upload_dir = WORK_DIR / "uploads"
    env = child_env(upload_dir)
    port = free_port(port)
    base = f"http://127.0.0.1:{port}"

    with connect() as conn:
        removed = cleanup_test_documents(conn, upload_dir)
    if removed:
        log(f"Removed {removed} leftover test document(s) from an earlier run.")

    _emit(progress, "phase", phase="starting")
    log(f"Starting the API on port {port} (no in-process worker)")
    api = start([sys.executable, "-m", "uvicorn", "app.apis.main:app", "--port", str(port),
                 "--log-level", "warning"], env, WORK_DIR / "logs" / "api.log")
    rounds = []
    rag = None
    try:
        wait_for_api(base, api)
        for number, workers in enumerate(worker_counts, start=1):
            _check_cancel(cancel)
            _emit(progress, "round", round=number, rounds=len(worker_counts), workers=workers)
            data = run_round(base, workers, files, env, timeout_minutes, progress, cancel, upload_batch)
            rounds.append(analyse_round(data, labels))
            log(f"  round done: {rounds[-1]['outcomes']['processed']} processed, "
                f"{rounds[-1]['outcomes']['failed']} failed, "
                f"{rounds[-1]['throughput']['documents_per_minute']} documents/min")
            if len(rounds) == 1 and questions:
                rag = run_rag(base, questions, progress=progress, cancel=cancel)
                log(f"  chat: correctness {rag['correctness']['accuracy']}, faithfulness "
                    f"{rag['faithfulness']['faithfulness']}, context precision "
                    f"{rag['context_precision']['context_precision']}, context recall "
                    f"{rag['context_recall']['context_recall']}")
            with connect() as conn:
                cleanup_test_documents(conn, upload_dir)
    finally:
        stop([api])
        with connect() as conn:
            cleanup_test_documents(conn, upload_dir)
        log("Test documents removed from the database.")

    if not rounds:
        return None

    _emit(progress, "phase", phase="writing the report")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / "evaluation_report.md"
    write_report(rounds, {name: label_for(name, labels) for name in (path.name for path in files)},
                 started, report_path, rag)
    write_csv(rounds[0]["rows"], REPORTS_DIR / "documents.csv")
    (REPORTS_DIR / "results.json").write_text(
        json.dumps({"started": started.isoformat(timespec="seconds"), "model": os.getenv("LLM_MODEL"),
                    "inputs": inputs or {},
                    "rounds": [{key: value for key, value in item.items() if key != "scores"}
                               | {"scores": item["scores"]} for item in rounds],
                    "rag": rag},
                   indent=2, default=str),
        encoding="utf-8")
    from app.evaluation.api import RUNS_DIR, run_id_of
    run_id = run_id_of(started.isoformat(timespec="seconds"))
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in ("evaluation_report.md", "documents.csv", "results.json"):
        shutil.copyfile(REPORTS_DIR / name, run_dir / name)
    log(f"Report: {report_path} (archived in {run_dir.relative_to(PROJECT_ROOT)})")
    return run_id


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workers", default="1,2,4", help="worker processes per round, e.g. 1,2,4")
    parser.add_argument("--limit", type=int, default=0, help="use only the first N files (quick check)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--timeout-minutes", type=float, default=45)
    parser.add_argument("--regenerate", action="store_true", help="rebuild the dataset first")
    parser.add_argument("--force", action="store_true", help="run even if other work is active")
    parser.add_argument("--no-rag", action="store_true", help="skip the chat (RAG) questions")
    args = parser.parse_args()

    if args.regenerate or not LABELS_PATH.exists():
        generate_dataset()
    if args.regenerate or not QUESTIONS_PATH.exists():
        generate_questions()
    questions = json.loads(QUESTIONS_PATH.read_text("utf-8"))["questions"]

    labels = {entry["file"]: entry for entry in json.loads(LABELS_PATH.read_text("utf-8"))["documents"]}
    files = [FILES_DIR / name for name in sorted(labels)]
    if args.limit:
        files = files[: args.limit]
        labels = {path.name: labels[path.name] for path in files}
    questions = [] if args.no_rag else [q for q in questions if all(n in labels for n in q["relevant_files"])]

    try:
        run_evaluation(files, labels, questions, [int(v) for v in args.workers.split(",") if v.strip()],
                       force=args.force, timeout_minutes=args.timeout_minutes, port=args.port,
                       inputs={"source": "built-in dataset", "files": len(files),
                               "golden_dataset": True, "labeled_files": len(labels),
                               "questions": len(questions)})
    except PreflightError as exc:
        for problem in exc.problems:
            log(f"STOP: {problem}")
        log("Use --force to run anyway.")
        sys.exit(2)


if __name__ == "__main__":
    main()
