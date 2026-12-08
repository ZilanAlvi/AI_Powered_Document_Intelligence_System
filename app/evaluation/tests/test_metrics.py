import pytest

from app.evaluation.metrics import (
    field_accuracy, field_correct, line_item_accuracy, score_document, score_line_items, timing_stats,
)


@pytest.mark.parametrize("field, predicted, expected, ok", [
    ("supplier_name", "Acme Corp.", "acme corp", True),
    ("supplier_name", "Acme Corporation", "Acme Corp", False),
    ("invoice_number", "EV-2026001", "ev-2026001", True),
    ("invoice_number", "EV2026001", "EV-2026001", False),
    ("total", "1,234.50", 1234.5, True),
    ("total", 1234.49, 1234.5, True),
    ("total", 1234.4, 1234.5, False),
    ("tax", None, None, True),
    ("tax", 0, None, False),
    ("tax", None, 20.0, False),
    ("currency", "usd", "USD", True),
    ("currency", None, ["USD", None], True),
    ("currency", "EUR", ["USD", None], False),
])
def test_field_rules(field, predicted, expected, ok):
    assert field_correct(field, predicted, expected) is ok


@pytest.mark.parametrize("predicted", ["05.03.2026", "2026-03-05", "March 5, 2026", "5 Mar 2026",
                                       "05 MARCH 2026", "05/03/2026"])
def test_any_reading_of_the_labeled_date_is_correct(predicted):
    assert field_correct("invoice_date", predicted, "05.03.2026", "2026-03-05")


def test_wrong_date_is_wrong():
    assert not field_correct("invoice_date", "2026-05-04", "05.03.2026", "2026-03-05")


def test_line_items_compared_in_order_and_extras_count():
    expected = [{"description": "Logo design", "quantity": 1, "unit_price": 200, "amount": 200}]
    predicted = expected + [{"description": "Invented", "quantity": 1, "unit_price": 5, "amount": 5}]
    score = score_line_items(predicted, expected)
    assert score["correct_items"] == 1
    assert score["item_accuracy"] == 0.5
    assert not score["count_correct"]


def test_description_fuzzy_match():
    assert field_correct("description", "Website maintenance (monthly", "Website maintenance (monthly)")
    assert not field_correct("description", "Logo", "Website maintenance (monthly)")


def test_skip_fields_are_not_scored():
    score = score_document({"supplier_name": "X", "total": 5}, {"supplier_name": "skip", "total": 5})
    assert "supplier_name" not in score["fields"]
    assert score["fields_correct"] == score["fields_scored"]


def test_aggregates():
    scores = [score_document({"total": 5, "line_items": []}, {"total": 5, "line_items": []}),
              score_document({"total": 6, "line_items": []}, {"total": 5, "line_items": []})]
    accuracy = field_accuracy(scores)
    assert accuracy["total"]["accuracy"] == 0.5
    assert accuracy["_documents_fully_correct"]["correct"] == 1
    lines = line_item_accuracy(scores)
    assert lines["documents"] == 2 and lines["items_expected"] == 0


def test_timing_stats():
    stats = timing_stats([1.0, 2.0, 3.0, 4.0, 100.0])
    assert stats["median"] == 3.0 and stats["max"] == 100.0 and stats["count"] == 5
    assert timing_stats([]) is None
