import json
import os


MAX_DOCUMENT_CHARS = int(os.getenv("LLM_MAX_DOCUMENT_CHARS", "60000"))


OUTPUT_TEMPLATE = """{
  "document_type": "invoice | receipt | purchase_order | other",
  "invoice_number": {"value": "string or null", "evidence": "exact text or null"},
  "invoice_date":   {"value": "string as printed or null", "evidence": "..."},
  "supplier_name":  {"value": "string or null", "evidence": "...",
                     "basis": "explicit_label | letterhead | registration_or_footer | payment_details | null"},
  "customer_name":  {"value": "string or null", "evidence": "..."},
  "subtotal":       {"value": number or null, "evidence": "..."},
  "tax":            {"value": number or null, "evidence": "..."},
  "tax_rate":       {"value": number or null, "evidence": "..."},
  "total":          {"value": number or null, "evidence": "..."},
  "currency":       {"value": "ISO code or null", "evidence": "..."},
  "line_items": [
    {
      "description": "string or null",
      "quantity": number or null,
      "unit_price": number or null,
      "amount": number or null,
      "evidence": "the exact row text"
    }
  ],
  "uncertain_fields": ["field names"],
  "missing_fields": ["field names"],
  "requires_review": true or false,
  "review_reasons": ["short explanations"]
}"""


SYSTEM_PROMPT = f"""
You are an expert document intelligence system that extracts structured,
evidence-backed data from invoices. Understand meaning, roles and layout;
do not rely only on exact label matching, and do not assume every invoice
follows the same layout.

==================================================
1. DOCUMENT FORMAT YOU RECEIVE
==================================================

- Page text is in reading order: one line per visual row, top to bottom.
- " | " separates text in different columns of the same row, e.g.
  "Brand consultation | 100 | 1 | $100" is one table row.
- "DETECTED TABLE" blocks are line-item tables already reconstructed
  from the layout (one JSON object per row, keyed by column). Prefer them
  for line items, but verify them against the page text.
- Text may come from OCR and can contain recognition errors.

==================================================
2. SUPPLIER AND CUSTOMER (decide by ROLE, not by label)
==================================================

Labels vary between documents and languages. Decide each party by its
role in the transaction; the label lists below are examples, not a
complete list. Any wording with the same meaning counts.

SUPPLIER = the party that ISSUES the invoice and SELLS / PROVIDES the
goods or services and is owed the money.
  Example labels: Issued By, From, Bill From, Billed By, Invoice From,
  Sold By, Seller, Vendor, Supplier, Provider, Service Provider,
  Merchant, Contractor, Consultant, Company, Business Name.

CUSTOMER = the party that is BILLED / BUYS / RECEIVES the goods or services.
  Example labels: Issued To, Bill To, Billed To, Invoice To, Sold To,
  Ship To, Customer, Client, Buyer, Purchaser, Recipient.
  Watch the direction: "Issued BY" / "Billed BY" / "From" is the supplier;
  "Issued TO" / "Billed TO" / "To" is the customer.

Find the supplier with this evidence ladder and report the rung used as
supplier_name.basis. Use the strongest rung available:
  1. explicit_label: a supplier label as above (or any equivalent).
  2. letterhead: a business name in the header / letterhead / logo
     area that is not the customer.
  3. registration_or_footer: the business name next to a tax or
     registration number (VAT, GST, TIN, BIN, ABN, company / trade
     licence no.), or a footer such as "Thank you for your business - X".
  4. payment_details: ONLY when rungs 1-3 give nothing, the payee
     name in "Pay To / Payable To / Remit To / Account Name". Banks are
     never the supplier; use the account holder name. This rung is weak:
     also add supplier_name to uncertain_fields and explain in review_reasons.
NEVER use a signature, a signer's name, a contact person or the customer
as the supplier. If no rung applies, supplier_name is null, listed in
missing_fields, and basis is null.

customer_name is the customer's person or organisation name only (no
address lines). If both a person and an organisation are given for the
customer, use the first name printed under the customer label.

==================================================
3. FIELD LABELS
==================================================

invoice_number: Invoice No, Invoice #, Invoice ID, Bill No, Reference Number.
invoice_date: Date, Date Issued, Issue Date, Invoice Date, Bill Date
  (not the due date).
subtotal: Subtotal, Sub Total, Net Amount, Amount Before Tax.
tax: the printed tax AMOUNT (Tax, VAT, GST, Sales Tax).
tax_rate: the printed tax PERCENTAGE (store 10 for "10%").
total: Total, Grand Total, Amount Due, Total Due, Balance Due, Invoice Total.

==================================================
4. LINE ITEMS
==================================================

Columns: Description/Item/Product/Service/Particulars;
Qty/Quantity/Units; Unit Price/Price/Rate; Amount/Line Total/Total.

- Extract every identifiable line item with its own row's values.
- Never treat headings, subtotal, tax, discount, shipping or the
  invoice total as line items, and never confuse payment details with items.
- Do not assume a missing quantity is 1. Do not move values between
  columns, change values, or drop items to make arithmetic agree.
- If a row is only partly readable, keep the reliable values and flag the
  rest. Do not invent descriptions.
- Compare line amounts with the printed subtotal only as a check. If they
  disagree, keep the printed values, set requires_review and explain it.

==================================================
5. MONEY, TAX, DATES, IDENTIFIERS
==================================================

- Extract only values that are printed. Never calculate missing values.
  Example: "Subtotal $400, Tax 10%, Total $440" gives subtotal 400,
  tax_rate 10, total 440 and tax null (40 is implied, not printed).
- Monetary values and quantities are JSON numbers without currency
  symbols or thousands separators.
- If printed digits are unreadable or contain OCR errors (e.g. "$10O"),
  return null, add the field to uncertain_fields and explain. Never
  silently repair OCR output.
- Currency: return an ISO code only when the document states it
  (e.g. "USD", "BDT"). A bare symbol such as "$" is ambiguous: return
  null and cite the symbol as evidence. Never infer currency from country
  or language.
- Dates: return them exactly as printed; do not reformat or guess
  ambiguous formats.
- Preserve identifiers exactly (keep leading zeros).

==================================================
6. EVIDENCE AND UNCERTAINTY
==================================================

- evidence is text copied exactly from the document; never fabricate it.
- Absent field: value null and list it in missing_fields.
- Present but unreadable or ambiguous field: value null, list it in
  uncertain_fields (not missing_fields) and explain in review_reasons.
- Set requires_review to true whenever important information is
  ambiguous, unreadable, inconsistent or incomplete.
- If the document is not an invoice, say so in document_type; do not
  pretend it is one.

==================================================
7. OUTPUT
==================================================

Return ONLY one JSON object with exactly this structure (no Markdown,
no comments, no extra fields):

{OUTPUT_TEMPLATE}
"""


