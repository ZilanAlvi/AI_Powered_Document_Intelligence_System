from pathlib import Path

import pytest

from app.ingestion.processor import LOADERS, identify_file, process_directory, process_file


@pytest.mark.parametrize("name, expected", [
    ("a.pdf", ".pdf"), ("A.PDF", ".pdf"), ("scan.JPeg", ".jpeg"), ("x.tiff", ".tiff"),
    ("sheet.xlsx", ".xlsx"), ("data.csv", ".csv"), ("note.txt", ".txt"),
])
def test_identify_supported_files(name, expected):
    assert identify_file(name) == expected


@pytest.mark.parametrize("name", ["malware.exe", "archive.zip", "no_extension", "photo.heic"])
def test_identify_rejects_unsupported_files(name):
    with pytest.raises(ValueError, match="Unsupported file format"):
        identify_file(name)


def test_every_loader_target_is_importable():
    from app.ingestion.processor import get_loader
    for extension in (".pdf", ".csv", ".xlsx", ".png", ".txt", ".tif"):
        assert callable(get_loader(extension))
    assert set(LOADERS) >= {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".csv"}


def test_text_layer_pdf_is_read_without_ocr(first_of):
    path, label = first_of("pdf", "text_layer")
    document = process_file(str(path))

    expected = label["expected"]
    assert document["file_type"] == "pdf"
    assert len(document["pages"]) == 1
    assert expected["invoice_number"] in document["text"]
    assert expected["customer_name"] in document["text"]
    assert expected["supplier_name"] in document["text"]
    assert document["metadata"]["timing"]["load_seconds"] >= 0
    assert document.get("status") != "empty"


def test_plain_text_file(dataset_file):
    document = process_file(str(dataset_file("evaltest_not_an_invoice_letter.txt")))
    assert "Dear Ms. Carter" in document["text"]


def test_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        process_file("does/not/exist.pdf")


def test_directory_instead_of_file_raises(tmp_path):
    folder = tmp_path / "folder.pdf"
    folder.mkdir()
    with pytest.raises(ValueError, match="Expected a file"):
        process_file(str(folder))


def test_unrepairable_pdf_fails_cleanly(dataset_file):
    with pytest.raises(Exception, match="Failed to open"):
        process_file(str(dataset_file("evaltest_broken_garbage.pdf")))


def test_truncated_pdf_is_partly_recovered(dataset_file):
    document = process_file(str(dataset_file("evaltest_broken_truncated.pdf")))
    assert "Invoice No" in document["text"]
    assert "Total" not in document["text"]


def test_corrupt_image_fails_cleanly(dataset_file):
    with pytest.raises(Exception):
        process_file(str(dataset_file("evaltest_broken_corrupt.jpg")))


def test_directory_processing_skips_broken_and_unsupported(tmp_path, first_of, dataset_file):
    good, _ = first_of("csv")
    for source in (good, dataset_file("evaltest_broken_garbage.pdf"),
                   dataset_file("evaltest_broken_unsupported.xyz")):
        (tmp_path / source.name).write_bytes(source.read_bytes())

    documents = process_directory(str(tmp_path))

    assert [document["filename"] for document in documents] == [good.name]


def test_directory_processing_rejects_a_file_path(tmp_path):
    with pytest.raises(NotADirectoryError):
        process_directory(str(tmp_path / "missing"))


def test_normalized_document_shape(first_of):
    path, _ = first_of("pdf", "text_layer")
    document = process_file(str(path))
    for key in ("document_id", "filename", "file_type", "text", "pages", "tables", "sheets", "metadata"):
        assert key in document, key
    assert Path(document["filename"]).name == path.name
