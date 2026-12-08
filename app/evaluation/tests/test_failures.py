import pytest

pytestmark = pytest.mark.db


def job_events(client, document_id) -> list[tuple]:
    detail = client.get(f"/documents/{document_id}").json()
    return [(event["stage"], event["status"]) for event in detail["events"]]


def test_broken_files_are_refused_at_upload(client, dataset_file):
    for name in ("evaltest_broken_corrupt.jpg", "evaltest_broken_garbage.pdf"):
        data = dataset_file(name).read_bytes()
        response = client.post("/documents", files=[("files", (name, data))])
        assert response.status_code == 400, name
        assert response.json()["documents"][0]["status"] == "rejected"


def _corrupt_stored_file(conn, document_id, data: bytes):
    from pathlib import Path
    stored = conn.execute("select storage_path from documents where id = %s", (document_id,)).fetchone()[0]
    Path(stored).write_bytes(data)


def test_corrupt_file_fails_at_ingestion_without_retry(client, upload, run_job, fake_extraction,
                                                       first_of, dataset_file, conn):
    document_id = upload(first_of("jpg", "scan")[0], "corrupt")["document_id"]
    _corrupt_stored_file(conn, document_id, dataset_file("evaltest_broken_corrupt.jpg").read_bytes())
    job = run_job(document_id)

    assert job["status"] == "failed" and job["attempt"] == 1
    assert fake_extraction.calls == 0
    status = client.get(f"/documents/{document_id}/status").json()
    assert status["status"] == "failed" and status["error"]
    assert ("ingestion", "failed") in job_events(client, document_id)

    result = client.get(f"/documents/{document_id}/result")
    assert result.status_code == 409 and "Processing failed" in result.json()["detail"]["message"]


def test_unrepairable_pdf_fails_cleanly(client, upload, run_job, fake_extraction, first_of, dataset_file, conn):
    document_id = upload(first_of("pdf", "text_layer")[0], "garbage")["document_id"]
    _corrupt_stored_file(conn, document_id, dataset_file("evaltest_broken_garbage.pdf").read_bytes())
    job = run_job(document_id)
    assert job["status"] == "failed" and job["attempt"] == 1
    assert "E:\\" not in (job["error_message"] or "") and "/uploads/" not in (job["error_message"] or "")


def test_ai_outage_is_retried_then_fails(client, upload, run_job, fake_extraction, first_of, conn):
    fake_extraction.error = ConnectionError("Gemini unreachable")
    document_id = upload(first_of("csv")[0], "outage")["document_id"]
    conn.execute("update processing_jobs set max_attempts = 2 where document_id = %s", (document_id,))
    conn.commit()

    first = run_job(document_id)
    assert first["status"] == "queued" and first["attempt"] == 1
    assert "Gemini unreachable" in first["error_message"]
    assert client.get(f"/documents/{document_id}/status").json()["status"] == "queued"

    second = run_job(document_id)
    assert second["status"] == "failed" and second["attempt"] == 2
    assert fake_extraction.calls == 2
    assert ("extraction", "failed") in job_events(client, document_id)


def test_ai_recovers_on_retry(client, upload, run_job, fake_extraction, no_indexing, first_of):
    fake_extraction.error = TimeoutError("timeout")
    document_id = upload(first_of("csv")[0], "recover")["document_id"]
    assert run_job(document_id)["status"] == "queued"

    fake_extraction.error = None
    job = run_job(document_id)
    assert job["status"] == "succeeded" and job["attempt"] == 2
    assert client.get(f"/documents/{document_id}/result").status_code == 200


def test_missing_stored_file_fails_without_retry(client, upload, run_job, fake_extraction, first_of, conn):
    document_id = upload(first_of("csv")[0], "vanished")["document_id"]
    conn.execute("update documents set storage_path = 'uploads/nowhere/gone.csv' where id = %s", (document_id,))
    conn.commit()

    job = run_job(document_id)
    assert job["status"] == "failed" and job["attempt"] == 1
    assert "missing" in job["error_message"].lower()


