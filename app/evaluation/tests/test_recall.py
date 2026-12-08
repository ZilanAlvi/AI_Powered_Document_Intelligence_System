import pytest

from app.evaluation.metrics.precision.extraction import extraction_precision
from app.evaluation.metrics.recall.context import context_recall, fact_in_text, numbers_in, summarize
from app.evaluation.metrics.recall.extraction import extraction_recall, f1

DOCUMENTS = [
    {"predicted": {"total": 100, "tax": 5, "supplier_name": "Acme", "customer_name": None},
     "expected": {"total": 100, "tax": None, "supplier_name": "Globex", "customer_name": "Initech"}},
    {"predicted": {"total": 200, "tax": 20}, "expected": {"total": 200, "tax": 20}},
]


def test_extraction_recall_by_hand():
    result = extraction_recall(DOCUMENTS)
    assert result["overall"] == {"recall": 0.6, "tp": 3, "fn": 2, "printed": 5}
    assert result["per_field"]["tax"]["recall"] == 1.0
    assert result["per_field"]["customer_name"]["recall"] == 0.0
    assert result["per_field"]["supplier_name"]["recall"] == 0.0


def test_recall_ignores_invented_values_but_precision_does_not():
    documents = [{"predicted": {"total": 100, "tax": 7}, "expected": {"total": 100, "tax": None}}]
    assert extraction_recall(documents)["overall"]["recall"] == 1.0
    assert extraction_precision(documents)["overall"]["precision"] == 0.5


def test_line_item_recall():
    expected = [{"description": "Logo design", "quantity": 1, "unit_price": 200, "amount": 200},
                {"description": "Hosting", "quantity": 2, "unit_price": 40, "amount": 80}]
    predicted = [{"description": "Hosting", "quantity": 2, "unit_price": 40, "amount": 80}]
    result = extraction_recall([{"predicted": {"line_items": predicted}, "expected": {"line_items": expected}}])
    assert result["line_items"] == {"recall": 0.5, "tp": 1, "fn": 1, "printed": 2}


def test_f1():
    assert f1(0.6, 0.6) == 0.6
    assert f1(1.0, 0.5) == 0.6667
    assert f1(0.0, 0.8) == 0.0
    assert f1(None, 0.5) is None


@pytest.mark.parametrize("text, number", [
    ("TOTAL DUE (BDT) Tk 2,196.50", 2196.5), ("Total: 2.196,50 EUR", 2196.5),
    ("Amount payable BDT 11,302.20", 11302.2), ("Subtotal | $400", 400), ("Tax 10%", 10),
    ("total 2196.5", 2196.5), ("1,234", 1234),
])
def test_numbers_found_in_any_printed_format(text, number):
    assert fact_in_text({"type": "number", "value": number}, text)


def test_number_must_really_be_there():
    assert not fact_in_text({"type": "number", "value": 2196.5}, "Total 2,196.00")
    assert not fact_in_text({"type": "number", "value": 40}, "Invoice 2026040")


def test_text_fact():
    assert fact_in_text({"type": "text", "value": "Atlas Logistics GmbH"}, "From: ATLAS LOGISTICS GMBH, Berlin")
    assert not fact_in_text({"type": "text", "value": "Atlas Logistics GmbH"}, "Atlas Freight GmbH")


def test_context_recall_by_hand():
    passages = [{"content": "Invoice EV-1 Supplier: Atlas Logistics GmbH"},
                {"content": "Subtotal 1,910.00 Tax 286.50 Total 2,196.50"}]
    facts = [{"type": "number", "value": 2196.5}, {"type": "text", "value": "Atlas Logistics GmbH"},
             {"type": "text", "value": "Kestrel Engineering"}]
    score = context_recall(passages, facts)
    assert score["context_recall"] == round(2 / 3, 4)
    assert [item["rank"] for item in score["detail"]] == [2, 1, None]


def test_question_without_facts_is_not_scored():
    assert context_recall([{"content": "x"}], []) is None


def test_summary():
    a = context_recall([{"content": "Total 5"}], [{"type": "number", "value": 5}])
    b = context_recall([{"content": "nothing"}], [{"type": "number", "value": 5}])
    assert summarize([a, b, None]) == {"questions": 2, "context_recall": 0.5, "complete": 1,
                                       "facts": 2, "facts_found": 1}


def test_numbers_in():
    assert 2196.5 in numbers_in("Tk 2,196.50") and 10.0 in numbers_in("TAX 10%")
