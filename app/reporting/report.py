import argparse
import html
import json
import logging
import os
import sys
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.db import repository
from app.ingestion.processor import LOADERS, process_file
from app.extraction.extractor import extract_invoice, mentions_field
from app.extraction.schemas import InvoiceExtraction
from app.services.retrieval.indexing import index_document
from app.validation.validator import validate_invoice
from app.security import public_error
from app.services import llm


logger = logging.getLogger(__name__)

DEFAULT_OUTPUT_DIR = Path("processed_data/reports")

INVOICE_FIELDS = [
    ("invoice_number", "text"),
    ("invoice_date", "text"),
    ("supplier_name", "text"),
    ("customer_name", "text"),
    ("subtotal", "money"),
    ("tax", "money"),
    ("tax_rate", "percent"),
    ("total", "money"),
    ("currency", "text"),
]

SUPPLIER_BASIS_LABELS = {
    "explicit_label": "explicit supplier label",
    "letterhead": "letterhead / header",
    "registration_or_footer": "registration number / footer",
    "payment_details": "payment details",
}


def _number(value: Any, kind: str) -> Any:
    if value is None:
        return None

    number = Decimal(str(value))

    if kind == "money":
        return float(number.quantize(Decimal("0.01")))

    if number == number.to_integral_value():
        return int(number)

    return float(number)


def _evidence(items: list) -> str | None:
    quotes = []

    for item in items or []:
        quote = item.get("quote") if isinstance(item, dict) else None
        if quote and quote not in quotes:
            quotes.append(quote)

    return " / ".join(quotes) if quotes else None


def _notes_for(field: str, reasons: list[str]) -> list[str]:
    return [reason for reason in reasons if mentions_field(reason, field)]


def build_report(
    document: dict,
    invoice: InvoiceExtraction,
    validation: dict,
    timing: dict | None = None,
) -> dict:
    data = invoice.model_dump(mode="python")
    uncertain = set(data.get("uncertain_fields") or [])
    reasons = list(dict.fromkeys(data.get("review_reasons") or []))
    evidence = data.get("evidence") or {}

    fields = {}
    used_reasons = set()

    for field, kind in INVOICE_FIELDS:
        value = data.get(field)

        if field in uncertain:
            status = "uncertain"
        elif value is None:
            status = "missing"
        else:
            status = "found"

        entry = {
            "value": value if kind == "text" else _number(value, kind),
            "status": status,
        }

        if field == "supplier_name" and data.get("supplier_basis"):
            entry["identified_from"] = SUPPLIER_BASIS_LABELS.get(
                data["supplier_basis"], data["supplier_basis"]
            )

        quote = _evidence(evidence.get(field))
        if quote:
            entry["evidence"] = quote

        notes = _notes_for(field, reasons) if status != "found" else []

        if status == "missing" and not notes:
            notes = [f"'{field}' was not found in the document."]

        if notes:
            entry["note"] = " ".join(notes)
            used_reasons.update(notes)

        fields[field] = entry

    line_items = []
    amounts = []

    for number, item in enumerate(data.get("line_items") or [], start=1):
        amount = item.get("amount")

        if amount is not None:
            amounts.append(Decimal(str(amount)))

        row = {
            "no": number,
            "description": item.get("description"),
            "quantity": _number(item.get("quantity"), "quantity"),
            "unit_price": _number(item.get("unit_price"), "money"),
            "amount": _number(amount, "money"),
        }

        row_uncertain = sorted(
            name.split(".", 1)[1]
            for name in uncertain
            if name.startswith(f"line_items[{number - 1}].")
        )
        if row_uncertain:
            row["uncertain"] = row_uncertain

        quote = _evidence(item.get("evidence"))
        if quote:
            row["evidence"] = quote

        line_items.append(row)

    issues = validation.get("issues") or []

    errors = [
        {"code": i["code"], "field": i.get("field"), "message": i["message"]}
        for i in issues if i.get("severity") == "error"
    ]
    warnings = [
        {"code": i["code"], "field": i.get("field"), "message": i["message"]}
        for i in issues if i.get("severity") == "warning"
    ] + [
        {"code": "CHECK_NOT_RUN", "field": None, "message": note}
        for note in validation.get("notes") or []
    ]

    if errors:
        status = "FAILED"
    elif warnings or data.get("requires_review"):
        status = "NEEDS REVIEW"
    else:
        status = "PASSED"

    pages = document.get("pages") or []
    first_page_meta = (pages[0].get("metadata") or {}) if pages else {}
    timing = timing or {}

    other_reasons = [reason for reason in reasons if reason not in used_reasons]

    review_reasons = [error["message"] for error in errors] + reasons

    for warning in warnings:
        if warning["code"] == "UNCERTAIN_EXTRACTION":
            continue

        already_explained = warning["field"] and any(
            mentions_field(reason, warning["field"]) for reason in reasons
        )

        if not already_explained and warning["message"] not in review_reasons:
            review_reasons.append(warning["message"])

    report = {
        "document": {
            "filename": document.get("filename"),
            "file_type": document.get("file_type"),
            "pages": len(pages) or None,
            "ocr_engine": first_page_meta.get("ocr_engine"),
            "processed_at": datetime.now().isoformat(timespec="seconds"),
            "timing_seconds": timing,
        },
        "status": status,
        "invoice": fields,
        "line_items": line_items,
        "line_items_summary": {
            "count": len(line_items),
            "sum_of_amounts": (
                _number(sum(amounts, Decimal("0")), "money") if amounts else None
            ),
        },
        "validation": {
            "result": status,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        },
        "review": {
            "requires_review": status != "PASSED",
            "reasons": review_reasons,
        },
    }

    if other_reasons:
        report["review"]["other_notes"] = other_reasons

    return report


