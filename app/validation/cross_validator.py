from decimal import Decimal, InvalidOperation
from typing import Any


DEFAULT_TOLERANCE = Decimal("0.02")


def get_value(document: dict, *keys: str) -> Any:
    for key in keys:
        value = document.get(key)

        if value is not None and value != "":
            return value

    return None


def normalize_text(value: Any) -> str | None:
    if value is None:
        return None

    return " ".join(str(value).strip().lower().split())


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None

    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def add_discrepancy(
    discrepancies: list,
    field: str,
    invoice_value: Any,
    reference_value: Any,
    message: str,
):
    discrepancies.append({
        "field": field,
        "invoice_value": str(invoice_value),
        "reference_value": str(reference_value),
        "message": message,
    })


def compare_documents(
    invoice: dict,
    reference_document: dict,
    tolerance: Decimal = DEFAULT_TOLERANCE,
) -> dict:
    if not isinstance(invoice, dict):
        raise TypeError("invoice must be a dictionary.")

    if not isinstance(reference_document, dict):
        raise TypeError(
            "reference_document must be a dictionary."
        )

    discrepancies = []
    warnings = []
    match_reasons = []

    invoice_type = normalize_text(
        invoice.get("document_type")
    )

    reference_type = normalize_text(
        reference_document.get("document_type")
    )

    invoice_po = get_value(
        invoice,
        "purchase_order_number",
        "po_number",
    )

    reference_po = get_value(
        reference_document,
        "purchase_order_number",
        "po_number",
    )

    if invoice_po and reference_po:
        if normalize_text(invoice_po) != normalize_text(reference_po):
            return {
                "is_matched": False,
                "is_consistent": False,
                "requires_review": True,
                "match_reasons": [],
                "discrepancies": [],
                "warnings": [
                    "Purchase-order references do not match. "
                    "The documents were not compared."
                ],
            }

        match_reasons.append("Purchase-order reference matches.")

    else:
        return {
            "is_matched": False,
            "is_consistent": None,
            "requires_review": True,
            "match_reasons": [],
            "discrepancies": [],
            "warnings": [
                "A shared purchase-order reference was not found. "
                "Unable to establish a reliable document relationship."
            ],
        }

    invoice_supplier = get_value(
        invoice,
        "supplier_name",
        "vendor_name",
    )

    reference_supplier = get_value(
        reference_document,
        "supplier_name",
        "vendor_name",
    )

    if invoice_supplier and reference_supplier:
        if normalize_text(invoice_supplier) != normalize_text(
            reference_supplier
        ):
            add_discrepancy(
                discrepancies,
                "supplier_name",
                invoice_supplier,
                reference_supplier,
                "Supplier names do not match.",
            )
        else:
            match_reasons.append("Supplier name matches.")

    else:
        warnings.append(
            "Supplier name is missing from one or both documents."
        )

    invoice_customer = get_value(
        invoice,
        "customer_name",
        "buyer_name",
    )

    reference_customer = get_value(
        reference_document,
        "customer_name",
        "buyer_name",
    )

    if invoice_customer and reference_customer:
        if normalize_text(invoice_customer) != normalize_text(
            reference_customer
        ):
            add_discrepancy(
                discrepancies,
                "customer_name",
                invoice_customer,
                reference_customer,
                "Customer or buyer names do not match.",
            )
        else:
            match_reasons.append("Customer name matches.")

    else:
        warnings.append(
            "Customer name is missing from one or both documents."
        )

    invoice_currency = get_value(invoice, "currency")
    reference_currency = get_value(
        reference_document,
        "currency",
    )

    if invoice_currency and reference_currency:
        if normalize_text(invoice_currency) != normalize_text(
            reference_currency
        ):
            add_discrepancy(
                discrepancies,
                "currency",
                invoice_currency,
                reference_currency,
                "Invoice and reference document currencies differ.",
            )
    else:
        warnings.append(
            "Currency could not be compared because it is missing."
        )

    invoice_total = to_decimal(
        get_value(invoice, "total", "grand_total")
    )

    reference_total = to_decimal(
        get_value(reference_document, "total", "grand_total")
    )

    if invoice_total is not None and reference_total is not None:
        if abs(invoice_total - reference_total) > tolerance:
            add_discrepancy(
                discrepancies,
                "total",
                invoice_total,
                reference_total,
                "Invoice total differs from the reference document total.",
            )
    else:
        warnings.append(
            "Total could not be compared because one or both values "
            "are missing or invalid."
        )

    invoice_items = invoice.get("line_items") or []
    reference_items = reference_document.get("line_items") or []

    if invoice_items and reference_items:
        def item_description(item):
            return normalize_text(
                item.get("description")
            ) if isinstance(item, dict) else None

        invoice_item_map = {
            item_description(item): item
            for item in invoice_items
            if item_description(item)
        }

        reference_item_map = {
            item_description(item): item
            for item in reference_items
            if item_description(item)
        }

        for description, invoice_item in invoice_item_map.items():
            reference_item = reference_item_map.get(description)

            if reference_item is None:
                warnings.append(
                    f"Line item '{description}' was not found "
                    "in the reference document."
                )
                continue

            invoice_quantity = to_decimal(
                invoice_item.get("quantity")
            )

            reference_quantity = to_decimal(
                reference_item.get("quantity")
            )

            if (
                invoice_quantity is not None
                and reference_quantity is not None
                and abs(invoice_quantity - reference_quantity) > tolerance
            ):
                add_discrepancy(
                    discrepancies,
                    f"line_items.{description}.quantity",
                    invoice_quantity,
                    reference_quantity,
                    f"Quantity mismatch for '{description}'.",
                )

            invoice_price = to_decimal(
                invoice_item.get("unit_price")
            )

            reference_price = to_decimal(
                reference_item.get("unit_price")
            )

            if (
                invoice_price is not None
                and reference_price is not None
                and abs(invoice_price - reference_price) > tolerance
            ):
                add_discrepancy(
                    discrepancies,
                    f"line_items.{description}.unit_price",
                    invoice_price,
                    reference_price,
                    f"Unit price mismatch for '{description}'.",
                )

        for description in reference_item_map:
            if description not in invoice_item_map:
                warnings.append(
                    f"Reference line item '{description}' "
                    "was not found in the invoice."
                )

    elif invoice_items or reference_items:
        warnings.append(
            "Line items are available in only one document; "
            "line-item comparison was skipped."
        )

    is_consistent = len(discrepancies) == 0

    return {
        "invoice_document_type": invoice_type,
        "reference_document_type": reference_type,
        "is_matched": True,
        "is_consistent": is_consistent,
        "requires_review": bool(discrepancies or warnings),
        "match_reasons": match_reasons,
        "discrepancies": discrepancies,
        "warnings": warnings,
        "summary": {
            "discrepancy_count": len(discrepancies),
            "warning_count": len(warnings),
        },
    }
