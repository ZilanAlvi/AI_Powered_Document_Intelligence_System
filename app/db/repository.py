from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from statistics import mean
from typing import Any
from uuid import UUID

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb


load_dotenv()

logger = logging.getLogger(__name__)

STATUS_TO_DB = {
    "PASSED": "passed",
    "NEEDS REVIEW": "needs_review",
    "FAILED": "failed",
}

SPREADSHEET_TYPES = {"csv", "xlsx", "xls"}


def database_configured() -> bool:
    return bool(os.getenv("DATABASE_URL"))


def connect() -> psycopg.Connection:
    url = os.getenv("DATABASE_URL")

    if not url:
        raise RuntimeError("DATABASE_URL is not configured.")

    options = {} if "sslmode=" in url else {"sslmode": "prefer"}
    return psycopg.connect(url, connect_timeout=15, **options)


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()

    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def parse_unambiguous_date(text: str | None) -> date | None:
    if not text:
        return None

    value = text.strip()

    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y",
                "%B %d, %Y", "%d-%b-%Y", "%d %b, %Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass

    match = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", value)

    if not match:
        return None

    first, second, year = (int(part) for part in match.groups())
    candidates = set()

    for day, month in ((first, second), (second, first)):
        try:
            candidates.add(date(year, month, day))
        except ValueError:
            pass

    return candidates.pop() if len(candidates) == 1 else None


def _page_source(page: dict, file_type: str) -> str:
    if (page.get("metadata") or {}).get("ocr_engine"):
        return "ocr"
    if file_type == "pdf":
        return "pdf_text"
    if file_type in SPREADSHEET_TYPES:
        return "spreadsheet"
    return "text"


def find_document_by_hash(conn, file_hash: str, include_pending: bool = False) -> dict | None:
    statuses = ("completed", "queued", "processing") if include_pending else ("completed",)

    row = conn.execute(
        """
        select id, filename, created_at, status
        from documents
        where file_hash = %s and status = any(%s)
          and duplicate_of_document_id is null
        order by created_at
        limit 1
        """,
        (file_hash, list(statuses)),
    ).fetchone()

    if row is None:
        return None

    return {"id": row[0], "filename": row[1], "created_at": row[2], "status": row[3]}


def create_document(conn, path: Path, file_hash: str, duplicate_of=None,
                    filename: str | None = None, status: str = "processing") -> Any:
    return conn.execute(
        """
        insert into documents
            (filename, file_type, file_size_bytes, file_hash, storage_path,
             status, duplicate_of_document_id)
        values (%s, %s, %s, %s, %s, %s, %s)
        returning id
        """,
        (
            filename or path.name,
            path.suffix.lstrip(".").lower(),
            path.stat().st_size,
            file_hash,
            str(path.resolve()),
            status,
            duplicate_of,
        ),
    ).fetchone()[0]


def clear_document_results(conn, document_id):
    conn.execute("delete from document_chunks where document_id = %s", (document_id,))
    conn.execute("delete from invoices where document_id = %s", (document_id,))
    conn.execute("delete from document_pages where document_id = %s", (document_id,))
    conn.execute(
        """
        update documents
        set status = 'processing', error_message = null,
            duplicate_of_document_id = null
        where id = %s
        """,
        (document_id,),
    )


def finish_document(conn, document_id, status: str, page_count=None, error=None):
    conn.execute(
        """
        update documents
        set status = %s,
            page_count = coalesce(%s, page_count),
            error_message = %s
        where id = %s
        """,
        (status, page_count, error, document_id),
    )


