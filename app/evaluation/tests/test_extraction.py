import json
import os
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.extraction.extractor import extract_invoice, normalize_llm_extraction
from app.extraction.schemas import InvoiceExtraction, parse_decimal


@pytest.mark.parametrize("raw, expected", [
    ("$1,234.56", "1234.56"), ("1.234,56", "1234.56"), ("USD 50", "50"), ("Tk 500", "500"),
    ("500/-", "500"), ("10%", "10"), ("(100)", "-100"), ("-5", "-5"), ("1,23,456", "123456"),
    ("€ 99,5", "99.5"), (250, "250"), (12.5, "12.5"), ("1.234.567", "1234567"),
])
def test_parse_decimal_reads_printed_numbers(raw, expected):
    value, valid = parse_decimal(raw)
    assert valid and value == Decimal(expected)


@pytest.mark.parametrize("raw", ["$10O", "1O0", "abc", True])
def test_parse_decimal_rejects_ocr_garbage(raw):
    value, valid = parse_decimal(raw)
    assert value is None and not valid


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_parse_decimal_empty_is_missing_not_invalid(raw):
    assert parse_decimal(raw) == (None, True)


DOCUMENT_TEXT = """Northwind Traders Ltd
INVOICE  Invoice No: INV-2041  Date: 2026-03-05
Bill To: Acme Corporation
Logo design 1 200.00 200.00
Subtotal 200.00  Tax (10%) 20.00  Total (USD) 220.00"""


def answer(**overrides) -> dict:
    data = {
        "document_type": "invoice",
        "invoice_number": {"value": "INV-2041", "evidence": "Invoice No: INV-2041"},
        "invoice_date": {"value": "2026-03-05", "evidence": "Date: 2026-03-05"},
        "supplier_name": {"value": "Northwind Traders Ltd", "basis": "letterhead",
                          "evidence": "Northwind Traders Ltd"},
        "customer_name": {"value": "Acme Corporation", "evidence": "Bill To: Acme Corporation"},
        "currency": {"value": "USD", "evidence": "Total (USD)"},
        "subtotal": "200.00", "tax": "20.00", "tax_rate": "10", "total": "220.00",
        "line_items": [{"description": "Logo design", "quantity": 1, "unit_price": "200.00",
                        "amount": "200.00"}],
        "uncertain_fields": [], "missing_fields": [], "requires_review": False, "review_reasons": [],
    }
    data.update(overrides)
    return data


def test_clean_answer_is_accepted_unchanged():
    result = normalize_llm_extraction(answer(), DOCUMENT_TEXT)

    assert result["invoice_number"] == "INV-2041"
    assert result["supplier_basis"] == "letterhead"
    assert result["total"] == Decimal("220.00")
    assert result["line_items"][0]["amount"] == Decimal("200.00")
    assert result["uncertain_fields"] == [] and result["missing_fields"] == []
    assert result["requires_review"] is False
    InvoiceExtraction.model_validate(result)


def test_invented_value_not_in_document_is_discarded():
    result = normalize_llm_extraction(answer(customer_name="Globex Retail Ltd"), DOCUMENT_TEXT)

    assert result["customer_name"] is None
    assert "customer_name" in result["uncertain_fields"]
    assert any("not found in the document" in reason for reason in result["review_reasons"])


def test_unreadable_number_becomes_null_and_uncertain():
    result = normalize_llm_extraction(answer(total="$22O.00"), DOCUMENT_TEXT)

    assert result["total"] is None
    assert "total" in result["uncertain_fields"]
    assert result["requires_review"]


def test_supplier_from_payment_details_is_uncertain():
    supplier = {"value": "Northwind Traders Ltd", "basis": "payment_details"}
    result = normalize_llm_extraction(answer(supplier_name=supplier), DOCUMENT_TEXT)

    assert result["supplier_name"] == "Northwind Traders Ltd"
    assert "supplier_name" in result["uncertain_fields"]
    assert any("payment details" in reason for reason in result["review_reasons"])


def test_supplier_equal_to_customer_is_flagged():
    result = normalize_llm_extraction(
        answer(customer_name={"value": "Northwind Traders Ltd"}), DOCUMENT_TEXT)
    assert "supplier_name" in result["uncertain_fields"]


