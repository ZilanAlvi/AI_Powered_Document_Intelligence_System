from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.evaluation import api as runs_api
from app.evaluation.common import WORK_DIR
from app.evaluation.dataset.generate import FILES_DIR, LABELS_PATH
from app.evaluation.dataset.questions import QUESTIONS_PATH
from app.evaluation.evaluate import Cancelled, PreflightError, log, run_evaluation
from app.evaluation.inputs import (
    METRICS, InputError, internal_name, parse_golden_dataset, parse_questions, summarize_inputs,
)

MAX_FILES = 200
MAX_FILE_BYTES = int(float(os.getenv("MAX_UPLOAD_MB", "50")) * 1024 * 1024)
JOBS_DIR = WORK_DIR / "jobs"

app = FastAPI(title="Evaluation backend", version="1.0.0",
              description="Runs evaluations of the document pipeline and reports live progress.")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("EVAL_CORS_ORIGINS", "http://localhost:3001").split(","),
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(runs_api.router)


_jobs: dict[str, dict] = {}
_lock = threading.Lock()
_current: dict = {"id": None}


def _new_job(files: int, workers: int, summary: dict, source: str) -> dict:
    job = {
        "id": uuid.uuid4().hex[:12], "status": "running", "phase": "queued", "source": source,
        "created_at": datetime.now().isoformat(timespec="seconds"), "started": time.time(), "finished": None,
        "files": files, "workers": workers, "inputs": summary,
        "round": {"round": 0, "rounds": 1},
        "upload": {"uploaded": 0, "total": files, "rejected": 0},
        "processing": {"total": 0, "queued": 0, "processing": 0, "completed": 0, "failed": 0},
        "chat": {"asked": 0, "judged": 0, "total": summary.get("questions", 0)},
        "run_id": None, "error": None, "problems": [],
    }
    job["_cancel"] = threading.Event()
    _jobs[job["id"]] = job
    _current["id"] = job["id"]
    return job


def _public(job: dict) -> dict:
    out = {key: value for key, value in job.items() if not key.startswith("_")}
    end = job["finished"] or time.time()
    out["elapsed_seconds"] = round(end - job["started"], 1)

    files = max(job["files"], 1)
    uploaded = job["upload"]["uploaded"] / files
    processing = job["processing"]
    accepted = max(processing["total"], 1)
    processed = (processing["completed"] + processing["failed"]) / accepted if processing["total"] else 0.0
    questions = job["chat"]["total"]
    chat = ((job["chat"]["asked"] + job["chat"]["judged"]) / (2 * questions)) if questions else 0.0
    weights = (0.15, 0.60, 0.25) if questions else (0.15, 0.85, 0.0)
    percent = 100 * (weights[0] * uploaded + weights[1] * processed + weights[2] * chat)
    out["percent"] = 100.0 if job["status"] == "done" else round(min(percent, 99.0), 1)
    return out


def _progress(job: dict):
    def update(event: str, **data):
        with _lock:
            if event == "phase":
                job["phase"] = data["phase"]
            elif event == "round":
                job["round"] = {"round": data["round"], "rounds": data["rounds"]}
            elif event == "upload":
                job["upload"] = {"uploaded": data["uploaded"], "total": data["total"], "rejected": data["rejected"]}
            elif event == "processing":
                counts = data["counts"]
                job["processing"] = {"total": data["total"], "queued": counts.get("queued", 0),
                                     "processing": counts.get("processing", 0),
                                     "completed": counts.get("completed", 0), "failed": counts.get("failed", 0)}
            elif event == "chat":
                job["chat"] = {"asked": data["asked"], "judged": data["judged"], "total": data["total"]}
    return update


def _run(job: dict, files: list[Path], labels: dict, questions: list[dict], workers: int):
    try:
        run_id = run_evaluation(files, labels, questions, [workers], progress=_progress(job),
                                cancel=job["_cancel"], upload_batch=5, inputs=job["inputs"] | {"source": job["source"]})
        with _lock:
            job["run_id"] = run_id
            job["status"] = "done" if run_id else "failed"
            job["error"] = None if run_id else "No result was produced."
            job["phase"] = "done"
    except PreflightError as exc:
        with _lock:
            job.update(status="failed", phase="not started", problems=exc.problems,
                       error="The evaluation cannot start: " + " ".join(exc.problems))
    except Cancelled:
        with _lock:
            job.update(status="cancelled", phase="cancelled")
    except Exception as exc:
        log(f"Evaluation run failed: {type(exc).__name__}: {exc}")
        with _lock:
            job.update(status="failed", phase="failed", error=f"{type(exc).__name__}: {exc}")
    finally:
        with _lock:
            job["finished"] = time.time()


@app.get("/health")
def health():
    return {"status": "ok", "running": bool(_current["id"] and _jobs[_current["id"]]["status"] == "running")}