def save_pages(conn, document_id, document: dict):
    file_type = document.get("file_type", "")
    pages = document.get("pages") or []

    rows = []

    if pages:
        for page in pages:
            confidences = [
                element["confidence"]
                for element in page.get("elements") or []
                if isinstance(element.get("confidence"), (int, float))
            ]
            meta = page.get("metadata") or {}
            rows.append((
                document_id,
                page.get("page_number"),
                _page_source(page, file_type),
                page.get("text") or "",
                meta.get("ocr_engine"),
                round(mean(confidences), 4) if confidences and meta.get("ocr_engine") else None,
            ))
    else:
        rows.append((
            document_id, 1,
            "spreadsheet" if file_type in SPREADSHEET_TYPES else "text",
            document.get("text") or "", None, None,
        ))

    with conn.cursor() as cur:
        cur.executemany(
            """
            insert into document_pages
                (document_id, page_number, source, text, ocr_engine, mean_confidence)
            values (%s, %s, %s, %s, %s, %s)
            on conflict (document_id, page_number) do update
                set source = excluded.source, text = excluded.text,
                    ocr_engine = excluded.ocr_engine,
                    mean_confidence = excluded.mean_confidence
            """,
            rows,
        )

    return len(rows)


def find_duplicate_invoice(conn, supplier_name, invoice_number, exclude_document_id=None):
    if not invoice_number:
        return None

    row = conn.execute(
        """
        select i.id, i.invoice_number, i.supplier_name, d.filename, i.created_at
        from invoices i
        join documents d on d.id = i.document_id
        where i.duplicate_key =
              lower(regexp_replace(coalesce(%s::text, ''), '[^a-zA-Z0-9]', '', 'g'))
              || '|' ||
              lower(regexp_replace(%s::text, '[^a-zA-Z0-9]', '', 'g'))
          and (%s::uuid is null or i.document_id <> %s::uuid)
          and i.duplicate_of_invoice_id is null
        order by i.created_at
        limit 1
        """,
        (supplier_name, invoice_number, exclude_document_id, exclude_document_id),
    ).fetchone()

    if row is None:
        return None

    return {
        "id": row[0],
        "invoice_number": row[1],
        "supplier_name": row[2],
        "filename": row[3],
        "created_at": row[4],
    }


