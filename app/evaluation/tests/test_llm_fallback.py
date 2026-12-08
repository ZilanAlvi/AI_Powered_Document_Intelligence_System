from types import SimpleNamespace

import pytest

from app.services import llm


class FakeProvider:
    def __init__(self, name, fail=None):
        self.name, self.fail, self.calls = name, fail, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise self.fail
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=f"answer from {self.name}"))])


@pytest.fixture
def providers(monkeypatch):
    def setup(primary_fail=None, fallback_fail=None, fallback=True):
        primary = FakeProvider("gemini", primary_fail)
        backup = FakeProvider("groq", fallback_fail)
        monkeypatch.setattr(llm, "primary_client", lambda: primary)
        monkeypatch.setattr(llm, "fallback_client", lambda: backup)
        monkeypatch.setattr(llm, "_primary_down_until", 0.0)
        monkeypatch.setenv("LLM_MODEL", "gemini-test")
        if fallback:
            monkeypatch.setenv("FALLBACK_LLM_API_KEY", "x")
            monkeypatch.setenv("FALLBACK_LLM_MODEL", "llama-test")
        else:
            monkeypatch.delenv("FALLBACK_LLM_API_KEY", raising=False)
            monkeypatch.delenv("FALLBACK_LLM_MODEL", raising=False)
        return primary, backup
    return setup


MESSAGES = [{"role": "user", "content": "hi"}]


def test_primary_answers_and_fallback_is_untouched(providers):
    primary, backup = providers()
    result = llm.complete(MESSAGES, temperature=0)
    assert result.content == "answer from gemini" and result.model == "gemini-test" and not result.fallback
    assert primary.calls[0]["model"] == "gemini-test" and primary.calls[0]["temperature"] == 0
    assert backup.calls == []
    assert llm.last_model() == "gemini-test"


def test_fallback_answers_when_primary_fails(providers):
    primary, backup = providers(primary_fail=TimeoutError("Gemini timed out"))
    result = llm.complete(MESSAGES, response_format={"type": "json_object"})
    assert result.content == "answer from groq" and result.fallback
    assert result.model == "fallback:llama-test"
    assert backup.calls[0]["model"] == "llama-test"
    assert backup.calls[0]["response_format"] == {"type": "json_object"}
    assert llm.last_model() == "fallback:llama-test"


def test_primary_is_skipped_while_cooling_down(providers):
    primary, backup = providers(primary_fail=ConnectionError("down"))
    llm.complete(MESSAGES)
    llm.complete(MESSAGES)
    assert len(primary.calls) == 1
    assert len(backup.calls) == 2
    assert llm.status()["primary_cooling_down_seconds"] > 0


def test_both_failing_raises_with_both_reasons(providers):
    providers(primary_fail=ConnectionError("gemini down"), fallback_fail=ConnectionError("groq down"))
    with pytest.raises(RuntimeError, match="gemini down.*groq down"):
        llm.complete(MESSAGES)


def test_without_fallback_the_error_is_raised_as_before(providers):
    providers(primary_fail=ConnectionError("gemini down"), fallback=False)
    with pytest.raises(ConnectionError, match="gemini down"):
        llm.complete(MESSAGES)


def test_extraction_uses_the_gateway(providers, monkeypatch):
    import json
    from app.extraction.extractor import extract_invoice

    answer = {"document_type": "invoice", "invoice_number": "INV-1", "total": "10",
              "supplier_name": {"value": "Acme", "basis": "letterhead"}}

    class JsonProvider(FakeProvider):
        def _create(self, **kwargs):
            self.calls.append(kwargs)
            if self.fail:
                raise self.fail
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))],
                                   usage=None)

    providers()
    primary, backup = JsonProvider("gemini", ConnectionError("down")), JsonProvider("groq")
    monkeypatch.setattr(llm, "primary_client", lambda: primary)
    monkeypatch.setattr(llm, "fallback_client", lambda: backup)

    invoice = extract_invoice({"filename": "x.txt", "text": "INV-1 Acme total 10", "tables": [], "sheets": []})
    assert invoice.invoice_number == "INV-1"
    assert len(backup.calls) == 1 and llm.last_model() == "fallback:llama-test"
