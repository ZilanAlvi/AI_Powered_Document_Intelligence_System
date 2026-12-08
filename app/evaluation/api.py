from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, status

from app.evaluation.common import REPORTS_DIR

router = APIRouter(prefix="/evaluation", tags=["evaluation"])

RUNS_DIR = REPORTS_DIR / "runs"
_RUN_ID = re.compile(r"^[0-9]{8}-[0-9]{6}$")


def run_id_of(started: str | None) -> str | None:
    if not started:
        return None
    digits = re.sub(r"[^0-9]", "", started)
    return f"{digits[:8]}-{digits[8:14]}" if len(digits) >= 14 else None


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _files() -> dict[str, Path]:
    found = {}
    if RUNS_DIR.exists():
        for path in RUNS_DIR.glob("*/results.json"):
            if _RUN_ID.match(path.parent.name):
                found[path.parent.name] = path
    latest = REPORTS_DIR / "results.json"
    if latest.exists():
        data = _load(latest)
        run_id = run_id_of((data or {}).get("started"))
        if run_id and run_id not in found:
            found[run_id] = latest
    return found


def _pick(data: dict, *path):
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def headline(data: dict) -> dict:
    first = (data.get("rounds") or [{}])[0]
    rag = data.get("rag") or {}
    return {
        "documents": _pick(first, "outcomes", "uploaded"),
        "workers": [item.get("workers") for item in data.get("rounds") or []],
        "field_accuracy": _pick(first, "field_accuracy", "_overall", "accuracy"),
        "precision": _pick(first, "extraction", "precision", "overall", "precision"),
        "recall": _pick(first, "extraction", "recall", "overall", "recall"),
        "f1": _pick(first, "extraction", "f1"),
        "hallucination_rate": _pick(first, "extraction", "faithfulness", "hallucination_rate"),
        "success_rate": _pick(first, "outcomes", "success_rate"),
        "failure_rate": _pick(first, "outcomes", "failure_rate"),
        "status_accuracy": first.get("status_accuracy"),
        "processing_median": _pick(first, "timing", "processing", "median"),
        "throughput": max((_pick(item, "throughput", "documents_per_minute") or 0
                           for item in data.get("rounds") or []), default=None),
        "context_precision": _pick(rag, "context_precision", "context_precision"),
        "context_recall": _pick(rag, "context_recall", "context_recall"),
        "faithfulness": _pick(rag, "faithfulness", "faithfulness"),
        "answer_correctness": _pick(rag, "correctness", "accuracy"),
    }


@router.get("/runs", summary="Saved evaluation runs, newest first")
def list_runs():
    runs = []
    for run_id, path in _files().items():
        data = _load(path)
        if not data:
            continue
        runs.append({"id": run_id, "started": data.get("started"), "model": data.get("model"),
                     "judge_model": (data.get("rag") or {}).get("judge_model"),
                     "metrics": headline(data)})
    runs.sort(key=lambda run: run["id"], reverse=True)
    return {"runs": runs, "command": "python -m app.evaluation.evaluate"}


@router.get("/runs/{run_id}", summary="Full results of one evaluation run")
def get_run(run_id: str):
    if not _RUN_ID.match(run_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown run.")
    path = _files().get(run_id)
    data = _load(path) if path else None
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run_id} not found.")
    return {"id": run_id, **data}