def save_invoice(
    conn,
    document_id,
    invoice,
    report: dict,
    duplicate_of=None,
    extraction_model: str | None = None,
):
    data = invoice.model_dump(mode="python")
    pages = report.get("document", {}).get("pages")

    invoice_id = conn.execute(
        """
        insert into invoices (
            document_id, invoice_index, page_start, page_end,
            invoice_number, invoice_date, invoice_date_parsed,
            supplier_name, supplier_basis, customer_name,
            subtotal, tax, tax_rate, total, currency,
            field_details, uncertain_fields, missing_fields,
            status, requires_review, review_reasons,
            duplicate_of_invoice_id, extraction_model
        ) values (
            %s, 1, %s, %s,
            %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s,
            %s, %s
        )
        returning id
        """,
        (
            document_id, 1 if pages else None, pages,
            data["invoice_number"], data["invoice_date"],
            parse_unambiguous_date(data["invoice_date"]),
            data["supplier_name"], data["supplier_basis"], data["customer_name"],
            data["subtotal"], data["tax"], data["tax_rate"], data["total"], data["currency"],
            Jsonb(report.get("invoice", {})),
            data["uncertain_fields"], data["missing_fields"],
            STATUS_TO_DB.get(report["status"], "needs_review"),
            report.get("review", {}).get("requires_review", True),
            Jsonb(report.get("review", {}).get("reasons", [])),
            duplicate_of, extraction_model,
        ),
    ).fetchone()[0]

    line_rows = []

    for number, item in enumerate(data["line_items"], start=1):
        uncertain = [
            name.split(".", 1)[1]
            for name in data["uncertain_fields"]
            if name.startswith(f"line_items[{number - 1}].")
        ]
        evidence = "; ".join(
            entry.get("quote", "") for entry in item.get("evidence") or []
        ) or None

        line_rows.append((
            invoice_id, number, item.get("description"),
            item.get("quantity"), item.get("unit_price"), item.get("amount"),
            evidence, uncertain,
        ))

    issue_rows = [
        (invoice_id, issue["code"], issue.get("field"), severity, issue["message"])
        for severity, key in (("error", "errors"), ("warning", "warnings"))
        for issue in report.get("validation", {}).get(key, [])
    ]

    with conn.cursor() as cur:
        if line_rows:
            cur.executemany(
                """
                insert into line_items
                    (invoice_id, line_no, description, quantity, unit_price,
                     amount, evidence, uncertain_fields)
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                line_rows,
            )

        if issue_rows:
            cur.executemany(
                """
                insert into validation_issues (invoice_id, code, field, severity, message)
                values (%s, %s, %s, %s, %s)
                """,
                issue_rows,
            )

    return invoice_id


def load_document_for_indexing(conn, document_id) -> dict | None:
    document = conn.execute(
        "select id, filename from documents where id = %s", (document_id,)
    ).fetchone()

    if document is None:
        return None

    invoice_columns = [
        "id", "invoice_number", "invoice_date", "supplier_name", "customer_name",
        "subtotal", "tax", "tax_rate", "total", "currency", "status", "page_start",
    ]

    invoice_row = conn.execute(
        f"select {', '.join(invoice_columns)} from invoices "
        "where document_id = %s order by invoice_index limit 1",
        (document_id,),
    ).fetchone()

    invoice = dict(zip(invoice_columns, invoice_row)) if invoice_row else None

    line_items = []

    if invoice:
        line_items = [
            dict(zip(("description", "quantity", "unit_price", "amount"), row))
            for row in conn.execute(
                "select description, quantity, unit_price, amount from line_items "
                "where invoice_id = %s order by line_no",
                (invoice["id"],),
            ).fetchall()
        ]

    pages = [
        {"page_number": row[0], "text": row[1]}
        for row in conn.execute(
            "select page_number, text from document_pages "
            "where document_id = %s order by page_number",
            (document_id,),
        ).fetchall()
    ]

    return {
        "document_id": document[0],
        "filename": document[1],
        "invoice": invoice,
        "line_items": line_items,
        "pages": pages,
    }


def save_chunks(conn, document_id, invoice_id, chunks: list[dict],
                vectors: list[str], embedding_model: str) -> int:
    if len(chunks) != len(vectors):
        raise ValueError(
            f"{len(chunks)} chunks but {len(vectors)} vectors; refusing to save."
        )

    conn.execute("delete from document_chunks where document_id = %s", (document_id,))

    rows = [
        (
            document_id, invoice_id, chunk.get("page_number"), chunk["chunk_index"],
            chunk["chunk_type"], chunk["content"], vector, embedding_model,
        )
        for chunk, vector in zip(chunks, vectors)
    ]

    with conn.cursor() as cur:
        cur.executemany(
            """
            insert into document_chunks
                (document_id, invoice_id, page_number, chunk_index,
                 chunk_type, content, embedding, embedding_model)
            values (%s, %s, %s, %s, %s, %s, %s::vector, %s)
            """,
            rows,
        )

    if invoice_id is not None:
        conn.execute("update invoices set indexed_at = now() where id = %s", (invoice_id,))

    return len(rows)


def documents_missing_chunks(conn) -> list:
    return [
        row[0]
        for row in conn.execute(
            """
            select d.id from documents d
            where d.status = 'completed'
              and d.duplicate_of_document_id is null
              and not exists (select 1 from document_chunks c where c.document_id = d.id)
            order by d.created_at
            """
        ).fetchall()
    ]


def add_event(conn, document_id, stage: str, status: str,
              duration_seconds: float | None = None, details: dict | None = None,
              job_id=None):
    conn.execute(
        """
        insert into processing_events
            (document_id, job_id, stage, status, duration_ms, details)
        values (%s, %s, %s, %s, %s, %s)
        """,
        (
            document_id, job_id, stage, status,
            int(duration_seconds * 1000) if duration_seconds is not None else None,
            Jsonb(_json_safe(details or {})),
        ),
    )


def _json_safe(value):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value
