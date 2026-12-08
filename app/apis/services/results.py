from __future__ import annotations

from decimal import Decimal


DOCUMENT_COLUMNS = [
    "id", "filename", "file_type", "file_size_bytes", "file_hash", "page_count",
    "status", "duplicate_of_document_id", "error_message", "created_at", "updated_at",
]

INVOICE_COLUMNS = [
    "id", "document_id", "invoice_number", "invoice_date", "invoice_date_parsed",
    "supplier_name", "supplier_basis", "customer_name", "subtotal", "tax", "tax_rate",
    "total", "currency", "field_details", "uncertain_fields", "missing_fields",
    "status", "requires_review", "review_reasons", "reviewed_at", "reviewed_by",
    "duplicate_of_invoice_id", "extraction_model", "indexed_at", "created_at",
    "updated_at",
]

LINE_ITEM_COLUMNS = [
    "id", "line_no", "description", "quantity", "unit_price", "amount",
    "evidence", "uncertain_fields",
]

INVOICE_FIELDS = [
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "tax_rate", "total", "currency",
]

STATUS_LABELS = {"passed": "PASSED", "needs_review": "NEEDS REVIEW", "failed": "FAILED"}


def _number(value):
    if value is None:
        return None
    if isinstance(value, Decimal):
        value = value.normalize()
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def get_document(conn, document_id) -> dict | None:
    row = conn.execute(
        f"select {', '.join(DOCUMENT_COLUMNS)} from documents where id = %s",
        (document_id,),
    ).fetchone()
    return dict(zip(DOCUMENT_COLUMNS, row)) if row else None


def get_storage_path(conn, document_id) -> str | None:
    row = conn.execute(
        "select storage_path from documents where id = %s", (document_id,)
    ).fetchone()
    return row[0] if row else None


def list_documents(conn, status=None, file_type=None, filename=None,
                   limit: int = 50, offset: int = 0) -> dict:
    where = """
        (%(status)s::text is null or d.status = %(status)s)
        and (%(file_type)s::text is null or d.file_type = lower(%(file_type)s))
        and (%(filename)s::text is null or d.filename ilike '%%' || %(filename)s || '%%')
    """
    params = {"status": status, "file_type": file_type, "filename": filename,
              "limit": limit, "offset": offset}

    total = conn.execute(f"select count(*) from documents d where {where}", params).fetchone()[0]

    rows = conn.execute(
        f"""
        select {', '.join('d.' + column for column in DOCUMENT_COLUMNS)},
               i.id, i.invoice_number, i.supplier_name, i.total, i.currency, i.status
        from documents d
        left join lateral (
            select id, invoice_number, supplier_name, total, currency, status
            from invoices where document_id = d.id order by invoice_index limit 1
        ) i on true
        where {where}
        order by d.created_at desc
        limit %(limit)s offset %(offset)s
        """,
        params,
    ).fetchall()

    items = []
    for row in rows:
        document = dict(zip(DOCUMENT_COLUMNS, row[:len(DOCUMENT_COLUMNS)]))
        invoice_id, number, supplier, total_value, currency, status = row[len(DOCUMENT_COLUMNS):]
        document["invoice"] = None if invoice_id is None else {
            "invoice_id": invoice_id,
            "invoice_number": number,
            "supplier_name": supplier,
            "total": _number(total_value),
            "currency": currency,
            "validation_status": STATUS_LABELS.get(status, status),
        }
        items.append(document)

    return {"total": total, "limit": limit, "offset": offset, "items": items}


def get_pages(conn, document_id) -> list[dict]:
    return [
        {"page_number": row[0], "source": row[1], "ocr_engine": row[2],
         "mean_confidence": _number(row[3]), "text": row[4]}
        for row in conn.execute(
            "select page_number, source, ocr_engine, mean_confidence, text "
            "from document_pages where document_id = %s order by page_number",
            (document_id,),
        ).fetchall()
    ]


def get_events(conn, document_id, limit: int = 100) -> list[dict]:
    return [
        {"stage": row[0], "status": row[1], "duration_ms": row[2], "details": row[3],
         "job_id": row[4], "at": row[5]}
        for row in conn.execute(
            "select stage, status, duration_ms, details, job_id, created_at "
            "from processing_events where document_id = %s "
            "order by created_at, id limit %s",
            (document_id, limit),
        ).fetchall()
    ]


def get_invoice_row(conn, invoice_id=None, document_id=None, for_update=False) -> dict | None:
    if invoice_id is not None:
        where, value = "id = %s", invoice_id
    else:
        where, value = "document_id = %s order by invoice_index limit 1", document_id

    row = conn.execute(
        f"select {', '.join(INVOICE_COLUMNS)} from invoices where {where}"
        + (" for update" if for_update else ""),
        (value,),
    ).fetchone()
    return dict(zip(INVOICE_COLUMNS, row)) if row else None


def get_line_items(conn, invoice_id) -> list[dict]:
    return [
        dict(zip(LINE_ITEM_COLUMNS, row))
        for row in conn.execute(
            f"select {', '.join(LINE_ITEM_COLUMNS)} from line_items "
            "where invoice_id = %s order by line_no",
            (invoice_id,),
        ).fetchall()
    ]