def build_error_report(path: Path, error: Exception, timing: dict) -> dict:
    return {
        "document": {
            "filename": path.name,
            "file_type": path.suffix.lstrip(".").lower(),
            "processed_at": datetime.now().isoformat(timespec="seconds"),
            "timing_seconds": timing,
        },
        "status": "ERROR",
        "error": public_error(f"{type(error).__name__}: {error}"),
    }


def build_duplicate_file_report(path: Path, original: dict, document_id) -> dict:
    processed = original["created_at"].isoformat(timespec="seconds")
    reason = (
        f"This exact file was already processed as '{original['filename']}' "
        f"on {processed}; it was not processed again."
    )

    return {
        "document": {
            "filename": path.name,
            "file_type": path.suffix.lstrip(".").lower(),
            "document_id": str(document_id),
            "processed_at": datetime.now().isoformat(timespec="seconds"),
            "timing_seconds": {"total": 0.0},
        },
        "status": "DUPLICATE",
        "duplicate_of": {
            "document_id": str(original["id"]),
            "filename": original["filename"],
            "processed_at": processed,
        },
        "review": {"requires_review": True, "reasons": [reason]},
    }


def _add_duplicate_issue(validation: dict, duplicate: dict):
    issue = {
        "code": "DUPLICATE_INVOICE",
        "field": "invoice_number",
        "severity": "error",
        "message": (
            f"Possible duplicate: invoice '{duplicate['invoice_number']}' from "
            f"'{duplicate['supplier_name'] or 'unknown supplier'}' was already "
            f"processed in '{duplicate['filename']}' on "
            f"{duplicate['created_at'].isoformat(timespec='seconds')}."
        ),
    }

    validation.setdefault("issues", []).append(issue)
    validation.setdefault("errors", []).append(issue)
    validation["is_valid"] = False
    validation["requires_review"] = True


def report_file(path: Path, conn=None, reprocess: bool = False) -> dict:
    if conn is not None:
        file_hash = repository.file_sha256(path)
        original = repository.find_document_by_hash(conn, file_hash)

        if original and not reprocess:
            document_id = repository.create_document(
                conn, path, file_hash, duplicate_of=original["id"]
            )
            repository.add_event(
                conn, document_id, "duplicate_check", "skipped",
                details={"duplicate_of_document_id": original["id"]},
            )
            repository.finish_document(conn, document_id, "completed")
            conn.commit()
            logger.info("%s is an exact duplicate of %s; skipped.",
                        path.name, original["filename"])
            return build_duplicate_file_report(path, original, document_id)

        document_id = repository.create_document(conn, path, file_hash)
        conn.commit()

        return process_document(path, conn, document_id)

    return process_document(path)


