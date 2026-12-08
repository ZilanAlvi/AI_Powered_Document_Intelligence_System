from __future__ import annotations

from app.evaluation.metrics.comparison import FIELDS, count_outcomes, ratio


def _precision(tp: int, fp: int) -> dict:
    return {"precision": ratio(tp, tp + fp), "tp": tp, "fp": fp, "extracted": tp + fp}


def extraction_precision(documents: list[dict] | None = None, counts: dict | None = None) -> dict:
    counts = counts or count_outcomes(documents or [])

    per_field = {}
    for name in FIELDS:
        c = counts["per_field"][name]
        per_field[name] = _precision(c["tp"], c["fp"] + c["fp_fn"])

    o = counts["overall"]
    lines = counts["line_items"]
    return {
        "overall": _precision(o["tp"], o["fp"] + o["fp_fn"]),
        "per_field": per_field,
        "line_items": _precision(lines["tp"], lines["fp"]),
    }
