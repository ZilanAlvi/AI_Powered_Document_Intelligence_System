from __future__ import annotations

import shutil
from pathlib import Path

from app.evaluation.dataset.generate import PREFIX

EVALUATION_DIR = Path(__file__).resolve().parent
WORK_DIR = EVALUATION_DIR / ".work"
REPORTS_DIR = EVALUATION_DIR / "reports"


def cleanup_test_documents(conn, upload_dir: Path | None = None) -> int:
    deleted = conn.execute(
        "delete from documents where filename like %s returning id",
        (PREFIX.replace("_", r"\_") + "%",),
    ).fetchall()

    if deleted:
        conn.execute("delete from answer_cache")
    conn.commit()

    if upload_dir is not None and upload_dir.exists():
        shutil.rmtree(upload_dir, ignore_errors=True)

    return len(deleted)


def foreign_active_jobs(conn) -> dict:
    rows = conn.execute(
        """
        select j.status, count(*)
        from processing_jobs j join documents d on d.id = j.document_id
        where j.status in ('queued', 'running') and d.filename not like %s
        group by j.status
        """,
        (PREFIX.replace("_", r"\_") + "%",),
    ).fetchall()
    return dict(rows)
