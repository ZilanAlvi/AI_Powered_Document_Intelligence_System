from __future__ import annotations

import hashlib
import logging
import re
import shutil
import uuid
from pathlib import Path
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.encoders import jsonable_encoder

from app.apis.deps import JOB_MAX_ATTEMPTS, MAX_UPLOAD_BYTES, UPLOAD_DIR, get_conn
from app.apis.services import jobs, results
from app.db import repository
from app.ingestion.processor import LOADERS
from app.security import UnsafeFileError, check_upload_content

INLINE_TYPES = {
    ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".bmp": "image/bmp",
}


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = sorted(LOADERS)
CHUNK_BYTES = 1024 * 1024


def _safe_filename(name: str | None) -> str:
    name = Path(name or "upload").name
    name = re.sub(r"[^\w.\- ()]", "_", name).strip(" .") or "upload"
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    return f"{stem[:150]}{suffix}"


def _save_upload(upload: UploadFile, filename: str) -> tuple[Path, str, int]:
    folder = UPLOAD_DIR / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    digest = hashlib.sha256()
    size = 0

    try:
        with open(path, "wb") as out:
            while block := upload.file.read(CHUNK_BYTES):
                size += len(block)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        f"'{filename}' is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
                    )
                digest.update(block)
                out.write(block)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise

    if size == 0:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"'{filename}' is empty.")

    try:
        check_upload_content(path, Path(filename).suffix.lower())
    except UnsafeFileError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"'{filename}': {exc}")

    return path, digest.hexdigest(), size


def _document_or_404(conn, document_id) -> dict:
    document = results.get_document(conn, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} not found.")
    return document


def _job_summary(job: dict | None) -> dict | None:
    if job is None:
        return None
    return {
        "job_id": job["id"],
        "status": job["status"],
        "stage": job["current_stage"],
        "attempt": job["attempt"],
        "max_attempts": job["max_attempts"],
        "error": job["error_message"],
        "queued_at": job["queued_at"],
        "started_at": job["started_at"],
        "finished_at": job["finished_at"],
    }


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload documents for background processing",
    responses={
        200: {"description": "Nothing queued: every file was an exact duplicate."},
        400: {"description": "No file could be accepted."},
    },
)
def upload_documents(
    files: list[UploadFile] = File(..., description="One or more documents."),
    force: bool = Query(False, description="Process even if the exact same file was uploaded before."),
    conn=Depends(get_conn),
):
    """
    Saves each file and queues it for OCR -> extraction -> validation ->
    indexing. Returns immediately (202); poll `GET /documents/{id}/status`.

    An exact re-upload (same bytes) of a document that is already processed
    or in progress is not processed again: it is recorded as a duplicate
    pointing to the original (use `force=true` to process it anyway).
    """

    outcomes = []

    for upload in files:
        filename = _safe_filename(upload.filename)
        extension = Path(filename).suffix.lower()

        if extension not in LOADERS:
            outcomes.append({
                "filename": filename, "status": "rejected",
                "error": f"Unsupported file type '{extension or 'none'}'. "
                         f"Allowed: {', '.join(ALLOWED_EXTENSIONS)}.",
            })
            continue

        try:
            path, file_hash, size = _save_upload(upload, filename)
        except HTTPException as exc:
            outcomes.append({"filename": filename, "status": "rejected", "error": exc.detail})
            continue
        finally:
            upload.file.close()

        original = None if force else repository.find_document_by_hash(
            conn, file_hash, include_pending=True
        )

        if original:
            document_id = repository.create_document(
                conn, path, file_hash, duplicate_of=original["id"],
                filename=filename, status="completed",
            )
            repository.add_event(
                conn, document_id, "duplicate_check", "skipped",
                details={"duplicate_of_document_id": original["id"]},
            )
            conn.commit()
            outcomes.append({
                "filename": filename, "status": "duplicate", "document_id": document_id,
                "size_bytes": size,
                "duplicate_of": {
                    "document_id": original["id"], "filename": original["filename"],
                    "status": original["status"], "uploaded_at": original["created_at"],
                },
                "message": "This exact file was uploaded before; it was not processed "
                           "again. Use force=true to process it anyway.",
            })
            continue

        document_id = repository.create_document(
            conn, path, file_hash, filename=filename, status="queued"
        )
        job = jobs.enqueue(conn, document_id, JOB_MAX_ATTEMPTS, reason="upload")
        conn.commit()

        outcomes.append({
            "filename": filename, "status": "queued", "document_id": document_id,
            "job_id": job["id"], "size_bytes": size,
            "status_url": f"/documents/{document_id}/status",
            "result_url": f"/documents/{document_id}/result",
        })

    queued = sum(1 for outcome in outcomes if outcome["status"] == "queued")
    duplicates = sum(1 for outcome in outcomes if outcome["status"] == "duplicate")

    if queued:
        code = status.HTTP_202_ACCEPTED
    elif duplicates:
        code = status.HTTP_200_OK
    else:
        code = status.HTTP_400_BAD_REQUEST

    return JSONResponse(
        status_code=code,
        content=jsonable_encoder({
            "queued": queued,
            "duplicates": duplicates,
            "rejected": len(outcomes) - queued - duplicates,
            "documents": outcomes,
        }),
    )


