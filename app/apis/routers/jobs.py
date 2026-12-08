from __future__ import annotations

from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.apis.deps import JOB_MAX_ATTEMPTS, get_conn
from app.apis.services import jobs


router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", summary="List processing jobs")
def list_jobs(
    status_filter: Optional[Literal["queued", "running", "succeeded", "failed"]] = Query(
        None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    return {"counts": jobs.queue_counts(conn),
            "items": jobs.list_jobs(conn, status_filter, limit, offset)}


@router.get("/{job_id}", summary="Job details")
def get_job(job_id: UUID, conn=Depends(get_conn)):
    job = jobs.get_job(conn, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Job {job_id} not found.")
    return job


@router.post(
    "/reprocess-failed",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue every failed document again",
)
def reprocess_failed(conn=Depends(get_conn)):
    """Queues a new job (with fresh attempts) for each failed document that
    is not already queued or running."""

    queued = []
    for document_id in jobs.failed_documents_without_job(conn):
        job = jobs.enqueue(conn, document_id, JOB_MAX_ATTEMPTS, reason="reprocess_failed")
        queued.append({"document_id": document_id, "job_id": job["id"]})

    return {"queued": len(queued), "jobs": queued}
