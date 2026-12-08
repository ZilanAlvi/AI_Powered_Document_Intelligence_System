from uuid import uuid4

import pytest

from app.evaluation.tests.conftest import make_extraction

pytestmark = pytest.mark.db


def unique_number() -> str:
    return f"EVT-{uuid4().hex[:8].upper()}"


@pytest.fixture
def processed(upload, run_job, fake_extraction, no_indexing, first_of):
    def make(extraction=None) -> str:
        fake_extraction.result = (extraction or make_extraction()).model_copy(
            update={"invoice_number": unique_number()})
        path, _ = first_of("pdf", "text_layer")
        document_id = upload(path, "api")["document_id"]
        assert run_job(document_id)["status"] == "succeeded"
        return document_id
    return make


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] == "ok"
    assert body["worker"]["mode"].startswith("external")


def test_upload_queues_the_document(client, upload, first_of):
    outcome = upload(first_of("png")[0], "queued")
    assert outcome["status"] == "queued" and outcome["job_id"]

    status = client.get(outcome["status_url"]).json()
    assert status["status"] == "queued" and status["ready"] is False
    assert status["job"]["attempt"] == 0


def test_upload_several_files_in_one_request(client, tmp_path, first_of):
    from app.evaluation.tests.conftest import unique_copy
    paths = [unique_copy(first_of(fmt)[0], tmp_path, f"multi_{fmt}") for fmt in ("csv", "xlsx", "png")]
    handles = [open(path, "rb") for path in paths]
    try:
        response = client.post("/documents", files=[("files", (p.name, h)) for p, h in zip(paths, handles)])
    finally:
        for handle in handles:
            handle.close()
    assert response.status_code == 202
    assert response.json()["queued"] == 3


def test_unsupported_and_empty_files_are_rejected(client):
    response = client.post("/documents", files=[
        ("files", ("evaltest_bad.exe", b"MZ....")),
        ("files", ("evaltest_empty.pdf", b"")),
    ])
    assert response.status_code == 400
    outcomes = {item["filename"]: item for item in response.json()["documents"]}
    assert "Unsupported file type" in outcomes["evaltest_bad.exe"]["error"]
    assert "empty" in outcomes["evaltest_empty.pdf"]["error"]


def test_too_large_file_is_rejected(client, monkeypatch):
    monkeypatch.setattr("app.apis.routers.documents.MAX_UPLOAD_BYTES", 1024)
    response = client.post("/documents", files=[("files", ("evaltest_big.txt", b"x" * 5000))])
    assert response.status_code == 400
    assert "larger than" in response.json()["documents"][0]["error"]


def test_path_traversal_filename_is_made_safe(client):
    response = client.post("/documents", files=[("files", ("../../evaltest_escape.txt", b"hello " + uuid4().bytes))])
    name = response.json()["documents"][0]["filename"]
    assert "/" not in name and "\\" not in name and ".." not in name


def test_exact_reupload_is_a_duplicate(client, processed, tmp_path):
    document_id = processed()
    stored = client.get(f"/documents/{document_id}/file").content
    path = tmp_path / "evaltest_again.pdf"
    path.write_bytes(stored)

    with open(path, "rb") as handle:
        body = client.post("/documents", files=[("files", (path.name, handle))]).json()
    duplicate = body["documents"][0]
    assert duplicate["status"] == "duplicate"
    assert duplicate["duplicate_of"]["document_id"] == document_id

    result = client.get(f"/documents/{duplicate['document_id']}/result").json()
    assert result["status"] == "DUPLICATE" and result["original_result"]


def test_result_before_processing_is_409(client, upload, first_of):
    outcome = upload(first_of("csv")[0], "early")
    response = client.get(outcome["result_url"])
    assert response.status_code == 409
    assert "Not processed yet" in response.json()["detail"]["message"]


