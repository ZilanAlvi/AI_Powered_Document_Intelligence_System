import json
import os
from types import SimpleNamespace

import pytest

from app.evaluation.metrics.faithfulness.extraction import extraction_faithfulness
from app.evaluation.metrics.faithfulness.judge import (
    judge_faithfulness, strip_citations, summarize,
)


def test_invented_values_by_hand():
    documents = [
        {"file": "a", "predicted": {"tax": 30, "tax_rate": None, "total": 330},
         "expected": {"tax": None, "tax_rate": None, "total": 330}},
        {"file": "b", "predicted": {"tax": None}, "expected": {"tax": None}},
    ]
    result = extraction_faithfulness(documents)
    assert result["absent_fields"] == 3 and result["invented_fields"] == 1
    assert result["hallucination_rate"] == round(1 / 3, 4)
    assert result["faithfulness"] == round(1 - 1 / 3, 4)
    assert result["per_field"]["tax"]["hallucination_rate"] == 0.5
    assert result["examples"] == [{"file": "a", "field": "tax", "invented_value": 30}]


def test_fields_that_may_be_empty_or_filled_do_not_count():
    result = extraction_faithfulness([{"predicted": {"currency": "USD"}, "expected": {"currency": ["USD", None]}}])
    assert result["absent_fields"] == 0 and result["hallucination_rate"] is None


def test_invented_line_items():
    expected = [{"description": "Logo design", "quantity": 1, "unit_price": 200, "amount": 200}]
    predicted = expected + [{"description": "Free coffee", "quantity": 1, "unit_price": 3, "amount": 3}]
    result = extraction_faithfulness([{"predicted": {"line_items": predicted}, "expected": {"line_items": expected}}])
    assert result["line_items"] == {"extracted": 2, "invented": 1, "invented_rate": 0.5}


PASSAGES = [{"source": {"filename": "inv.pdf", "chunk_type": "invoice_summary"},
             "content": "Invoice EV-22. Supplier: Atlas Logistics GmbH. Total: Tk 2,196.50"}]


def fake_judge(*contents):
    queue = list(contents)
    seen = []

    def create(**kwargs):
        seen.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=queue.pop(0)))])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, seen


def verdicts(*claims):
    return json.dumps({"claims": [{"claim": c, "verdict": v, "quote": q, "reason": ""} for c, v, q in claims]})


def test_all_claims_supported():
    client, seen = fake_judge(verdicts(("The total is 2,196.50", "supported", "Total: Tk 2,196.50"),
                                       ("The supplier is Atlas Logistics", "supported", "Supplier: Atlas Logistics GmbH")))
    score = judge_faithfulness("The total is Tk 2,196.50 [1], from Atlas Logistics [1].", PASSAGES,
                               client=client, model="judge")
    assert score["faithfulness"] == 1.0 and score["total"] == 2
    prompt = seen[0]["messages"][1]["content"]
    assert "Atlas Logistics GmbH" in prompt and "[1]." not in prompt
    assert seen[0]["temperature"] == 0


def test_unsupported_claim_lowers_the_score():
    client, _ = fake_judge(verdicts(("The total is 2,196.50", "supported", "Total: Tk 2,196.50"),
                                    ("It is due on 1 July", "not_supported", "")))
    assert judge_faithfulness("...", PASSAGES, client=client, model="judge")["faithfulness"] == 0.5


def test_supported_verdict_needs_a_real_quote():
    client, _ = fake_judge(verdicts(("The total is 9,999", "supported", "Total: 9,999.00")))
    score = judge_faithfulness("The total is 9,999.", PASSAGES, client=client, model="judge")
    assert score["faithfulness"] == 0.0
    assert "quote not found" in score["claims"][0]["reason"]


def test_answer_without_claims_is_not_scored():
    client, _ = fake_judge(json.dumps({"claims": []}))
    score = judge_faithfulness("I could not find that invoice.", PASSAGES, client=client, model="judge")
    assert score["faithfulness"] is None


def test_invalid_judge_json_is_retried_then_fails():
    client, seen = fake_judge("not json", verdicts(("x", "supported", "Invoice EV-22")))
    assert judge_faithfulness("x", PASSAGES, client=client, model="judge")["faithfulness"] == 1.0
    assert len(seen) == 2

    client, _ = fake_judge("nope", "{\"verdicts\": []}")
    with pytest.raises(ValueError):
        judge_faithfulness("x", PASSAGES, client=client, model="judge")


def test_strip_citations():
    assert strip_citations("Total 5 [1][2]. Supplier X [3].") == "Total 5. Supplier X."


def test_summary():
    scores = [{"faithfulness": 1.0, "supported": 2, "total": 2},
              {"faithfulness": 0.5, "supported": 1, "total": 2},
              {"faithfulness": None, "supported": 0, "total": 0}]
    assert summarize(scores) == {"answers": 2, "faithfulness": 0.75, "fully_faithful": 1, "claims": 4,
                                 "unsupported_claims": 1, "not_scored_no_claims": 1}


@pytest.mark.llm
@pytest.mark.skipif(os.getenv("RUN_LLM_TESTS") != "1", reason="set RUN_LLM_TESTS=1 to call the judge")
def test_live_judge_tells_faithful_from_invented():
    good = judge_faithfulness("The total of invoice EV-22 is Tk 2,196.50, issued by Atlas Logistics GmbH.", PASSAGES)
    bad = judge_faithfulness("The total of invoice EV-22 is Tk 2,196.50 and it was paid by bank transfer "
                             "on 3 May 2026.", PASSAGES)
    assert good["faithfulness"] == 1.0
    assert bad["faithfulness"] < 1.0


def test_quote_may_join_table_cells():
    from app.evaluation.metrics.faithfulness.judge import _flat, quote_in_passages
    evidence = _flat("ISSUED TO: | INVOICE NO: | 01234\nRichard Sanchez | DATE: 11.02.2030")
    assert quote_in_passages("ISSUED TO: | Richard Sanchez", evidence)
    assert quote_in_passages("INVOICE NO: ... 01234", evidence)
    assert not quote_in_passages("ISSUED TO: | Maria Lopez", evidence)
    assert not quote_in_passages("", evidence)


def test_judge_models_order_and_no_self_grading(monkeypatch):
    from app.evaluation.metrics.faithfulness.judge import judge_models
    monkeypatch.setenv("JUDGE_MODEL", "judge-a")
    monkeypatch.setenv("JUDGE_FALLBACK_MODELS", "judge-b, answer-model, fallback:groq-model, judge-a")
    monkeypatch.setenv("LLM_MODEL", "answer-model")
    monkeypatch.delenv("ANSWER_MODEL", raising=False)
    assert judge_models() == ["judge-a", "judge-b", "fallback:groq-model"]


def test_rate_limited_judge_falls_back(monkeypatch):
    import app.evaluation.metrics.faithfulness.judge as judge
    monkeypatch.setenv("JUDGE_MODEL", "judge-a")
    monkeypatch.setenv("JUDGE_FALLBACK_MODELS", "judge-b")
    calls = []

    def fake(answer, passages, client, model):
        calls.append(model)
        if model == "judge-a":
            raise RuntimeError("Error code: 429")
        return {"faithfulness": 1.0, "claims": [], "supported": 1, "total": 1, "judge_model": model}

    monkeypatch.setattr(judge, "_judge_with", fake)
    monkeypatch.setattr(judge, "judge_client", lambda: object())
    assert judge.judge_faithfulness("x", PASSAGES)["judge_model"] == "judge-b"
    assert calls == ["judge-a", "judge-b"]