@router.get("", summary="List documents")
def list_documents(
    status_filter: Optional[Literal["queued", "processing", "completed", "failed"]] = Query(
        None, alias="status"),
    file_type: Optional[str] = None,
    filename: Optional[str] = Query(None, description="Filename contains (case-insensitive)."),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    return results.list_documents(conn, status_filter, file_type, filename, limit, offset)


@router.get("/{document_id}", summary="Document details and processing history")
def get_document(document_id: UUID, conn=Depends(get_conn)):
    document = _document_or_404(conn, document_id)
    invoice = results.get_invoice_row(conn, document_id=document_id)

    return {
        **document,
        "job": _job_summary(jobs.get_latest_job(conn, document_id)),
        "invoice": None if invoice is None else {
            "invoice_id": invoice["id"],
            "invoice_number": invoice["invoice_number"],
            "validation_status": results.STATUS_LABELS.get(invoice["status"]),
            "requires_review": invoice["requires_review"],
        },
        "events": results.get_events(conn, document_id),
    }


@router.get("/{document_id}/status", summary="Processing status (for polling)")
def get_status(document_id: UUID, conn=Depends(get_conn)):
    document = _document_or_404(conn, document_id)
    invoice = results.get_invoice_row(conn, document_id=document_id)

    return {
        "document_id": document["id"],
        "filename": document["filename"],
        "status": document["status"],
        "ready": document["status"] == "completed",
        "duplicate_of_document_id": document["duplicate_of_document_id"],
        "error": document["error_message"],
        "job": _job_summary(jobs.get_latest_job(conn, document_id)),
        "validation_status": (
            results.STATUS_LABELS.get(invoice["status"]) if invoice else None
        ),
        "invoice_id": invoice["id"] if invoice else None,
        "updated_at": document["updated_at"],
    }


@router.get(
    "/{document_id}/result",
    summary="Extracted invoice, line items and validation result",
    responses={409: {"description": "Not processed yet, or processing failed."}},
)
def get_result(document_id: UUID, conn=Depends(get_conn)):
    document = _document_or_404(conn, document_id)
    base = {"document_id": document["id"], "filename": document["filename"]}

    if document["duplicate_of_document_id"]:
        original = document["duplicate_of_document_id"]
        invoice = results.get_invoice_row(conn, document_id=original)
        return {
            **base,
            "status": "DUPLICATE",
            "duplicate_of_document_id": original,
            "message": "Exact duplicate of an earlier upload; showing that document's result.",
            "original_result": results.invoice_result(conn, invoice) if invoice else None,
        }

    if document["status"] != "completed":
        job = jobs.get_latest_job(conn, document_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                **jsonable_encoder(base),
                "status": document["status"],
                "error": document["error_message"],
                "stage": job["current_stage"] if job else None,
                "message": (
                    "Processing failed; see 'error' or reprocess the document."
                    if document["status"] == "failed"
                    else "Not processed yet; poll the status endpoint."
                ),
            },
        )

    invoice = results.get_invoice_row(conn, document_id=document_id)

    if invoice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No invoice was extracted from this document.")

    return {
        **base,
        "file_type": document["file_type"],
        "pages": document["page_count"],
        **results.invoice_result(conn, invoice),
    }


@router.get("/{document_id}/text", summary="Extracted text per page")
def get_text(document_id: UUID, conn=Depends(get_conn)):
    document = _document_or_404(conn, document_id)
    return {
        "document_id": document["id"],
        "filename": document["filename"],
        "pages": results.get_pages(conn, document_id),
    }