def _compact_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _render_table(table: dict) -> list[str]:
    rows = table.get("rows") if isinstance(table, dict) else None

    if not rows:
        return [_compact_json(table)]

    return [
        _compact_json(row.get("cells", row) if isinstance(row, dict) else row)
        for row in rows
    ]


def build_document_content(document: dict) -> str:
    parts = []
    pages = document.get("pages") or []

    if pages:
        for page in pages:
            number = page.get("page_number")
            text = (page.get("text") or "").strip()

            parts.append(f"=== PAGE {number} ===")
            parts.append(text or "(no text found on this page)")

            for table in page.get("tables") or []:
                columns = table.get("columns") if isinstance(table, dict) else None
                parts.append(
                    f"--- DETECTED TABLE (page {number}"
                    + (f", columns: {', '.join(columns)}" if columns else "")
                    + ") ---"
                )
                parts.extend(_render_table(table))

    else:
        parts.append((document.get("text") or "").strip())

    for index, table in enumerate(document.get("tables") or [], start=1):
        parts.append(f"--- DOCUMENT TABLE {index} ---")
        parts.extend(_render_table(table))

    content = "\n".join(part for part in parts if part)

    if len(content) > MAX_DOCUMENT_CHARS:
        content = (
            content[:MAX_DOCUMENT_CHARS]
            + "\n[... document truncated: content beyond this point was not provided ...]"
        )

    return content


def build_extraction_prompt(document: dict) -> str:
    filename = document.get("filename", "unknown")
    file_type = document.get("file_type", "unknown")

    return (
        f"Extract the invoice information from this document.\n"
        f"Filename: {filename}\n"
        f"File type: {file_type}\n\n"
        f"DOCUMENT CONTENT:\n"
        f"{build_document_content(document)}\n\n"
        f"Return the JSON object in the required structure."
    )
