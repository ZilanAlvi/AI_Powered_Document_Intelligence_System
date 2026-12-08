from pathlib import Path

import pytest

import app.security as security
from app.apis.rate_limit import RateLimiter, RateLimitMiddleware
from app.security import UnsafeFileError, check_upload_content, public_error


@pytest.mark.parametrize("name", ["evaltest_inv001_clean.png", "evaltest_inv011_scan.jpg", "evaltest_inv020_scan.tiff",
                                  "evaltest_inv022_text_layer.pdf", "evaltest_inv033_spreadsheet.xlsx",
                                  "evaltest_inv038_spreadsheet.csv", "evaltest_not_an_invoice_letter.txt"])
def test_genuine_files_pass(dataset_file, name):
    path = dataset_file(name)
    check_upload_content(path, path.suffix.lower())


def test_png_renamed_to_pdf_is_refused(dataset_file, tmp_path):
    fake = tmp_path / "invoice.pdf"
    fake.write_bytes(dataset_file("evaltest_inv001_clean.png").read_bytes())
    with pytest.raises(UnsafeFileError, match="not a .pdf"):
        check_upload_content(fake, ".pdf")


def test_executable_renamed_to_jpg_is_refused(tmp_path):
    fake = tmp_path / "photo.jpg"
    fake.write_bytes(b"MZ\x90\x00" + b"\x00" * 100)
    with pytest.raises(UnsafeFileError):
        check_upload_content(fake, ".jpg")


def test_binary_data_in_a_text_file_is_refused(tmp_path):
    fake = tmp_path / "data.csv"
    fake.write_bytes(b"a,b\n1,2\n\x00\x01\x02")
    with pytest.raises(UnsafeFileError, match="binary"):
        check_upload_content(fake, ".csv")


def test_too_many_pdf_pages(monkeypatch, tmp_path):
    import fitz
    document = fitz.open()
    for _ in range(3):
        document.new_page()
    path = tmp_path / "long.pdf"
    document.save(path)
    monkeypatch.setattr(security, "MAX_DOCUMENT_PAGES", 2)
    with pytest.raises(UnsafeFileError, match="3 pages"):
        check_upload_content(path, ".pdf")


def test_too_many_pixels(monkeypatch, dataset_file):
    path = dataset_file("evaltest_inv001_clean.png")
    monkeypatch.setattr(security, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(UnsafeFileError, match="megapixels"):
        check_upload_content(path, ".png")


def test_pipeline_refuses_an_oversized_image(monkeypatch, dataset_file):
    from app.reporting.report import process_document
    monkeypatch.setattr(security, "MAX_IMAGE_PIXELS", 1000)
    report = process_document(dataset_file("evaltest_inv001_clean.png"))
    assert report["status"] == "ERROR" and "megapixels" in report["error"]


@pytest.mark.parametrize("raw, shown", [
    (r"ValueError: Could not load image: E:\project\app\uploads\ab12\scan.jpg", "ValueError: Could not load image: scan.jpg"),
    ("FileNotFoundError: /srv/app/uploads/1f/x.pdf missing", "FileNotFoundError: x.pdf missing"),
    ("Total 1/2, date 15/03/2026", "Total 1/2, date 15/03/2026"),
    (None, None),
])
def test_public_error_hides_server_paths(raw, shown):
    assert public_error(raw) == shown


def test_error_report_has_no_paths(tmp_path):
    from app.reporting.report import build_error_report
    report = build_error_report(Path("x.png"), ValueError(f"Could not load image: {tmp_path / 'secret' / 'x.png'}"), {})
    assert str(tmp_path) not in report["error"] and report["error"].endswith("x.png")


def test_limiter_sliding_window():
    limiter = RateLimiter(rules=[("ask", lambda m, p: p == "/ask", 2)], trust_proxy=False)
    assert limiter.check("1.1.1.1", "POST", "/ask", now=0) is None
    assert limiter.check("1.1.1.1", "POST", "/ask", now=1) is None
    group, limit, wait = limiter.check("1.1.1.1", "POST", "/ask", now=2)
    assert (group, limit) == ("ask", 2) and 57 < wait <= 58
    assert limiter.check("2.2.2.2", "POST", "/ask", now=2) is None
    assert limiter.check("1.1.1.1", "GET", "/documents", now=2) is None
    assert limiter.check("1.1.1.1", "POST", "/ask", now=61) is None


def test_zero_means_unlimited():
    limiter = RateLimiter(rules=[("ask", lambda m, p: True, 0)], trust_proxy=False)
    assert all(limiter.check("c", "POST", "/ask", now=i) is None for i in range(100))


def test_middleware_answers_429_with_retry_after():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware,
                       limiter=RateLimiter(rules=[("ask", lambda m, p: p == "/ask", 1)], trust_proxy=False))

    @app.post("/ask")
    def ask():
        return {"ok": True}

    client = TestClient(app)
    assert client.post("/ask").status_code == 200
    blocked = client.post("/ask")
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1 and "per minute" in blocked.json()["detail"]


def test_forwarded_for_only_when_trusted():
    from types import SimpleNamespace
    request = SimpleNamespace(headers={"x-forwarded-for": "9.9.9.9, 10.0.0.1"}, client=SimpleNamespace(host="127.0.0.1"))
    assert RateLimiter(rules=[], trust_proxy=False).client_of(request) == "127.0.0.1"
    assert RateLimiter(rules=[], trust_proxy=True).client_of(request) == "9.9.9.9"


@pytest.mark.db
def test_uploaded_html_is_never_served_inline(client):
    html = b"<html><script>alert(document.cookie)</script>evaltest</html>"
    outcome = client.post("/documents", files=[("files", ("evaltest_xss.html", html))]).json()["documents"][0]
    response = client.get(f"/documents/{outcome['document_id']}/file")
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["content-type"] == "application/octet-stream"
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.db
def test_pdf_is_still_previewed_inline(client, first_of, tmp_path):
    from app.evaluation.tests.conftest import unique_copy
    path = unique_copy(first_of("pdf", "text_layer")[0], tmp_path, "inline")
    with open(path, "rb") as handle:
        outcome = client.post("/documents", files=[("files", (path.name, handle))]).json()["documents"][0]
    response = client.get(f"/documents/{outcome['document_id']}/file")
    assert response.headers["content-disposition"].startswith("inline")
    assert response.headers["content-type"] == "application/pdf"


@pytest.mark.db
def test_mismatched_upload_is_rejected(client, dataset_file):
    png = dataset_file("evaltest_inv001_clean.png").read_bytes()
    response = client.post("/documents", files=[("files", ("evaltest_fake.pdf", png))])
    assert response.status_code == 400
    assert "not a .pdf" in response.json()["documents"][0]["error"]