def test_processed_document_result(client, processed):
    document_id = processed()
    result = client.get(f"/documents/{document_id}/result").json()

    assert result["status"] == "PASSED"
    assert result["invoice"]["invoice_number"]["value"].startswith("EVT-")
    assert result["invoice"]["total"]["value"] == 330
    assert len(result["line_items"]) == 2

    detail = client.get(f"/documents/{document_id}").json()
    stages = [(event["stage"], event["status"]) for event in detail["events"]]
    for stage in ("ingestion", "extraction", "validation", "storage"):
        assert (stage, "succeeded") in stages
    assert detail["job"]["status"] == "succeeded"
    assert detail["page_count"] == 1


def test_text_and_file_endpoints(client, processed):
    document_id = processed()
    text = client.get(f"/documents/{document_id}/text").json()
    assert text["pages"] and "INVOICE" in text["pages"][0]["text"].upper()

    file = client.get(f"/documents/{document_id}/file")
    assert file.status_code == 200 and file.content.startswith(b"%PDF")


def test_document_and_invoice_listings(client, processed, fake_extraction):
    document_id = processed()
    listing = client.get("/documents", params={"filename": "evaltest_api"}).json()
    assert any(item["id"] == document_id for item in listing["items"])

    number = fake_extraction.result.invoice_number
    invoices = client.get("/invoices", params={"invoice_number": number}).json()
    assert invoices["total"] == 1


@pytest.mark.parametrize("path", ["/documents/not-a-uuid", "/documents/not-a-uuid/result"])
def test_malformed_id_is_422(client, path):
    assert client.get(path).status_code == 422


@pytest.mark.parametrize("path", ["/documents/{id}", "/documents/{id}/result", "/documents/{id}/status",
                                  "/invoices/{id}", "/jobs/{id}"])
def test_unknown_id_is_404(client, path):
    assert client.get(path.format(id=uuid4())).status_code == 404


