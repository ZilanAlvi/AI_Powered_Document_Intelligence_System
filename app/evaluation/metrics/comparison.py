from __future__ import annotations

import re
from datetime import date, datetime
from difflib import SequenceMatcher
from statistics import mean, median, quantiles

TEXT_FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "currency"]
NUMBER_FIELDS = ["subtotal", "tax", "tax_rate", "total"]
FIELDS = TEXT_FIELDS + NUMBER_FIELDS
LINE_FIELDS = ["description", "quantity", "unit_price", "amount"]

TOLERANCE = 0.01
DESCRIPTION_SIMILARITY = 0.85

_DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
    "%d-%b-%Y", "%d %b, %Y", "%d.%m.%Y", "%m.%d.%Y", "%d/%m/%Y", "%m/%d/%Y",
    "%d-%m-%Y", "%m-%d-%Y",
)


def _text(value) -> str:
    return re.sub(r"\s+", "", str(value)).lower()


def _name(value) -> str:
    return re.sub(r"[^0-9a-z]", "", str(value).lower())


def _number(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def date_readings(text) -> set[date]:
    if text is None:
        return set()
    value = re.sub(r"\s+", " ", str(text).strip()).replace(".,", ",")
    found = set()
    for fmt in _DATE_FORMATS:
        for candidate in (value, value.title()):
            try:
                found.add(datetime.strptime(candidate, fmt).date())
            except ValueError:
                pass
    return found


def field_correct(field: str, predicted, expected, expected_iso: str | None = None) -> bool:
    if isinstance(expected, list):
        return any(field_correct(field, predicted, option, expected_iso) for option in expected)

    if expected is None or predicted is None:
        return expected is None and (predicted is None or str(predicted).strip() == "")

    if field in NUMBER_FIELDS or field in ("quantity", "unit_price", "amount"):
        got, want = _number(predicted), _number(expected)
        return got is not None and want is not None and abs(got - want) <= TOLERANCE

    if field == "invoice_date":
        if _text(predicted) == _text(expected):
            return True
        return bool(expected_iso) and date.fromisoformat(expected_iso) in date_readings(predicted)

    if field == "invoice_number":
        return _text(predicted) == _text(expected)

    if field == "description":
        got, want = _name(predicted), _name(expected)
        return got == want or (
            bool(got) and SequenceMatcher(None, got, want).ratio() >= DESCRIPTION_SIMILARITY
        )

    return _name(predicted) == _name(expected)


def score_line_items(predicted: list[dict], expected: list[dict]) -> dict:
    pairs = list(zip(predicted, expected))
    field_hits = {name: sum(field_correct(name, got.get(name), want.get(name)) for got, want in pairs)
                  for name in LINE_FIELDS}
    correct_items = sum(
        all(field_correct(name, got.get(name), want.get(name)) for name in LINE_FIELDS)
        for got, want in pairs
    )
    return {
        "expected": len(expected),
        "predicted": len(predicted),
        "count_correct": len(predicted) == len(expected),
        "correct_items": correct_items,
        "item_accuracy": correct_items / max(len(predicted), len(expected)) if (predicted or expected) else 1.0,
        "field_hits": field_hits,
        "compared": len(pairs),
    }


def _empty(value) -> bool:
    return value is None or str(value).strip() == ""


def field_outcome(field: str, predicted, expected, expected_iso: str | None = None) -> str | None:
    if expected == "skip":
        return None

    options = expected if isinstance(expected, list) else [expected]
    empty_allowed = any(option is None for option in options)
    has_value = any(option is not None for option in options)

    if _empty(predicted):
        return "tn" if empty_allowed else "fn"
    if field_correct(field, predicted, expected, expected_iso):
        return "tp"
    return "fp_fn" if has_value and not empty_allowed else "fp"


def match_line_items(predicted: list[dict], expected: list[dict]) -> list[tuple[int, int]]:
    def options(value) -> list:
        return value if isinstance(value, list) else [value]

    candidates = []
    for p_index, got in enumerate(predicted):
        for e_index, want in enumerate(expected):
            similarity = max(SequenceMatcher(None, _name(got.get("description") or ""),
                                             _name(option or "")).ratio()
                             for option in options(want.get("description")))
            amount_match = field_correct("amount", got.get("amount"), want.get("amount"))
            candidates.append((similarity + (0.5 if amount_match else 0), p_index, e_index))

    pairs, used_p, used_e = [], set(), set()
    for score, p_index, e_index in sorted(candidates, reverse=True):
        if score < 0.5 or p_index in used_p or e_index in used_e:
            continue
        pairs.append((p_index, e_index))
        used_p.add(p_index)
        used_e.add(e_index)
    return sorted(pairs)


def line_item_outcomes(predicted: list[dict], expected: list[dict]) -> dict:
    pairs = match_line_items(predicted, expected)
    tp = sum(all(field_correct(name, predicted[p].get(name), expected[e].get(name)) for name in LINE_FIELDS)
             for p, e in pairs)
    return {"tp": tp, "fp": len(predicted) - tp, "fn": len(expected) - tp,
            "predicted": len(predicted), "expected": len(expected)}


def count_outcomes(documents: list[dict]) -> dict:
    per_field = {name: {"tp": 0, "fp": 0, "fp_fn": 0, "fn": 0, "tn": 0} for name in FIELDS}
    lines = {"tp": 0, "fp": 0, "fn": 0, "predicted": 0, "expected": 0, "documents": 0}

    for document in documents:
        predicted, expected = document["predicted"], document["expected"]
        for name in FIELDS:
            outcome = field_outcome(name, predicted.get(name), expected.get(name, "skip"),
                                    expected.get("invoice_date_iso"))
            if outcome:
                per_field[name][outcome] += 1
        if expected.get("line_items") is not None:
            items = line_item_outcomes(predicted.get("line_items") or [], expected["line_items"])
            lines["documents"] += 1
            for key in ("tp", "fp", "fn", "predicted", "expected"):
                lines[key] += items[key]

    overall = {key: sum(counts[key] for counts in per_field.values())
               for key in ("tp", "fp", "fp_fn", "fn", "tn")}
    return {"per_field": per_field, "overall": overall, "line_items": lines}


def predicted_values(result: dict) -> dict:
    invoice = result.get("invoice") or {}
    values = {name: (invoice.get(name) or {}).get("value") for name in FIELDS}
    values["line_items"] = [
        {name: item.get(name) for name in LINE_FIELDS} for item in result.get("line_items") or []
    ]
    return values


def score_document(predicted: dict, expected: dict) -> dict:
    fields = {}
    for name in FIELDS:
        want = expected.get(name, "skip")
        if want == "skip":
            continue
        fields[name] = {
            "expected": want,
            "predicted": predicted.get(name),
            "correct": field_correct(name, predicted.get(name), want, expected.get("invoice_date_iso")),
        }

    lines = None
    if "line_items" in expected and expected["line_items"] is not None:
        lines = score_line_items(predicted.get("line_items") or [], expected["line_items"])

    return {
        "fields": fields,
        "fields_correct": sum(item["correct"] for item in fields.values()),
        "fields_scored": len(fields),
        "all_fields_correct": all(item["correct"] for item in fields.values()),
        "line_items": lines,
    }


def ratio(hits: int, total: int) -> float | None:
    return round(hits / total, 4) if total else None


def field_accuracy(scores: list[dict]) -> dict:
    out = {}
    for name in FIELDS:
        marks = [score["fields"][name]["correct"] for score in scores if name in score["fields"]]
        out[name] = {"accuracy": ratio(sum(marks), len(marks)), "correct": sum(marks), "scored": len(marks)}

    hits = sum(score["fields_correct"] for score in scores)
    total = sum(score["fields_scored"] for score in scores)
    out["_overall"] = {"accuracy": ratio(hits, total), "correct": hits, "scored": total}
    out["_documents_fully_correct"] = {
        "accuracy": ratio(sum(score["all_fields_correct"] for score in scores), len(scores)),
        "correct": sum(score["all_fields_correct"] for score in scores),
        "scored": len(scores),
    }
    return out


def line_item_accuracy(scores: list[dict]) -> dict:
    lines = [score["line_items"] for score in scores if score.get("line_items")]
    expected = sum(item["expected"] for item in lines)
    predicted = sum(item["predicted"] for item in lines)
    correct = sum(item["correct_items"] for item in lines)
    compared = sum(item["compared"] for item in lines)
    return {
        "documents": len(lines),
        "count_correct": ratio(sum(item["count_correct"] for item in lines), len(lines)),
        "items_expected": expected,
        "items_predicted": predicted,
        "items_correct": correct,
        "item_accuracy": ratio(correct, max(expected, predicted)),
        "field_accuracy": {
            name: ratio(sum(item["field_hits"][name] for item in lines), compared)
            for name in LINE_FIELDS
        },
    }


def timing_stats(values: list[float]) -> dict | None:
    values = sorted(value for value in values if value is not None)
    if not values:
        return None
    p95 = quantiles(values, n=20)[-1] if len(values) >= 2 else values[0]
    return {
        "count": len(values),
        "mean": round(mean(values), 2),
        "median": round(median(values), 2),
        "p95": round(p95, 2),
        "min": round(values[0], 2),
        "max": round(values[-1], 2),
    }
