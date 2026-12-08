from __future__ import annotations

from app.evaluation.metrics.comparison import FIELDS, count_outcomes, ratio


def _recall(tp: int, fn: int) -> dict:
    return {"recall": ratio(tp, tp + fn), "tp": tp, "fn": fn, "printed": tp + fn}


def extraction_recall(documents: list[dict] | None = None, counts: dict | None = None) -> dict:
    counts = counts or count_outcomes(documents or [])

    per_field = {}
    for name in FIELDS:
        c = counts["per_field"][name]
        per_field[name] = _recall(c["tp"], c["fn"] + c["fp_fn"])

    o = counts["overall"]
    lines = counts["line_items"]
    return {
        "overall": _recall(o["tp"], o["fn"] + o["fp_fn"]),
        "per_field": per_field,
        "line_items": _recall(lines["tp"], lines["fn"]),
    }


def f1(precision: float | None, recall: float | None) -> float | None:
    if not precision or not recall:
        return 0.0 if precision == 0 or recall == 0 else None
    return round(2 * precision * recall / (precision + recall), 4)
