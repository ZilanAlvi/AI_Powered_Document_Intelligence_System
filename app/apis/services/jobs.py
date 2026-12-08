from __future__ import annotations

import os

from app.db import repository


STALE_SECONDS = int(os.getenv("JOB_STALE_SECONDS", "180"))
RETRY_DELAY_SECONDS = int(os.getenv("JOB_RETRY_DELAY_SECONDS", "30"))
NO_RETRY_STAGES = {"ingestion"}

JOB_COLUMNS = [
    "id", "document_id", "status", "current_stage", "attempt", "max_attempts",
    "error_message", "queued_at", "started_at", "finished_at", "updated_at",
]
_SELECT = f"select {', '.join(JOB_COLUMNS)} from processing_jobs"


def _job(row) -> dict | None:
    return dict(zip(JOB_COLUMNS, row)) if row else None


def get_job(conn, job_id) -> dict | None:
    return _job(conn.execute(f"{_SELECT} where id = %s", (job_id,)).fetchone())


def get_active_job(conn, document_id) -> dict | None:
    return _job(conn.execute(
        f"{_SELECT} where document_id = %s and status in ('queued', 'running') "
        "order by queued_at desc limit 1",
        (document_id,),
    ).fetchone())


def get_latest_job(conn, document_id) -> dict | None:
    return _job(conn.execute(
        f"{_SELECT} where document_id = %s order by queued_at desc limit 1",
        (document_id,),
    ).fetchone())


def list_jobs(conn, status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
    rows = conn.execute(
        f"{_SELECT} where (%s::text is null or status = %s) "
        "order by queued_at desc limit %s offset %s",
        (status, status, limit, offset),
    ).fetchall()
    return [_job(row) for row in rows]


def queue_counts(conn) -> dict:
    rows = conn.execute(
        "select status, count(*) from processing_jobs group by status"
    ).fetchall()
    counts = {"queued": 0, "running": 0, "succeeded": 0, "failed": 0}
    counts.update({status: count for status, count in rows})
    return counts


def enqueue(conn, document_id, max_attempts: int, reason: str = "upload") -> dict:
    job = _job(conn.execute(
        f"""
        insert into processing_jobs (document_id, max_attempts)
        values (%s, %s)
        returning {', '.join(JOB_COLUMNS)}
        """,
        (document_id, max_attempts),
    ).fetchone())

    conn.execute(
        "update documents set status = 'queued', error_message = null where id = %s",
        (document_id,),
    )
    repository.add_event(conn, document_id, "queue", "started",
                         details={"reason": reason}, job_id=job["id"])
    return job


def claim_next(conn) -> dict | None:
    job = _job(conn.execute(
        f"""
        update processing_jobs
        set status = 'running', attempt = attempt + 1, started_at = now(),
            finished_at = null, current_stage = null
        where id = (
            select id from processing_jobs
            where status = 'queued' and queued_at <= now()
            order by queued_at
            for update skip locked
            limit 1
        )
        returning {', '.join(JOB_COLUMNS)}
        """
    ).fetchone())

    if job:
        conn.execute(
            "update documents set status = 'processing' where id = %s",
            (job["document_id"],),
        )

    return job


def set_stage(conn, job_id, stage: str):
    conn.execute(
        "update processing_jobs set current_stage = %s where id = %s",
        (stage, job_id),
    )


def heartbeat(conn, job_id):
    conn.execute(
        "update processing_jobs set updated_at = now() where id = %s and status = 'running'",
        (job_id,),
    )


def finish_job(conn, job: dict, ok: bool, error: str | None = None,
               failed_stage: str | None = None) -> str:
    if ok:
        conn.execute(
            "update processing_jobs set status = 'succeeded', finished_at = now(), "
            "error_message = null where id = %s",
            (job["id"],),
        )
        return "succeeded"

    retryable = failed_stage not in NO_RETRY_STAGES
    attempts_left = job["attempt"] < job["max_attempts"]

    if retryable and attempts_left:
        delay = RETRY_DELAY_SECONDS * job["attempt"]
        conn.execute(
            """
            update processing_jobs
            set status = 'queued', error_message = %s,
                queued_at = now() + make_interval(secs => %s)
            where id = %s
            """,
            (error, delay, job["id"]),
        )
        conn.execute(
            "update documents set status = 'queued' where id = %s",
            (job["document_id"],),
        )
        return "retry"

    conn.execute(
        "update processing_jobs set status = 'failed', finished_at = now(), "
        "error_message = %s where id = %s",
        (error, job["id"]),
    )
    conn.execute(
        "update documents set status = 'failed', "
        "error_message = coalesce(%s, error_message) where id = %s",
        (error, job["document_id"]),
    )
    return "failed"


def recover_stale(conn) -> int:
    rows = conn.execute(
        """
        update processing_jobs
        set status = case when attempt < max_attempts then 'queued' else 'failed' end,
            queued_at = now(),
            finished_at = case when attempt < max_attempts then null else now() end,
            error_message = 'Worker stopped while processing (no heartbeat).'
        where status = 'running'
          and updated_at < now() - make_interval(secs => %s)
        returning document_id, status
        """,
        (STALE_SECONDS,),
    ).fetchall()

    for document_id, status in rows:
        conn.execute(
            "update documents set status = %s where id = %s",
            ("queued" if status == "queued" else "failed", document_id),
        )

    return len(rows)


def failed_documents_without_job(conn) -> list:
    return [
        row[0]
        for row in conn.execute(
            """
            select d.id from documents d
            where d.status = 'failed'
              and not exists (
                  select 1 from processing_jobs j
                  where j.document_id = d.id and j.status in ('queued', 'running')
              )
            order by d.created_at
            """
        ).fetchall()
    ]