def get_issues(conn, invoice_id) -> list[dict]:
    return [
        {"code": row[0], "field": row[1], "severity": row[2], "message": row[3]}
        for row in conn.execute(
            "select code, field, severity, message from validation_issues "
            "where invoice_id = %s order by severity, id",
            (invoice_id,),
        ).fetchall()
    ]


def count_corrections(conn, invoice_id) -> int:
    return conn.execute(
        "select count(*) from corrections where invoice_id = %s", (invoice_id,)
    ).fetchone()[0]


def get_corrections(conn, invoice_id) -> list[dict]:
    return [
        {"id": row[0], "field": row[1], "line_item_id": row[2], "old_value": row[3],
         "new_value": row[4], "corrected_by": row[5], "reason": row[6], "at": row[7]}
        for row in conn.execute(
            "select id, field, line_item_id, old_value, new_value, corrected_by, "
            "reason, created_at from corrections where invoice_id = %s "
            "order by created_at, id",
            (invoice_id,),
        ).fetchall()
    ]


def invoice_result(conn, invoice: dict) -> dict:
    details = invoice.get("field_details") or {}
    fields = {}

    for name in INVOICE_FIELDS:
        entry = dict(details.get(name) or {})
        value = invoice[name]
        entry["value"] = _number(value) if isinstance(value, Decimal) else value

        if not entry.get("status"):
            entry["status"] = "missing" if value is None else "found"

        fields[name] = entry

    line_items = [
        {
            "line_item_id": item["id"],
            "no": item["line_no"],
            "description": item["description"],
            "quantity": _number(item["quantity"]),
            "unit_price": _number(item["unit_price"]),
            "amount": _number(item["amount"]),
            **({"uncertain": item["uncertain_fields"]} if item["uncertain_fields"] else {}),
            **({"evidence": item["evidence"]} if item["evidence"] else {}),
        }
        for item in get_line_items(conn, invoice["id"])
    ]

    amounts = [item["amount"] for item in line_items if item["amount"] is not None]
    issues = get_issues(conn, invoice["id"])
    errors = [issue for issue in issues if issue["severity"] == "error"]
    warnings = [issue for issue in issues if issue["severity"] == "warning"]
    status = STATUS_LABELS.get(invoice["status"], invoice["status"])

    return {
        "invoice_id": invoice["id"],
        "document_id": invoice["document_id"],
        "status": status,
        "invoice": fields,
        "line_items": line_items,
        "line_items_summary": {
            "count": len(line_items),
            "sum_of_amounts": _number(sum(Decimal(str(a)) for a in amounts)) if amounts else None,
        },
        "validation": {
            "result": status,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        },
        "review": {
            "requires_review": invoice["requires_review"],
            "reasons": invoice["review_reasons"] or [],
            "reviewed_at": invoice["reviewed_at"],
            "reviewed_by": invoice["reviewed_by"],
        },
        "duplicate_of_invoice_id": invoice["duplicate_of_invoice_id"],
        "corrections": count_corrections(conn, invoice["id"]),
        "extraction_model": invoice["extraction_model"],
        "indexed_at": invoice["indexed_at"],
        "updated_at": invoice["updated_at"],
    }


def list_invoices(conn, filters: dict, limit: int = 50, offset: int = 0) -> dict:
    clauses, params = [], []
    simple = {
        "status": "i.status = %s",
        "requires_review": "i.requires_review = %s",
        "invoice_number": "i.invoice_number = %s",
        "date_from": "i.invoice_date_parsed >= %s",
        "date_to": "i.invoice_date_parsed <= %s",
        "min_total": "i.total >= %s",
        "max_total": "i.total <= %s",
    }

    for key, clause in simple.items():
        if filters.get(key) is not None:
            clauses.append(clause)
            params.append(filters[key])

    for key, column in (("supplier", "i.supplier_name"), ("customer", "i.customer_name")):
        if filters.get(key):
            clauses.append(f"{column} ilike %s")
            params.append(f"%{filters[key]}%")

    where = " and ".join(clauses) or "true"

    total = conn.execute(f"select count(*) from invoices i where {where}", params).fetchone()[0]

    rows = conn.execute(
        f"""
        select i.id, i.document_id, d.filename, i.invoice_number, i.invoice_date,
               i.supplier_name, i.customer_name, i.subtotal, i.tax, i.total,
               i.currency, i.status, i.requires_review, i.created_at
        from invoices i join documents d on d.id = i.document_id
        where {where}
        order by i.created_at desc
        limit %s offset %s
        """,
        [*params, limit, offset],
    ).fetchall()

    keys = ["invoice_id", "document_id", "filename", "invoice_number", "invoice_date",
            "supplier_name", "customer_name", "subtotal", "tax", "total", "currency",
            "status", "requires_review", "created_at"]

    items = []
    for row in rows:
        item = dict(zip(keys, row))
        for money in ("subtotal", "tax", "total"):
            item[money] = _number(item[money])
        item["status"] = STATUS_LABELS.get(item["status"], item["status"])
        items.append(item)

    return {"total": total, "limit": limit, "offset": offset, "items": items}