def test_currency_symbol_only_is_not_a_currency_code():
    result = normalize_llm_extraction(answer(currency={"value": "USD", "evidence": "$"}), DOCUMENT_TEXT)

    assert result["currency"] is None
    assert "currency" in result["uncertain_fields"]


def test_tax_is_never_calculated_from_the_rate():
    result = normalize_llm_extraction(answer(tax=None), DOCUMENT_TEXT)

    assert result["tax"] is None
    assert result["tax_rate"] == Decimal("10")
    assert "tax" in result["missing_fields"]
    assert any("not calculated" in reason for reason in result["review_reasons"])


def test_missing_important_field_is_reported():
    result = normalize_llm_extraction(answer(invoice_number=None), DOCUMENT_TEXT)

    assert "invoice_number" in result["missing_fields"]
    assert result["requires_review"]


def test_non_invoice_document_is_flagged():
    result = normalize_llm_extraction(answer(document_type="receipt"), DOCUMENT_TEXT)
    assert any("not as an invoice" in reason for reason in result["review_reasons"])


def test_alternative_key_names_are_understood():
    data = answer()
    data.pop("tax")
    data["tax_amount"] = "20.00"
    data["line_items"] = [{"description": "Logo design", "line_total": "200.00"}]
    result = normalize_llm_extraction(data, DOCUMENT_TEXT)

    assert result["tax"] == Decimal("20.00")
    assert result["line_items"][0]["amount"] == Decimal("200.00")


def test_answer_must_be_an_object():
    with pytest.raises(ValueError):
        normalize_llm_extraction(["not", "an", "object"])


class FakeClient:
    def __init__(self, *contents):
        self.contents = list(contents)
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        assert kwargs["response_format"] == {"type": "json_object"}
        assert kwargs["temperature"] == 0
        content = self.contents.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                               usage=None)


DOCUMENT = {"filename": "invoice.pdf", "text": DOCUMENT_TEXT, "tables": [], "sheets": [], "pages": []}


@pytest.fixture(autouse=True)
def model_name(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", os.getenv("LLM_MODEL") or "test-model")


def test_extraction_returns_a_validated_invoice():
    client = FakeClient(json.dumps(answer()))
    invoice = extract_invoice(DOCUMENT, client=client)

    assert isinstance(invoice, InvoiceExtraction)
    assert invoice.invoice_number == "INV-2041"
    assert invoice.total == Decimal("220.00")
    assert client.calls == 1


def test_invalid_json_is_retried_once():
    client = FakeClient("this is not json", json.dumps(answer()))
    assert extract_invoice(DOCUMENT, client=client).invoice_number == "INV-2041"
    assert client.calls == 2


def test_invalid_json_twice_fails():
    client = FakeClient("{broken", "")
    with pytest.raises(ValueError, match="empty response|invalid invoice extraction"):
        extract_invoice(DOCUMENT, client=client)


def test_empty_document_is_not_sent_to_the_model():
    client = FakeClient()
    with pytest.raises(ValueError, match="empty document"):
        extract_invoice({**DOCUMENT, "status": "empty"}, client=client)
    with pytest.raises(ValueError, match="no usable content"):
        extract_invoice({"filename": "x", "text": "", "tables": [], "sheets": []}, client=client)
    assert client.calls == 0


def test_missing_model_setting_fails(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(ValueError, match="LLM_MODEL"):
        extract_invoice(DOCUMENT, client=FakeClient(json.dumps(answer())))


def test_network_error_is_raised_to_the_caller():
    class Down(FakeClient):
        def _create(self, **kwargs):
            raise ConnectionError("Gemini unreachable")
    client = Down()
    client.chat = SimpleNamespace(completions=SimpleNamespace(create=client._create))
    with pytest.raises(ConnectionError):
        extract_invoice(DOCUMENT, client=client)


@pytest.mark.llm
@pytest.mark.skipif(os.getenv("RUN_LLM_TESTS") != "1", reason="set RUN_LLM_TESTS=1 to call Gemini")
def test_live_extraction_of_a_text_pdf(first_of):
    from app.evaluation.metrics import field_correct
    from app.ingestion.processor import process_file

    path, label = first_of("pdf", "text_layer", scenario="normal")
    invoice = extract_invoice(process_file(str(path)))
    expected = label["expected"]

    assert field_correct("invoice_number", invoice.invoice_number, expected["invoice_number"])
    assert field_correct("total", invoice.total, expected["total"])
    assert len(invoice.line_items) == len(expected["line_items"])
