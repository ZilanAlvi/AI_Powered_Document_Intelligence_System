from __future__ import annotations

from app.evaluation.metrics.comparison import FIELDS, _empty, match_line_items, ratio


def extraction_faithfulness(documents: list[dict]) -> dict:
    per_field = {name: {"absent": 0, "invented": 0} for name in FIELDS}
    examples = []
    items_extracted = items_invented = 0

    for document in documents:
        predicted, expected = document["predicted"], document["expected"]

        for name in FIELDS:
            if name in expected and expected[name] is None:
                per_field[name]["absent"] += 1
                if not _empty(predicted.get(name)):
                    per_field[name]["invented"] += 1
                    examples.append({"file": document.get("file"), "field": name,
                                     "invented_value": predicted.get(name)})

        if expected.get("line_items") is not None:
            got = predicted.get("line_items") or []
            matched = {p for p, _ in match_line_items(got, expected["line_items"])}
            items_extracted += len(got)
            items_invented += len(got) - len(matched)

    absent = sum(counts["absent"] for counts in per_field.values())
    invented = sum(counts["invented"] for counts in per_field.values())
    rate = ratio(invented, absent)

    return {
        "hallucination_rate": rate,
        "faithfulness": None if rate is None else round(1 - rate, 4),
        "absent_fields": absent,
        "invented_fields": invented,
        "per_field": {name: {**counts, "hallucination_rate": ratio(counts["invented"], counts["absent"])}
                      for name, counts in per_field.items() if counts["absent"]},
        "line_items": {"extracted": items_extracted, "invented": items_invented,
                       "invented_rate": ratio(items_invented, items_extracted)},
        "examples": examples,
    }
