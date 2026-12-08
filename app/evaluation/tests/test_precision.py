import pytest

from app.evaluation.metrics.comparison import field_outcome, line_item_outcomes
from app.evaluation.metrics.precision.context import context_precision, summarize
from app.evaluation.metrics.precision.extraction import extraction_precision


@pytest.mark.parametrize("predicted, expected, outcome", [
    (100.0, 100.0, "tp"),
    (90.0, 100.0, "fp_fn"),
    (None, 100.0, "fn"),
    (5.0, None, "fp"),
    (None, None, "tn"),
    (None, [100.0, None], "tn"),
    (50.0, [100.0, None], "fp"),
])
def test_field_outcomes(predicted, expected, outcome):
    assert field_outcome("total", predicted, expected) == outcome


def test_skip_label_is_not_scored():
    assert field_outcome("supplier_name", "X", "skip") is None


def test_extraction_precision_by_hand():
    documents = [
        {"predicted": {"total": 100, "tax": 5, "supplier_name": "Acme", "customer_name": None},
         "expected": {"total": 100, "tax": None, "supplier_name": "Globex", "customer_name": "Initech"}},
        {"predicted": {"total": 200, "tax": 20},
         "expected": {"total": 200, "tax": 20}},
    ]
    result = extraction_precision(documents)

    assert result["overall"] == {"precision": 0.6, "tp": 3, "fp": 2, "extracted": 5}
    assert result["per_field"]["total"]["precision"] == 1.0
    assert result["per_field"]["tax"]["precision"] == 0.5
    assert result["per_field"]["supplier_name"]["precision"] == 0.0
    assert result["per_field"]["customer_name"]["precision"] is None


def test_precision_ignores_missed_values():
    documents = [{"predicted": {"total": 100}, "expected": {"total": 100, "tax": 10, "subtotal": 90}}]
    assert extraction_precision(documents)["overall"]["precision"] == 1.0


def test_line_item_precision_with_an_invented_and_a_missed_item():
    expected = [{"description": "Logo design", "quantity": 1, "unit_price": 200, "amount": 200},
                {"description": "Hosting", "quantity": 2, "unit_price": 40, "amount": 80},
                {"description": "Paper", "quantity": 5, "unit_price": 4, "amount": 20}]
    predicted = [{"description": "Hosting", "quantity": 2, "unit_price": 40, "amount": 80},
                 {"description": "Logo design", "quantity": 1, "unit_price": 200, "amount": 250},
                 {"description": "Coffee", "quantity": 1, "unit_price": 3, "amount": 3}]
    outcome = line_item_outcomes(predicted, expected)
    assert outcome == {"tp": 1, "fp": 2, "fn": 2, "predicted": 3, "expected": 3}

    result = extraction_precision([{"predicted": {"line_items": predicted},
                                    "expected": {"line_items": expected}}])
    assert result["line_items"]["precision"] == round(1 / 3, 4)


def passages(*files):
    return [{"source": {"filename": name}} for name in files]


def test_context_precision_all_relevant_first():
    score = context_precision(passages("a", "a", "b", "c"), {"a"})
    assert score["average_precision"] == 1.0
    assert score["precision_at_k"] == 0.5


def test_context_precision_rank_matters():
    assert context_precision(passages("b", "a", "c", "a"), {"a"})["average_precision"] == 0.5
    assert context_precision(passages("b", "c", "a", "a"), {"a"})["average_precision"] == 0.4167


def test_context_precision_nothing_relevant():
    score = context_precision(passages("b", "c"), {"a"})
    assert score["average_precision"] == 0.0 and score["relevant_retrieved"] == 0


def test_context_precision_several_target_documents():
    assert context_precision(passages("a", "b", "x"), {"a", "b"})["average_precision"] == 1.0


def test_question_without_target_is_not_scored():
    assert context_precision(passages("a"), set()) is None


def test_summary_averages_questions():
    scores = [context_precision(passages("a", "b"), {"a"}),
              context_precision(passages("b", "a"), {"a"}),
              None]
    summary = summarize(scores)
    assert summary == {"questions": 2, "context_precision": 0.75, "precision_at_k": 0.5,
                       "no_relevant_passage": 0}