def process_document(path: Path, conn=None, document_id=None, job_id=None,
                     on_stage=None) -> dict:
    path = Path(path)
    started = time.perf_counter()
    timing = {}
    stage = "ingestion"

    def enter(name: str):
        nonlocal stage
        stage = name
        if on_stage is not None:
            try:
                on_stage(name)
            except Exception:
                logger.warning("Stage callback failed for %s", name, exc_info=True)

    if conn is not None:
        repository.clear_document_results(conn, document_id)
        conn.commit()

    try:
        enter("ingestion")
        document = process_file(str(path))
        timing["ingestion"] = round(time.perf_counter() - started, 2)

        enter("extraction")
        step = time.perf_counter()
        invoice = extract_invoice(document)
        timing["extraction"] = round(time.perf_counter() - step, 2)

        enter("validation")
        step = time.perf_counter()
        validation = validate_invoice(invoice)

        duplicate = None

        if conn is not None:
            duplicate = repository.find_duplicate_invoice(
                conn, invoice.supplier_name, invoice.invoice_number,
                exclude_document_id=document_id,
            )
            if duplicate:
                _add_duplicate_issue(validation, duplicate)

        timing["validation"] = round(time.perf_counter() - step, 3)
        timing["total"] = round(time.perf_counter() - started, 2)

        report = build_report(document, invoice, validation, timing)

        if conn is not None:
            enter("storage")
            step = time.perf_counter()

            page_count = repository.save_pages(conn, document_id, document)
            invoice_id = repository.save_invoice(
                conn, document_id, invoice, report,
                duplicate_of=duplicate["id"] if duplicate else None,
                extraction_model=llm.last_model() or os.getenv("LLM_MODEL"),
            )

            for name in ("ingestion", "extraction", "validation"):
                repository.add_event(conn, document_id, name, "succeeded",
                                     timing.get(name), job_id=job_id)

            repository.add_event(
                conn, document_id, "storage", "succeeded",
                time.perf_counter() - step,
                {"invoice_id": invoice_id, "status": report["status"]},
                job_id=job_id,
            )

            enter("indexing")
            step = time.perf_counter()

            try:
                with conn.transaction():
                    chunk_count = index_document(conn, document_id)

                timing["indexing"] = round(time.perf_counter() - step, 2)
                repository.add_event(
                    conn, document_id, "indexing", "succeeded", timing["indexing"],
                    {"chunks": chunk_count}, job_id=job_id,
                )
                report["document"]["search_chunks"] = chunk_count

            except Exception as exc:
                logger.exception("Search indexing failed for %s", path.name)
                repository.add_event(
                    conn, document_id, "indexing", "failed",
                    time.perf_counter() - step, {"error": str(exc)}, job_id=job_id,
                )
                report["document"]["search_chunks"] = 0
                report["document"]["search_indexing_error"] = str(exc)

            timing["total"] = round(time.perf_counter() - started, 2)
            repository.finish_document(conn, document_id, "completed", page_count)
            conn.commit()

            report["document"]["document_id"] = str(document_id)
            report["document"]["invoice_id"] = str(invoice_id)

        return report

    except Exception as exc:
        logger.exception("Failed to report on %s (stage: %s)", path.name, stage)
        timing["total"] = round(time.perf_counter() - started, 2)
        report = build_error_report(path, exc, timing)
        report["failed_stage"] = stage

        if conn is not None and document_id is not None:
            try:
                conn.rollback()
                repository.add_event(
                    conn, document_id, stage, "failed", timing["total"],
                    {"error": report["error"]}, job_id=job_id,
                )
                repository.finish_document(
                    conn, document_id, "failed", error=report["error"]
                )
                conn.commit()
                report["document"]["document_id"] = str(document_id)
            except Exception:
                logger.exception("Could not record the failure in the database.")

        return report


def line_items_html(line_items: list[dict]) -> str | None:
    if not line_items:
        return None

    def cell(value) -> str:
        return "" if value is None else html.escape(str(value))

    def money(value) -> str:
        return "" if value is None else f"{value:.2f}"

    rows = "".join(
        "<tr>"
        f"<td>{cell(item.get('no'))}</td>"
        f"<td>{cell(item.get('description'))}</td>"
        f"<td>{cell(item.get('quantity'))}</td>"
        f"<td>{money(item.get('unit_price'))}</td>"
        f"<td>{money(item.get('amount'))}</td>"
        "</tr>"
        for item in line_items
    )

    return (
        "<table>"
        "<thead><tr><th>No</th><th>Description</th><th>Quantity</th>"
        "<th>Unit Price</th><th>Amount</th></tr></thead>"
        f"<tbody>{rows}</tbody>"
        "</table>"
    )