@router.get("/{document_id}/file", summary="Download the original file")
def get_file(document_id: UUID, conn=Depends(get_conn)):
    document = _document_or_404(conn, document_id)
    stored = results.get_storage_path(conn, document_id)

    if not stored or not Path(stored).is_file():
        raise HTTPException(status.HTTP_410_GONE, "The original file is no longer stored.")

    extension = Path(document["filename"]).suffix.lower()
    if extension in INLINE_TYPES:
        return FileResponse(stored, filename=document["filename"], media_type=INLINE_TYPES[extension],
                            content_disposition_type="inline")
    return FileResponse(stored, filename=document["filename"], media_type="application/octet-stream",
                        content_disposition_type="attachment",
                        headers={"Content-Security-Policy": "sandbox; default-src 'none'"})


def _remove_stored_file(stored: str | None) -> bool:
    if not stored:
        return False

    path = Path(stored).resolve()
    upload_root = UPLOAD_DIR.resolve()

    if upload_root not in path.parents:
        return False

    folder = path.parent if path.parent != upload_root else None
    try:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=False)
        elif path.exists():
            path.unlink()
        return True
    except OSError:
        logger.warning("Could not remove stored file %s", path, exc_info=True)
        return False


@router.delete(
    "/{document_id}",
    summary="Delete a document and everything extracted from it",
    responses={409: {"description": "The document is being processed right now."}},
)
def delete_document(document_id: UUID, conn=Depends(get_conn)):
    """
    Permanently deletes the document, its page text, extracted invoice,
    line items, validation issues, corrections, search entries, jobs and
    processing history. Exact-duplicate upload records of the same file are
    deleted with it. The uploaded file is removed from storage.
    """

    row = conn.execute(
        "select id, filename, storage_path from documents where id = %s for update",
        (document_id,),
    ).fetchone()

    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} not found.")

    running = conn.execute(
        "select 1 from processing_jobs where document_id = %s and status = 'running'",
        (document_id,),
    ).fetchone()

    if running:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The document is being processed right now; delete it when processing has finished.",
        )

    duplicates = conn.execute(
        "select id, storage_path from documents where duplicate_of_document_id = %s",
        (document_id,),
    ).fetchall()

    ids = [document_id] + [duplicate[0] for duplicate in duplicates]

    conn.execute("delete from documents where id = any(%s::uuid[])", ([str(i) for i in ids],))

    conn.execute("delete from answer_cache")
    conn.commit()

    removed = [_remove_stored_file(path) for path in [row[2]] + [d[1] for d in duplicates]]
    logger.info("Deleted document %s (%s) and %d duplicate record(s).",
                document_id, row[1], len(duplicates))

    return {
        "deleted": document_id,
        "filename": row[1],
        "deleted_duplicate_records": len(duplicates),
        "stored_file_removed": removed[0],
    }


@router.post(
    "/{document_id}/reprocess",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a document to be processed again",
    responses={409: {"description": "Already queued/running, or has manual corrections."}},
)
def reprocess_document(
    document_id: UUID,
    discard_corrections: bool = Query(
        False, description="Allow reprocessing even though manual corrections would be lost."),
    conn=Depends(get_conn),
):
    """
    Runs the whole pipeline again (e.g. after a failure, or with a new
    model). The previous extraction, line items, validation issues and
    search chunks are replaced; the processing history is kept.
    """

    locked = conn.execute(
        "select id from documents where id = %s for update", (document_id,)
    ).fetchone()

    if locked is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {document_id} not found.")

    active = jobs.get_active_job(conn, document_id)
    if active:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"message": "The document is already queued or being processed.",
             "job": jsonable_encoder(_job_summary(active))},
        )

    invoice = results.get_invoice_row(conn, document_id=document_id)
    corrections = results.count_corrections(conn, invoice["id"]) if invoice else 0

    if corrections and not discard_corrections:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This invoice has {corrections} manual correction(s) that reprocessing "
            "would discard. Repeat with discard_corrections=true to continue.",
        )

    stored = results.get_storage_path(conn, document_id)
    if not stored or not Path(stored).is_file():
        raise HTTPException(status.HTTP_410_GONE, "The original file is no longer stored.")

    conn.execute(
        "update documents set duplicate_of_document_id = null where id = %s", (document_id,)
    )
    job = jobs.enqueue(conn, document_id, JOB_MAX_ATTEMPTS, reason="reprocess")

    return {
        "document_id": document_id,
        "status": "queued",
        "job": _job_summary(job),
        "discarded_corrections": corrections,
    }
