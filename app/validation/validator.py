from decimal import Decimal, InvalidOperation
from datetime import date, datetime
from typing import Any

from app.extraction.schemas import InvoiceExtraction


DEFAULT_TOLERANCE = Decimal("0.02")

REQUIRED_FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "total",
]

MONEY_FIELDS = [
    "subtotal",
    "tax",
    "total",
]


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None

    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def add_issue(
    issues: list,
    code: str,
    message: str,
    severity: str = "error",
    field: str | None = None,
):
    issues.append({
        "code": code,
        "message": message,
        "severity": severity,
        "field": field,
    })


def validate_date(value: str) -> bool:
    if not value:
        return False

    formats = [
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%m-%d-%Y",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%Y/%m/%d",
        "%d.%m.%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
    ]

    for fmt in formats:
        try:
            datetime.strptime(value.strip(), fmt)
            return True
        except ValueError:
            continue

    try:
        date.fromisoformat(value.strip())
        return True
    except ValueError:
        return False


def validate_invoice(
    invoice: InvoiceExtraction | dict,
    tolerance: Decimal = DEFAULT_TOLERANCE,
) -> dict:
    if isinstance(invoice, InvoiceExtraction):
        data = invoice.model_dump(mode="python")
    elif isinstance(invoice, dict):
        data = invoice
    else:
        raise TypeError(
            "invoice must be an InvoiceExtraction object or dictionary."
        )

    issues = []
    warnings = []

    for field in REQUIRED_FIELDS:
        value = data.get(field)

        if value is None or (
            isinstance(value, str) and not value.strip()
        ):
            add_issue(
                issues,
                code="MISSING_REQUIRED_FIELD",
                message=f"Required field '{field}' is missing.",
                field=field,
            )

    for field in ["invoice_date"]:
        value = data.get(field)

        if value is not None and not validate_date(str(value)):
            add_issue(
                issues,
                code="INVALID_DATE",
                message=f"'{field}' has an unrecognized date format.",
                field=field,
            )

    money_values = {}

    for field in MONEY_FIELDS:
        value = data.get(field)

        if value is None:
            money_values[field] = None
            continue

        amount = to_decimal(value)

        if amount is None:
            add_issue(
                issues,
                code="INVALID_MONETARY_VALUE",
                message=f"'{field}' is not a valid numeric amount.",
                field=field,
            )
            money_values[field] = None
            continue

        money_values[field] = amount

        if amount < 0:
            add_issue(
                issues,
                code="NEGATIVE_MONETARY_VALUE",
                message=f"'{field}' contains a negative amount.",
                severity="warning",
                field=field,
            )

    line_items = data.get("line_items") or []
    line_item_amounts = []

    for index, item in enumerate(line_items):
        if hasattr(item, "model_dump"):
            item = item.model_dump(mode="python")

        if not isinstance(item, dict):
            add_issue(
                issues,
                code="INVALID_LINE_ITEM",
                message=f"Line item {index + 1} is not a valid object.",
                field="line_items",
            )
            continue

        quantity = to_decimal(item.get("quantity"))
        unit_price = to_decimal(item.get("unit_price"))
        amount = to_decimal(item.get("amount"))

        if amount is not None:
            line_item_amounts.append(amount)

        if (
            quantity is not None
            and unit_price is not None
            and amount is not None
            and abs(quantity * unit_price - amount) > tolerance
        ):
            add_issue(
                issues,
                code="LINE_ITEM_AMOUNT_MISMATCH",
                message=(
                    f"Line item {index + 1}: quantity × unit price "
                    f"({quantity * unit_price}) does not match the "
                    f"reported amount ({amount})."
                ),
                field=f"line_items[{index}].amount",
            )

    subtotal = money_values.get("subtotal")

    if (
        subtotal is not None
        and line_items
        and len(line_item_amounts) == len(line_items)
    ):
        calculated_subtotal = sum(
            line_item_amounts,
            Decimal("0"),
        )

        if abs(calculated_subtotal - subtotal) > tolerance:
            add_issue(
                issues,
                code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                message=(
                    f"Line-item amounts sum to {calculated_subtotal}, "
                    f"but the reported subtotal is {subtotal}."
                ),
                field="subtotal",
            )

    subtotal = money_values.get("subtotal")
    tax = money_values.get("tax")
    total = money_values.get("total")
    tax_rate = to_decimal(data.get("tax_rate"))

    if subtotal is not None and total is not None:
        if tax is not None:
            expected_total = subtotal + tax
            basis = f"subtotal {subtotal} + tax {tax}"
        elif tax_rate is not None:
            expected_total = (
                subtotal * (Decimal("1") + tax_rate / Decimal("100"))
            ).quantize(Decimal("0.01"))
            basis = f"subtotal {subtotal} + {tax_rate}% tax"
        else:
            expected_total = subtotal
            basis = f"subtotal {subtotal} (no tax printed)"

        if abs(expected_total - total) > tolerance:
            add_issue(
                issues,
                code="TOTAL_MISMATCH",
                message=(
                    f"Expected total {expected_total} from {basis}, "
                    f"but the invoice reports {total} (difference may be "
                    "an unextracted discount or charge)."
                ),
                severity="warning",
                field="total",
            )

    elif total is not None:
        warnings.append(
            "Total could not be verified because the subtotal is missing."
        )

    currency = data.get("currency")

    if not currency and "currency" not in (data.get("uncertain_fields") or []):
        add_issue(
            issues,
            code="MISSING_CURRENCY",
            message="Invoice currency was not identified.",
            severity="warning",
            field="currency",
        )

    uncertain_fields = data.get("uncertain_fields") or []

    if data.get("tax") is None and "tax" not in uncertain_fields:
        tax_rate_value = to_decimal(data.get("tax_rate"))

        add_issue(
            issues,
            code="MISSING_TAX",
            message=(
                f"Tax amount is not printed; only a tax rate of "
                f"{tax_rate_value}% is shown."
                if tax_rate_value is not None
                else "No tax amount was found on the invoice."
            ),
            severity="warning",
            field="tax",
        )


    for field in uncertain_fields:
        add_issue(
            issues,
            code="UNCERTAIN_EXTRACTION",
            message=f"Extraction of '{field}' requires human review.",
            severity="warning",
            field=field,
        )

    missing_fields = data.get("missing_fields") or []

    for field in missing_fields:
        if field not in REQUIRED_FIELDS and field not in ("tax", "tax_rate", "currency"):
            add_issue(
                issues,
                code="MISSING_OPTIONAL_FIELD",
                message=f"'{field}' was not found in the invoice.",
                severity="warning",
                field=field,
            )

    errors = [
        issue for issue in issues
        if issue["severity"] == "error"
    ]

    issue_warnings = [
        issue for issue in issues
        if issue["severity"] == "warning"
    ]

    all_warnings = warnings + [
        issue["message"] for issue in issue_warnings
    ]

    requires_review = bool(
        errors
        or issue_warnings
        or data.get("requires_review", False)
    )

    return {
        "document_type": "invoice",
        "is_valid": len(errors) == 0,
        "requires_review": requires_review,
        "summary": {
            "error_count": len(errors),
            "warning_count": len(issue_warnings) + len(warnings),
        },
        "errors": errors,
        "warnings": all_warnings,
        "issues": issues,
        "notes": warnings,
    }
