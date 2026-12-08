from __future__ import annotations

import json
import os
from decimal import Decimal
from uuid import uuid4
from pathlib import Path

import pytest

from app.evaluation.common import WORK_DIR

TEST_UPLOAD_DIR = WORK_DIR / "test_uploads"
os.environ["RUN_WORKER"] = "false"
os.environ["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)
os.environ["RATE_LIMIT_ENABLED"] = "false"

from app.evaluation.dataset.generate import FILES_DIR, LABELS_PATH, PREFIX  # noqa: E402
from app.evaluation.dataset.generate import main as generate_dataset  # noqa: E402
from app.extraction.schemas import InvoiceExtraction  # noqa: E402


@pytest.fixture(scope="session")
def labels() -> dict:
    if not LABELS_PATH.exists():
        generate_dataset()
    return {entry["file"]: entry for entry in json.loads(LABELS_PATH.read_text("utf-8"))["documents"]}


@pytest.fixture(scope="session")
def dataset_file(labels):
    def get(name: str) -> Path:
        path = FILES_DIR / name
        assert path.exists(), f"{name} missing; run python -m app.evaluation.dataset.generate"
        return path
    return get


@pytest.fixture(scope="session")
def first_of(labels, dataset_file):
    def get(fmt: str, variant: str | None = None, scenario: str | None = None) -> tuple[Path, dict]:
        for name, label in sorted(labels.items()):
            if (label["kind"] == "generated" and label["format"] == fmt
                    and (variant is None or label["variant"] == variant)
                    and (scenario is None or label["scenario"] == scenario)):
                return dataset_file(name), label
        pytest.skip(f"no {fmt}/{variant}/{scenario} invoice in the dataset")
    return get


def make_extraction(**overrides) -> InvoiceExtraction:
    data = {
        "invoice_number": f"EVT-{uuid4().hex[:8].upper()}",
        "invoice_date": "2026-03-05",
        "supplier_name": "Northwind Traders Ltd",
        "supplier_basis": "letterhead",
        "customer_name": "Acme Corporation",
        "currency": "USD",
        "subtotal": Decimal("300.00"),
        "tax": Decimal("30.00"),
        "tax_rate": Decimal("10"),
        "total": Decimal("330.00"),
        "line_items": [
            {"description": "Logo design", "quantity": Decimal("1"),
             "unit_price": Decimal("200.00"), "amount": Decimal("200.00")},
            {"description": "Business cards", "quantity": Decimal("2"),
             "unit_price": Decimal("50.00"), "amount": Decimal("100.00")},
        ],
        "uncertain_fields": [],
        "missing_fields": [],
        "requires_review": False,
        "review_reasons": [],
        "evidence": {},
        "document_type": "invoice",
    }
    data.update(overrides)
    return InvoiceExtraction.model_validate(data)


class FakeExtraction:
    def __init__(self):
        self.result = make_extraction()
        self.error: Exception | None = None
        self.calls = 0

    def __call__(self, document, client=None):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def fake_extraction(monkeypatch) -> FakeExtraction:
    fake = FakeExtraction()
    monkeypatch.setattr("app.reporting.report.extract_invoice", fake)
    return fake


@pytest.fixture
def no_indexing(monkeypatch):
    monkeypatch.setattr("app.reporting.report.index_document", lambda conn, document_id: 0)
    monkeypatch.setattr("app.apis.services.corrections.index_document", lambda conn, document_id: 0)


HIDE_JOB = "update processing_jobs set queued_at = now() + interval '1 day' where id = %s"


def hide_test_jobs(monkeypatch):
    from app.apis.services import jobs

    original = jobs.enqueue

    def enqueue(conn, document_id, max_attempts, reason="upload"):
        job = original(conn, document_id, max_attempts, reason)
        conn.execute(HIDE_JOB, (job["id"],))
        return job

    monkeypatch.setattr(jobs, "enqueue", enqueue)


@pytest.fixture(scope="session")
def database():
    from app.db.repository import connect, database_configured

    if not database_configured():
        pytest.skip("DATABASE_URL is not set")
    try:
        with connect() as conn:
            conn.execute("select 1")
    except Exception as exc:
        pytest.skip(f"database not reachable: {exc}")

    session_patch = pytest.MonkeyPatch()
    hide_test_jobs(session_patch)

    yield

    session_patch.undo()

    from app.evaluation.common import cleanup_test_documents
    with connect() as conn:
        cleanup_test_documents(conn, TEST_UPLOAD_DIR)


@pytest.fixture(scope="session")
def client(database):
    from fastapi.testclient import TestClient
    from app.apis.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def pool(client):
    from app.apis.deps import get_pool
    return get_pool()


@pytest.fixture
def conn(pool):
    with pool.connection() as connection:
        yield connection


def unique_copy(source: Path, tmp_path: Path, tag: str) -> Path:
    target = tmp_path / f"{PREFIX}{tag}_{os.urandom(4).hex()}{source.suffix}"
    data = source.read_bytes()
    if source.suffix.lower() in (".csv", ".txt"):
        data += f"\n{target.stem}\n".encode()
    else:
        data += os.urandom(16)
    target.write_bytes(data)
    return target


@pytest.fixture
def upload(client, tmp_path):
    def do(source: Path, tag: str = "doc", force: bool = False) -> dict:
        path = unique_copy(source, tmp_path, tag)
        with open(path, "rb") as handle:
            response = client.post("/documents", params={"force": str(force).lower()},
                                   files=[("files", (path.name, handle))])
        assert response.status_code in (200, 202), response.text
        return response.json()["documents"][0]
    return do


@pytest.fixture
def run_job(pool):
    from app.apis.services import jobs
    from app.apis.worker import JobWorker

    columns = ", ".join(jobs.JOB_COLUMNS)

    def do(document_id) -> dict:
        with pool.connection() as conn:
            row = conn.execute(
                f"""
                update processing_jobs
                set status = 'running', attempt = attempt + 1, started_at = now(),
                    finished_at = null, current_stage = null
                where id = (select id from processing_jobs
                            where document_id = %s and status = 'queued'
                            order by queued_at desc limit 1)
                returning {columns}
                """,
                (document_id,),
            ).fetchone()
            assert row is not None, "no queued job for this document"
            conn.execute("update documents set status = 'processing' where id = %s", (document_id,))
        JobWorker(pool)._run(dict(zip(jobs.JOB_COLUMNS, row)))
        with pool.connection() as conn:
            job = jobs.get_latest_job(conn, document_id)
            if job["status"] == "queued":
                conn.execute(HIDE_JOB, (job["id"],))
            return job
    return do