@app.get("/evaluation/metrics-info", summary="Which input enables which metric")
def metrics_info():
    return {"metrics": METRICS}


@app.get("/evaluation/templates/{name}", summary="Example golden dataset or questions file")
def template(name: str):
    if name == "labels.json":
        built_in = json.loads(LABELS_PATH.read_text("utf-8"))["documents"]
        example = [{key: entry[key] for key in ("file", "expected", "expected_status")}
                   for entry in built_in if entry["kind"] == "generated"][:2]
        for entry in example:
            entry["file"] = entry["file"].removeprefix("evaltest_")
        content = {"documents": example}
    elif name == "questions.json":
        built_in = json.loads(QUESTIONS_PATH.read_text("utf-8"))["questions"][:3]
        for question in built_in:
            question["relevant_files"] = [n.removeprefix("evaltest_") for n in question["relevant_files"]]
        content = {"questions": built_in}
    else:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Templates: labels.json, questions.json")
    return JSONResponse(content, headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def _read_inputs(golden_dataset: Optional[UploadFile], questions: Optional[UploadFile]):
    labels = parse_golden_dataset(await golden_dataset.read()) if golden_dataset else None
    parsed_questions = parse_questions(await questions.read()) if questions else None
    return labels, parsed_questions


@app.post("/evaluation/check", summary="Check the optional inputs before starting")
async def check(file_names: list[str] = Form(default=[]), golden_dataset: Optional[UploadFile] = File(None),
                questions: Optional[UploadFile] = File(None)):
    try:
        labels, parsed = await _read_inputs(golden_dataset, questions)
    except InputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    return summarize_inputs(file_names, labels, parsed)


@app.post("/evaluation/jobs", status_code=status.HTTP_202_ACCEPTED, summary="Start an evaluation run")
async def start_job(files: list[UploadFile] = File(default=[]), golden_dataset: Optional[UploadFile] = File(None),
                    questions: Optional[UploadFile] = File(None), workers: int = Form(4),
                    use_builtin: bool = Form(False)):
    with _lock:
        running = _current["id"] and _jobs[_current["id"]]["status"] == "running"
    if running:
        raise HTTPException(status.HTTP_409_CONFLICT, "An evaluation is already running; wait or cancel it.")
    if not 1 <= workers <= 8:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "workers must be between 1 and 8.")

    job_dir = JOBS_DIR / uuid.uuid4().hex[:12]
    if use_builtin:
        labels = {entry["file"]: entry for entry in json.loads(LABELS_PATH.read_text("utf-8"))["documents"]}
        parsed = json.loads(QUESTIONS_PATH.read_text("utf-8"))["questions"]
        paths = [FILES_DIR / name for name in sorted(labels)]
        source = "built-in dataset"
    else:
        if not files:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Upload at least one file.")
        if len(files) > MAX_FILES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"At most {MAX_FILES} files per run.")
        try:
            labels, parsed = await _read_inputs(golden_dataset, questions)
        except InputError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
        folder = job_dir / "files"
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for upload in files:
            name = internal_name(upload.filename or "file")
            target = folder / name
            if target.exists():
                stem, dot, extension = name.rpartition(".")
                target = folder / f"{stem}_{uuid.uuid4().hex[:4]}{dot}{extension}"
            data = await upload.read()
            if len(data) > MAX_FILE_BYTES:
                shutil.rmtree(job_dir, ignore_errors=True)
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{upload.filename} is too large.")
            target.write_bytes(data)
            paths.append(target)
        source = "uploaded files"

    summary = summarize_inputs([path.name for path in paths], labels, parsed)
    with _lock:
        job = _new_job(len(paths), workers, summary, source)
    threading.Thread(target=_run, args=(job, paths, labels or {}, parsed or [], workers),
                     name=f"evaluation-{job['id']}", daemon=True).start()
    return _public(job)


@app.get("/evaluation/jobs/current", summary="The running (or last) evaluation")
def current_job():
    with _lock:
        job = _jobs.get(_current["id"] or "")
        return _public(job) if job else None


@app.get("/evaluation/jobs/{job_id}", summary="Progress of one evaluation")
def get_job(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown evaluation.")
        return _public(job)


@app.post("/evaluation/jobs/{job_id}/cancel", summary="Stop an evaluation")
def cancel_job(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown evaluation.")
        if job["status"] == "running":
            job["_cancel"].set()
            job["phase"] = "cancelling"
        return _public(job)


def main():
    import uvicorn

    port = int(os.getenv("EVAL_PORT", "8100"))
    print(f"Evaluation backend running on http://127.0.0.1:{port}\n"
          f"Open the evaluation UI (cd app/evaluation/UI && npm run dev) at http://localhost:3001\n"
          f"Press Ctrl+C to stop.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