def test_correction_revalidates_and_is_recorded(client, processed):
    document_id = processed(make_extraction(subtotal="350.00", tax="35.00", total="385.00"))
    result = client.get(f"/documents/{document_id}/result").json()
    assert result["status"] == "FAILED"

    response = client.patch(f"/invoices/{result['invoice_id']}", json={
        "fields": {"subtotal": "300", "tax": "30", "total": "330"},
        "corrected_by": "pytest", "reason": "OCR misread",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] == 3 and body["status"] == "PASSED"
    assert body["result"]["invoice"]["subtotal"]["status"] == "corrected"

    history = client.get(f"/invoices/{result['invoice_id']}/corrections").json()["corrections"]
    assert {item["field"] for item in history} == {"subtotal", "tax", "total"}


def test_invalid_correction_is_422(client, processed):
    invoice_id = client.get(f"/documents/{processed()}/result").json()["invoice_id"]
    assert client.patch(f"/invoices/{invoice_id}", json={"fields": {"total": "12O"}}).status_code == 422
    assert client.patch(f"/invoices/{invoice_id}", json={"fields": {"color": "red"}}).status_code == 422
    assert client.patch(f"/invoices/{invoice_id}", json={"unknown": 1}).status_code == 422


def test_unchanged_values_change_nothing(client, processed):
    invoice_id = client.get(f"/documents/{processed()}/result").json()["invoice_id"]
    body = client.patch(f"/invoices/{invoice_id}", json={"fields": {"total": "330.00"}}).json()
    assert body["changed"] == 0


def test_confirming_an_uncertain_field(client, processed):
    extraction = make_extraction(
        uncertain_fields=["supplier_name"], requires_review=True, supplier_basis="payment_details",
        review_reasons=["The supplier was inferred from payment details only ('Northwind Traders Ltd')."])
    result = client.get(f"/documents/{processed(extraction)}/result").json()
    assert result["status"] == "NEEDS REVIEW"
    assert result["invoice"]["supplier_name"]["status"] == "uncertain"

    body = client.patch(f"/invoices/{result['invoice_id']}",
                        json={"confirm_fields": ["supplier_name"], "corrected_by": "pytest"}).json()

    assert body["changes"][0]["action"] == "confirmed"
    supplier = body["result"]["invoice"]["supplier_name"]
    assert supplier["status"] == "confirmed" and supplier["value"] == "Northwind Traders Ltd"
    assert body["status"] == "PASSED"

    again = client.patch(f"/invoices/{result['invoice_id']}", json={"confirm_fields": ["supplier_name"]})
    assert again.status_code == 422


def test_reprocess_requires_discarding_corrections(client, processed):
    document_id = processed()
    invoice_id = client.get(f"/documents/{document_id}/result").json()["invoice_id"]
    client.patch(f"/invoices/{invoice_id}", json={"fields": {"customer_name": "Acme Corp"}})

    assert client.post(f"/documents/{document_id}/reprocess").status_code == 409
    response = client.post(f"/documents/{document_id}/reprocess", params={"discard_corrections": "true"})
    assert response.status_code in (200, 202)
    assert client.get(f"/documents/{document_id}/status").json()["status"] == "queued"


def test_delete_removes_everything(client, processed, conn):
    document_id = processed()
    body = client.delete(f"/documents/{document_id}").json()
    assert body["deleted"] and body["stored_file_removed"]

    assert client.get(f"/documents/{document_id}").status_code == 404
    assert client.delete(f"/documents/{document_id}").status_code == 404
    left = conn.execute("select count(*) from invoices where document_id = %s", (document_id,)).fetchone()[0]
    assert left == 0


def test_delete_while_processing_is_409(client, upload, first_of, conn):
    document_id = upload(first_of("csv")[0], "busy")["document_id"]
    conn.execute("update processing_jobs set status = 'running' where document_id = %s", (document_id,))
    conn.execute("update documents set status = 'processing' where id = %s", (document_id,))
    conn.commit()

    try:
        assert client.delete(f"/documents/{document_id}").status_code == 409
    finally:
        conn.execute("update processing_jobs set status = 'queued' where document_id = %s", (document_id,))
        conn.execute("update documents set status = 'queued' where id = %s", (document_id,))
        conn.commit()


def test_keyword_search_finds_the_document(client, upload, run_job, fake_extraction, first_of):
    number = unique_number()
    fake_extraction.result = make_extraction(invoice_number=number)
    path, _ = first_of("pdf", "text_layer")
    document_id = upload(path, "search")["document_id"]
    assert run_job(document_id)["status"] == "succeeded"

    hits = client.get("/search", params={"q": number, "mode": "keyword"}).json()
    found = [hit for hit in hits["results"] if hit["source"]["document_id"] == document_id]
    assert found and found[0]["source"]["invoice_number"] == number


def test_search_validates_parameters(client):
    assert client.get("/search", params={"q": ""}).status_code == 422
    assert client.get("/search", params={"q": "x", "mode": "magic"}).status_code == 422


def test_ask_answers_from_the_named_document(client, upload, run_job, fake_extraction, first_of,
                                            monkeypatch):
    number = unique_number()
    fake_extraction.result = make_extraction(invoice_number=number)
    document_id = upload(first_of("pdf", "text_layer")[0], "ask")["document_id"]
    assert run_job(document_id)["status"] == "succeeded"
    seen = {}

    def fake_answer(question, results, summary=None, history=None, standalone_question=None):
        seen["documents"] = {hit["source"]["document_id"] for hit in results}
        return f"The total of invoice {number} is 330.00 [1]."

    monkeypatch.setattr("app.services.conversation.chat.answer_with_llm", fake_answer)
    response = client.post("/ask", json={"question": f"What is the total of invoice {number}?",
                                         "mode": "keyword"})
    assert response.status_code == 200, response.text
    body = response.json()
    try:
        assert "330.00" in body["answer"]
        assert document_id in seen["documents"]
        assert body["sources"] and body["sources"][0]["cited"]
    finally:
        client.delete(f"/conversations/{body['conversation_id']}")