def summary_row(report: dict, report_name: str) -> dict:
    invoice = report.get("invoice", {})
    validation = report.get("validation", {})
    timing = report.get("document", {}).get("timing_seconds", {})

    row = {
        "filename": report.get("document", {}).get("filename"),
        "status": report["status"],
        "requires_review": report["status"] != "PASSED",
        "time_seconds": timing.get("total"),
    }

    for field, _ in INVOICE_FIELDS:
        row[field] = invoice.get(field, {}).get("value")

    row["line_items"] = line_items_html(report.get("line_items") or [])
    row["errors"] = validation.get("error_count")
    row["warnings"] = validation.get("warning_count")
    row["review_reasons"] = report.get("review", {}).get("reasons", [])

    if report.get("error"):
        row["error"] = report["error"]
        row["review_reasons"] = [f"Processing failed: {report['error']}"]

    if report.get("duplicate_of"):
        row["duplicate_of"] = report["duplicate_of"]

    document = report.get("document", {})
    row["document_id"] = document.get("document_id")
    row["invoice_id"] = document.get("invoice_id")
    row["report_file"] = report_name

    return row


def _write_json(path: Path, content: dict):
    with open(path, "w", encoding="utf-8") as file:
        json.dump(content, file, ensure_ascii=False, indent=2, default=str)


def build_summary(
    rows: list[dict],
    data_directory,
    total_seconds: float,
    database: str = "not used",
) -> dict:
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_folder": str(data_directory),
        "database": database,
        "total_documents": len(rows),
        "total_time_seconds": round(total_seconds, 2),
        "requires_review": sum(row["requires_review"] for row in rows),
        "by_status": {
            status: sum(row["status"] == status for row in rows)
            for status in ("PASSED", "NEEDS REVIEW", "FAILED", "DUPLICATE", "ERROR")
        },
        "documents": rows,
    }


def run_reports(
    data_directory: str | Path,
    output_directory: str | Path = DEFAULT_OUTPUT_DIR,
    use_database: bool = True,
    reprocess: bool = False,
) -> dict:
    data_directory = Path(data_directory)
    output_directory = Path(output_directory)

    if not data_directory.is_dir():
        raise NotADirectoryError(f"Invalid directory: {data_directory}")

    output_directory.mkdir(parents=True, exist_ok=True)

    files = sorted(
        (p for p in data_directory.iterdir()
         if p.is_file() and p.suffix.lower() in LOADERS),
        key=lambda p: p.name.lower(),
    )

    conn = None
    database_status = "not used"

    if use_database and repository.database_configured():
        try:
            conn = repository.connect()
            database_status = "saved"
        except Exception as exc:
            database_status = f"not saved: {type(exc).__name__}: {exc}"
            logger.error("Database unavailable, writing JSON reports only: %s", exc)

    rows = []
    run_started = time.perf_counter()

    try:
        for path in files:
            logger.info("Processing %s", path.name)
            report = report_file(path, conn=conn, reprocess=reprocess)

            report_name = f"{path.stem}_{path.suffix.lstrip('.').lower()}_report.json"
            _write_json(output_directory / report_name, report)

            rows.append(summary_row(report, report_name))

            logger.info("%s -> %s (%s)", path.name, report["status"], report_name)
    finally:
        if conn is not None:
            conn.close()

    summary = build_summary(
        rows, data_directory, time.perf_counter() - run_started, database_status
    )

    _write_json(output_directory / "summary_report.json", summary)
    logger.info("Summary written to %s", output_directory / "summary_report.json")

    return summary


def main():
    parser = argparse.ArgumentParser(description="Clean invoice reports.")
    parser.add_argument("data_directory", nargs="?", default="DATA")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument(
        "--no-db", action="store_true",
        help="only write JSON reports; do not store anything in the database",
    )
    parser.add_argument(
        "--reprocess", action="store_true",
        help="process files again even if the exact same file was processed before",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    if not Path(args.data_directory).is_dir():
        logger.error("Directory does not exist: %s", args.data_directory)
        sys.exit(1)

    run_reports(
        args.data_directory,
        args.out,
        use_database=not args.no_db,
        reprocess=args.reprocess,
    )


if __name__ == "__main__":
    main()