def test_worker_crash_is_recorded_and_retried(client, upload, run_job, monkeypatch, first_of):
    def crash(*args, **kwargs):
        raise MemoryError("worker ran out of memory")

    monkeypatch.setattr("app.apis.worker.process_document", crash)
    document_id = upload(first_of("csv")[0], "crash")["document_id"]
    job = run_job(document_id)

    assert job["status"] == "queued"
    assert "MemoryError" in job["error_message"]
    assert ("job", "failed") in job_events(client, document_id)


def test_stuck_job_is_put_back_in_the_queue(upload, first_of, conn):
    from app.apis.services import jobs
    from app.evaluation.tests.conftest import HIDE_JOB

    document_id = upload(first_of("csv")[0], "stuck")["document_id"]
    job = jobs.get_latest_job(conn, document_id)
    conn.execute("update processing_jobs set status = 'running', attempt = 1 where id = %s", (job["id"],))
    conn.commit()
    conn.execute("alter table processing_jobs disable trigger processing_jobs_updated_at")
    try:
        conn.execute("update processing_jobs set updated_at = now() - interval '10 minutes' where id = %s",
                     (job["id"],))
    finally:
        conn.execute("alter table processing_jobs enable trigger processing_jobs_updated_at")
    conn.commit()

    recovered = jobs.recover_stale(conn)
    conn.execute(HIDE_JOB, (job["id"],))
    conn.commit()

    assert recovered >= 1
    after = jobs.get_job(conn, job["id"])
    assert after["status"] == "queued"
    assert "no heartbeat" in after["error_message"]


def test_stuck_job_without_attempts_left_fails(upload, first_of, conn):
    from app.apis.services import jobs

    document_id = upload(first_of("csv")[0], "stuck_last")["document_id"]
    job = jobs.get_latest_job(conn, document_id)
    conn.execute("update processing_jobs set status = 'running', attempt = max_attempts where id = %s",
                 (job["id"],))
    conn.execute("alter table processing_jobs disable trigger processing_jobs_updated_at")
    try:
        conn.execute("update processing_jobs set updated_at = now() - interval '10 minutes' where id = %s",
                     (job["id"],))
    finally:
        conn.execute("alter table processing_jobs enable trigger processing_jobs_updated_at")
    conn.commit()

    jobs.recover_stale(conn)
    conn.commit()

    assert jobs.get_job(conn, job["id"])["status"] == "failed"


def test_failed_document_can_be_reprocessed(client, upload, run_job, fake_extraction, no_indexing,
                                            first_of, conn):
    fake_extraction.error = ConnectionError("down")
    document_id = upload(first_of("csv")[0], "again")["document_id"]
    conn.execute("update processing_jobs set max_attempts = 1 where document_id = %s", (document_id,))
    conn.commit()
    assert run_job(document_id)["status"] == "failed"

    response = client.post(f"/documents/{document_id}/reprocess")
    assert response.status_code in (200, 202), response.text

    fake_extraction.error = None
    assert run_job(document_id)["status"] == "succeeded"
    assert client.get(f"/documents/{document_id}/result").json()["status"] == "PASSED"


def test_validation_problem_is_not_a_processing_failure(client, upload, run_job, fake_extraction,
                                                         no_indexing, first_of):
    from app.evaluation.tests.conftest import make_extraction
    from uuid import uuid4

    fake_extraction.result = make_extraction(invoice_number=f"EVT-{uuid4().hex[:8]}",
                                             subtotal="999.00", total="1098.90", tax="99.90")
    document_id = upload(first_of("csv")[0], "invalid")["document_id"]

    assert run_job(document_id)["status"] == "succeeded"
    result = client.get(f"/documents/{document_id}/result").json()
    assert result["status"] == "FAILED"
    assert any("Line-item amounts sum to" in reason for reason in result["review"]["reasons"])
