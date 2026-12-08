from pathlib import Path

import pytest

from app.evaluation.tests.conftest import make_extraction
from app.reporting.report import build_error_report, build_report, process_document
from app.validation.validator import validate_date, validate_invoice


def codes(validation: dict, severity: str | None = None) -> set[str]:
    return {issue["code"] for issue in validation["issues"]
            if severity is None or issue["severity"] == severity}


def status_of(invoice) -> str:
    return build_report({"filename": "x.pdf", "pages": []}, invoice, validate_invoice(invoice))["status"]


def test_consistent_invoice_passes():
    invoice = make_extraction()
    validation = validate_invoice(invoice)
    assert codes(validation) == set()
    assert status_of(invoice) == "PASSED"


def test_line_items_not_adding_up_to_subtotal_is_an_error():
    invoice = make_extraction(subtotal="350.00", total="385.00", tax="35.00")
    assert "LINE_ITEMS_SUBTOTAL_MISMATCH" in codes(validate_invoice(invoice), "error")
    assert status_of(invoice) == "FAILED"


def test_quantity_times_price_must_match_amount():
    items = [{"description": "Logo design", "quantity": "2", "unit_price": "200.00", "amount": "200.00"},
             {"description": "Business cards", "quantity": "2", "unit_price": "50.00", "amount": "100.00"}]
    assert "LINE_ITEM_AMOUNT_MISMATCH" in codes(validate_invoice(make_extraction(line_items=items)), "error")


def test_total_mismatch_is_a_warning():
    invoice = make_extraction(total="350.00")
    assert "TOTAL_MISMATCH" in codes(validate_invoice(invoice), "warning")
    assert status_of(invoice) == "NEEDS REVIEW"


def test_total_checked_with_tax_rate_when_no_tax_amount():
    ok = make_extraction(tax=None, missing_fields=["tax"])
    wrong = make_extraction(tax=None, total="345.00", missing_fields=["tax"])
    assert "TOTAL_MISMATCH" not in codes(validate_invoice(ok))
    assert "TOTAL_MISMATCH" in codes(validate_invoice(wrong))


def test_missing_tax_is_reported():
    invoice = make_extraction(tax=None, tax_rate=None, total="300.00")
    validation = validate_invoice(invoice)
    assert "MISSING_TAX" in codes(validation, "warning")
    assert status_of(invoice) == "NEEDS REVIEW"


@pytest.mark.parametrize("field", ["invoice_number", "invoice_date", "supplier_name", "customer_name", "total"])
def test_missing_required_field_fails(field):
    invoice = make_extraction(**{field: None})
    assert "MISSING_REQUIRED_FIELD" in codes(validate_invoice(invoice), "error")
    assert status_of(invoice) == "FAILED"


def test_unrecognized_date_fails():
    assert "INVALID_DATE" in codes(validate_invoice(make_extraction(invoice_date="sometime in spring")))


@pytest.mark.parametrize("text", ["2026-03-05", "05/03/2026", "05.03.2026", "5 Mar 2026",
                                  "March 5, 2026", "05 MARCH 2026"])
def test_common_date_formats_are_valid(text):
    assert validate_date(text)


def test_negative_amount_is_a_warning():
    invoice = make_extraction(tax="-30.00", total="270.00")
    assert "NEGATIVE_MONETARY_VALUE" in codes(validate_invoice(invoice), "warning")


def test_missing_currency_is_a_warning():
    assert "MISSING_CURRENCY" in codes(validate_invoice(make_extraction(currency=None)), "warning")


def test_uncertain_currency_is_not_reported_twice():
    validation = validate_invoice(make_extraction(currency=None, uncertain_fields=["currency"]))
    assert "MISSING_CURRENCY" not in codes(validation)
    assert "UNCERTAIN_EXTRACTION" in codes(validation)


def test_uncertain_field_needs_review():
    invoice = make_extraction(uncertain_fields=["supplier_name"], requires_review=True,
                              review_reasons=["The supplier was inferred from payment details only."])
    assert "UNCERTAIN_EXTRACTION" in codes(validate_invoice(invoice), "warning")
    assert status_of(invoice) == "NEEDS REVIEW"


def test_validation_never_changes_the_values():
    invoice = make_extraction(subtotal="999.00")
    validate_invoice(invoice)
    assert str(invoice.subtotal) == "999.00"


def test_report_lists_review_reasons_errors_first():
    invoice = make_extraction(subtotal="350.00", total="385.00", tax="35.00", currency=None)
    report = build_report({"filename": "x.pdf", "pages": []}, invoice, validate_invoice(invoice))
    assert report["review"]["reasons"][0].startswith("Line-item amounts sum to")
    assert report["validation"]["error_count"] >= 1


def test_pipeline_failure_gives_an_error_report_not_an_exception(tmp_path):
    broken = tmp_path / "evaltest_corrupt.png"
    broken.write_bytes(b"\x89PNG not really")
    report = process_document(broken)
    assert report["status"] == "ERROR"
    assert report["failed_stage"] == "ingestion"
    assert report["error"]


def test_error_report_shape():
    report = build_error_report(Path("a.pdf"), ValueError("boom"), {"total": 1.0})
    assert report["status"] == "ERROR" and report["error"] == "ValueError: boom"
