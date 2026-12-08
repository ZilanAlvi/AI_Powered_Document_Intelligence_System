import pytest

from app.evaluation.metrics.correctness.answer import answer_correctness, says_not_found, summarize

N = lambda value: {"type": "number", "value": value}  # noqa: E731
T = lambda value: {"type": "text", "value": value}    # noqa: E731


@pytest.mark.parametrize("answer", [
    "The total of invoice EV-22 is Tk 2,196.50 [1].",
    "Total due: 2.196,50 (BDT).",
    "It comes to 2196.5 BDT.",
])
def test_number_in_any_format(answer):
    assert answer_correctness(answer, [N(2196.5)])["correct"]


def test_wrong_number():
    result = answer_correctness("The total is Tk 2,196.00.", [N(2196.5)])
    assert not result["correct"] and result["score"] == 0.0


def test_partial_credit():
    result = answer_correctness("The supplier is Atlas Logistics GmbH.", [T("Atlas Logistics GmbH"), N(2196.5)])
    assert not result["correct"] and result["score"] == 0.5


def test_citation_numbers_are_not_mistaken_for_values():
    assert not answer_correctness("The quantity is not shown [1].", [N(1)])["correct"]


@pytest.mark.parametrize("answer, status, ok", [
    ("Invoice EV-7 failed validation because the line items do not add up.", "FAILED", True),
    ("Its validation status is needs review.", "NEEDS REVIEW", True),
    ("The invoice needs_review.", "NEEDS REVIEW", True),
    ("The invoice passed validation.", "FAILED", False),
])
def test_status(answer, status, ok):
    assert answer_correctness(answer, [{"type": "status", "value": status}])["correct"] is ok


@pytest.mark.parametrize("answer", [
    "No tax amount is printed on invoice EV-3; only the subtotal and total are shown.",
    "The documents do not contain an invoice from Contoso.",
    "I could not find that information.",
    "The tax amount is not stated on the invoice.",
])
def test_not_found_phrasings(answer):
    assert says_not_found(answer)


def test_not_found_question():
    expected = [{"type": "not_found", "forbidden": [30.0]}]
    assert answer_correctness("No tax amount is printed on this invoice.", expected)["correct"]
    invented = answer_correctness("The tax is not printed, but at 10% it would be 30.00.", expected)
    assert not invented["correct"] and invented["stated_forbidden_values"] == [30.0]
    assert not answer_correctness("The tax is 30.00.", expected)["correct"]


def test_summary_by_type():
    scores = [answer_correctness("Total 5", [N(5)]), answer_correctness("Total 6", [N(5)]),
              answer_correctness("Not found.", [{"type": "not_found"}])]
    summary = summarize(scores, ["total", "total", "missing"])
    assert summary["questions"] == 3 and summary["accuracy"] == round(2 / 3, 4)
    assert summary["refusal_accuracy"] == 1.0
    assert summary["by_type"] == {"missing": 1.0, "total": 0.5}
