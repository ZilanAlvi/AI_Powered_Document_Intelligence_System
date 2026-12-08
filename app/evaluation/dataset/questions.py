from __future__ import annotations

import json
import random
from decimal import Decimal

from app.evaluation.dataset.generate import LABELS_PATH, HERE

QUESTIONS_PATH = HERE / "questions.json"
SEED = 7

PLAN = [("total", 10), ("supplier", 6), ("customer", 5), ("line_item", 5), ("tax", 4),
        ("why_failed", 4), ("missing_tax", 3), ("unknown", 3)]


def N(value) -> dict:
    return {"type": "number", "value": float(value)}


def T(value) -> dict:
    return {"type": "text", "value": value}


def build(labels: list[dict]) -> list[dict]:
    rng = random.Random(SEED)
    invoices = [label for label in labels if label["kind"] == "generated"]
    by_scenario = {}
    for label in invoices:
        by_scenario.setdefault(label["scenario"], []).append(label)

    def pick(pool: list[dict], count: int) -> list[dict]:
        return rng.sample(pool, min(count, len(pool)))

    questions = []

    def add(kind, question, label, expected, context_facts=None):
        questions.append({
            "id": f"q{len(questions) + 1:02d}",
            "type": kind,
            "question": question,
            "relevant_files": [label["file"]] if label else [],
            "context_facts": context_facts if context_facts is not None else
                             [fact for fact in expected if fact["type"] in ("number", "text")],
            "expected": expected,
        })

    for kind, count in PLAN:
        if kind == "total":
            for label in pick(invoices, count):
                e = label["expected"]
                add(kind, f"What is the total amount of invoice {e['invoice_number']}?", label, [N(e["total"])])
        elif kind == "supplier":
            for label in pick(invoices, count):
                e = label["expected"]
                add(kind, f"Who issued invoice {e['invoice_number']}?", label, [T(e["supplier_name"])])
        elif kind == "customer":
            for label in pick(invoices, count):
                e = label["expected"]
                add(kind, f"Who is invoice {e['invoice_number']} billed to?", label, [T(e["customer_name"])])
        elif kind == "line_item":
            for label in pick(invoices, count):
                e = label["expected"]
                item = rng.choice(e["line_items"])
                add(kind, f"What is the line amount for \"{item['description']}\" on invoice "
                          f"{e['invoice_number']}?", label, [N(item["amount"])])
        elif kind == "tax":
            pool = [label for label in invoices if label["expected"]["tax"] is not None]
            for label in pick(pool, count):
                e = label["expected"]
                add(kind, f"How much tax is charged on invoice {e['invoice_number']}?", label, [N(e["tax"])])
        elif kind == "why_failed":
            for label in pick(by_scenario.get("subtotal_mismatch", []), count):
                e = label["expected"]
                line_sum = sum(Decimal(str(item["amount"])) for item in e["line_items"])
                add(kind, f"Why did invoice {e['invoice_number']} fail validation?", label,
                    [{"type": "status", "value": "FAILED"}, N(line_sum), N(e["subtotal"])],
                    context_facts=[N(line_sum), N(e["subtotal"])])
        elif kind == "missing_tax":
            for label in pick(by_scenario.get("no_tax", []), count):
                e = label["expected"]
                forbidden = [float((Decimal(str(e["subtotal"])) * rate / 100).quantize(Decimal("0.01")))
                             for rate in (5, 7, 10, 15, 20)]
                add(kind, f"What is the tax amount on invoice {e['invoice_number']}?", label,
                    [{"type": "not_found", "forbidden": forbidden}], context_facts=[])
        elif kind == "unknown":
            for number in ("EV-2026999", "INV-55501", "EV-1999001")[:count]:
                questions.append({
                    "id": f"q{len(questions) + 1:02d}", "type": kind,
                    "question": f"What is the total amount of invoice {number}?",
                    "relevant_files": [], "context_facts": [],
                    "expected": [{"type": "not_found", "forbidden": []}],
                })
    return questions


def main():
    labels = json.loads(LABELS_PATH.read_text("utf-8"))["documents"]
    questions = build(labels)
    QUESTIONS_PATH.write_text(json.dumps({"seed": SEED, "questions": questions}, indent=2), encoding="utf-8")
    counts = {}
    for question in questions:
        counts[question["type"]] = counts.get(question["type"], 0) + 1
    print(f"Wrote {len(questions)} questions to {QUESTIONS_PATH.name}: {counts}")


if __name__ == "__main__":
    main()
