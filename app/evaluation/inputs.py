from __future__ import annotations

import json
import re

from app.evaluation.dataset.generate import PREFIX
from app.evaluation.metrics.comparison import FIELDS, LINE_FIELDS

FACT_TYPES = {"number", "text", "status", "not_found"}
STATUSES = {"PASSED", "NEEDS REVIEW", "FAILED"}
OUTCOMES = {"processed", "failed", "rejected"}

METRICS = {
    "files": ["Document success rate / failure rate", "Processing time per stage", "Throughput",
              "Validation status counts", "OCR engine and fallback use"],
    "golden_dataset": ["Extraction accuracy (per field, per format)", "Precision, recall, F1",
                       "Hallucination rate (invented values)", "Line-item accuracy",
                       "Validation status accuracy (needs expected_status)",
                       "Outcome as expected (needs expected_outcome)"],
    "questions": ["Faithfulness (LLM judge) - needs only the question",
                  "Context precision - needs relevant_files", "Context recall - needs context_facts",
                  "Answer correctness / refusal accuracy - needs expected"],
}


class InputError(ValueError):
    pass


def internal_name(name: str) -> str:
    clean = re.sub(r"[^\w.\-() ]+", "_", name.replace("\\", "/").split("/")[-1]).strip() or "file"
    return clean if clean.startswith(PREFIX) else PREFIX + clean


def _load_json(data: bytes, what: str):
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InputError(f"{what} is not valid JSON: {exc}") from exc


def _check_fact(fact, where: str):
    if not isinstance(fact, dict) or fact.get("type") not in FACT_TYPES:
        raise InputError(f"{where}: each fact needs a type of {sorted(FACT_TYPES)}.")
    if fact["type"] in ("number", "text", "status") and "value" not in fact:
        raise InputError(f"{where}: a {fact['type']} fact needs a value.")
    if fact["type"] == "status" and str(fact["value"]).upper() not in STATUSES:
        raise InputError(f"{where}: status must be one of {sorted(STATUSES)}.")


def parse_golden_dataset(data: bytes) -> dict:
    raw = _load_json(data, "The golden dataset")
    if isinstance(raw, dict) and "documents" in raw:
        entries = raw["documents"]
    elif isinstance(raw, list):
        entries = raw
    elif isinstance(raw, dict):
        entries = [{"file": name, "expected": expected} for name, expected in raw.items()]
    else:
        raise InputError("The golden dataset must be {\"documents\": [...]}, a list, or {filename: values}.")

    labels = {}
    for number, entry in enumerate(entries, start=1):
        where = f"Golden dataset entry {number}"
        if not isinstance(entry, dict) or not entry.get("file"):
            raise InputError(f"{where}: needs \"file\".")
        expected = entry.get("expected")
        if expected is not None and not isinstance(expected, dict):
            raise InputError(f"{where} ({entry['file']}): \"expected\" must be an object.")
        unknown = set(expected or {}) - set(FIELDS) - {"line_items", "invoice_date_iso"}
        if unknown:
            raise InputError(f"{where} ({entry['file']}): unknown field(s) {sorted(unknown)}; "
                             f"allowed: {FIELDS + ['line_items', 'invoice_date_iso']}.")
        for item in (expected or {}).get("line_items") or []:
            if not isinstance(item, dict) or set(item) - set(LINE_FIELDS):
                raise InputError(f"{where} ({entry['file']}): line items may only have {LINE_FIELDS}.")
        status = entry.get("expected_status")
        if status is not None and str(status).upper() not in STATUSES:
            raise InputError(f"{where}: expected_status must be one of {sorted(STATUSES)}.")
        outcome = entry.get("expected_outcome")
        if outcome is not None and outcome not in OUTCOMES:
            raise InputError(f"{where}: expected_outcome must be one of {sorted(OUTCOMES)}.")

        name = internal_name(entry["file"])
        labels[name] = {
            "file": name, "kind": "labeled", "format": name.rsplit(".", 1)[-1].lower(),
            "variant": entry.get("variant") or "uploaded", "layout": None, "scenario": entry.get("scenario"),
            "expected_outcome": outcome or ("processed" if expected else None),
            "expected_status": str(status).upper() if status else None,
            "expected": expected,
        }
    if not labels:
        raise InputError("The golden dataset has no entries.")
    return labels


def parse_questions(data: bytes) -> list[dict]:
    raw = _load_json(data, "The questions file")
    questions = raw.get("questions") if isinstance(raw, dict) else raw
    if not isinstance(questions, list) or not questions:
        raise InputError("The questions file must be {\"questions\": [...]} or a non-empty list.")

    parsed = []
    for number, question in enumerate(questions, start=1):
        where = f"Question {number}"
        if not isinstance(question, dict) or not str(question.get("question") or "").strip():
            raise InputError(f"{where}: needs \"question\" (the text to ask).")
        for key in ("context_facts", "expected"):
            for fact in question.get(key) or []:
                _check_fact(fact, f"{where} {key}")
        parsed.append({
            "id": question.get("id") or f"q{number:02d}",
            "type": question.get("type") or "custom",
            "question": str(question["question"]).strip(),
            "relevant_files": [internal_name(name) for name in question.get("relevant_files") or []],
            "context_facts": question.get("context_facts") or [],
            "expected": question.get("expected") or None,
        })
    return parsed


def summarize_inputs(file_names: list[str], labels: dict | None, questions: list[dict] | None) -> dict:
    names = {internal_name(name) for name in file_names}
    labeled = sorted(names & set(labels or {}))
    warnings = []
    if labels:
        missing_files = sorted(set(labels) - names)
        if missing_files:
            warnings.append(f"{len(missing_files)} golden-dataset entr{'y' if len(missing_files) == 1 else 'ies'} "
                            f"without an uploaded file (ignored): "
                            + ", ".join(n.removeprefix(PREFIX) for n in missing_files[:5]))
        unlabeled = sorted(names - set(labels))
        if unlabeled:
            warnings.append(f"{len(unlabeled)} file(s) without golden values (processing metrics only): "
                            + ", ".join(n.removeprefix(PREFIX) for n in unlabeled[:5]))
        if not labeled:
            warnings.append("No uploaded file matches the golden dataset (compare the file names).")
    if questions:
        unknown = sorted({name for q in questions for name in q["relevant_files"]} - names)
        if unknown:
            warnings.append("Questions refer to files that were not uploaded: "
                            + ", ".join(n.removeprefix(PREFIX) for n in unknown[:5]))

    with_labels = bool(labeled)
    count = lambda key: sum(1 for q in questions or [] if q.get(key))  # noqa: E731
    return {
        "files": len(names),
        "golden_dataset": with_labels,
        "labeled_files": len(labeled),
        "expected_status": sum(1 for name in labeled if labels[name].get("expected_status")),
        "questions": len(questions or []),
        "questions_with_relevant_files": count("relevant_files"),
        "questions_with_context_facts": count("context_facts"),
        "questions_with_expected": count("expected"),
        "metrics": {
            "processing": True,
            "extraction": with_labels,
            "validation_status": with_labels and any(labels[name].get("expected_status") for name in labeled),
            "faithfulness": bool(questions),
            "context_precision": count("relevant_files") > 0,
            "context_recall": count("context_facts") > 0,
            "answer_correctness": count("expected") > 0,
        },
        "warnings": warnings,
    }
