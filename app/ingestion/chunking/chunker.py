from __future__ import annotations

from decimal import Decimal
from typing import Any


MAX_CHARS = 1500
OVERLAP_CHARS = 200


def _fmt(value: Any) -> str | None:
    if value is None:
        return None

    if isinstance(value, (Decimal, int, float)):
        number = Decimal(str(value)).normalize()
        text = format(number, "f")
        return text

    return str(value)


def build_invoice_summary(invoice: dict, line_items: list[dict], filename: str | None = None) -> str:
    def field(label: str, value: Any, missing: str = "not stated") -> str:
        text = _fmt(value)
        return f"{label}: {text if text not in (None, '') else missing}."

    parts = [
        f"Invoice {invoice.get('invoice_number') or '(number not stated)'}"
        + (f" dated {invoice['invoice_date']}" if invoice.get("invoice_date") else "")
        + ".",
        field("Supplier", invoice.get("supplier_name")),
        field("Customer", invoice.get("customer_name")),
        field("Currency", invoice.get("currency")),
    ]

    if line_items:
        rows = []

        for item in line_items:
            details = []
            if item.get("quantity") is not None:
                details.append(f"quantity {_fmt(item['quantity'])}")
            if item.get("unit_price") is not None:
                details.append(f"unit price {_fmt(item['unit_price'])}")
            if item.get("amount") is not None:
                details.append(f"amount {_fmt(item['amount'])}")

            description = item.get("description") or "(no description)"
            rows.append(
                f"{description}" + (f" ({', '.join(details)})" if details else "")
            )

        parts.append("Line items: " + "; ".join(rows) + ".")
    else:
        parts.append("Line items: none identified.")

    parts += [
        field("Subtotal", invoice.get("subtotal"), "not printed"),
        field("Tax", invoice.get("tax"), "not printed"),
    ]

    if invoice.get("tax_rate") is not None:
        parts.append(f"Tax rate: {_fmt(invoice['tax_rate'])}%.")

    parts.append(field("Total", invoice.get("total"), "not printed"))

    if invoice.get("status"):
        parts.append(f"Validation status: {invoice['status'].replace('_', ' ')}.")

    if filename:
        parts.append(f"Source file: {filename}.")

    return " ".join(parts)


def split_page_text(
    text: str,
    max_chars: int = MAX_CHARS,
    overlap_chars: int = OVERLAP_CHARS,
) -> list[str]:
    lines = [line.rstrip() for line in (text or "").splitlines() if line.strip()]

    pieces_of_lines = []

    for line in lines:
        while len(line) > max_chars:
            pieces_of_lines.append(line[:max_chars])
            line = line[max_chars - overlap_chars:]
        pieces_of_lines.append(line)

    chunks: list[str] = []
    current: list[str] = []
    size = 0

    for line in pieces_of_lines:
        added = len(line) + (1 if current else 0)

        if current and size + added > max_chars:
            chunks.append("\n".join(current))

            carried, carried_size = [], 0
            for previous in reversed(current):
                if carried_size + len(previous) + 1 > overlap_chars:
                    break
                carried.insert(0, previous)
                carried_size += len(previous) + 1

            current, size = carried, sum(len(x) + 1 for x in carried) - (1 if carried else 0)

        size += len(line) + (1 if current else 0)
        current.append(line)

    if current:
        chunks.append("\n".join(current))

    return chunks


def build_chunks(
    invoice: dict | None,
    line_items: list[dict],
    pages: list[dict],
    filename: str | None = None,
) -> list[dict]:
    chunks: list[dict] = []

    if invoice is not None:
        chunks.append({
            "chunk_type": "invoice_summary",
            "page_number": invoice.get("page_start"),
            "content": build_invoice_summary(invoice, line_items, filename),
        })

    for page in sorted(pages, key=lambda p: p.get("page_number") or 0):
        for piece in split_page_text(page.get("text") or ""):
            chunks.append({
                "chunk_type": "page_text",
                "page_number": page.get("page_number"),
                "content": piece,
            })

    for index, chunk in enumerate(chunks):
        chunk["chunk_index"] = index

    return chunks
