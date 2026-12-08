import re

import pytest

from app.ingestion.processor import process_file

pytestmark = pytest.mark.ocr


def _flat(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _ocr(path):
    document = process_file(str(path))
    assert document.get("status") != "empty", "OCR found no text"
    return document


def test_clean_png_is_read(first_of):
    path, label = first_of("png", "clean")
    document = _ocr(path)
    text = _flat(document["text"])
    expected = label["expected"]

    assert _flat(expected["invoice_number"]) in text
    assert _flat(expected["customer_name"]) in text
    assert _flat(f"{expected['total']:,.2f}".replace(",", "")) in text.replace(",", "") \
        or _flat(f"{expected['total']:.2f}".replace(".", ",")) in text
    assert document["pages"][0]["metadata"].get("ocr_engine")


def test_light_scan_jpg_is_read(first_of):
    path, label = first_of("jpg", "scan")
    text = _flat(_ocr(path)["text"])
    assert _flat(label["expected"]["supplier_name"]) in text


def test_heavy_scan_still_gives_most_text(first_of):
    path, label = first_of("jpg", "heavy_scan")
    text = _flat(_ocr(path)["text"])
    expected = label["expected"]
    found = [value for value in (expected["supplier_name"], expected["customer_name"],
                                 *[item["description"] for item in expected["line_items"]])
             if _flat(value) in text]
    assert len(found) >= 2, f"only {found} recognized"


def test_scanned_pdf_falls_back_to_ocr(first_of):
    path, label = first_of("pdf", "scanned")
    document = _ocr(path)
    assert _flat(label["expected"]["customer_name"]) in _flat(document["text"])


def test_tiff_is_read(first_of):
    path, label = first_of("tiff")
    assert _flat(label["expected"]["supplier_name"]) in _flat(_ocr(path)["text"])


def test_blank_page_is_reported_empty(dataset_file):
    document = process_file(str(dataset_file("evaltest_broken_blank_page.png")))
    assert document["status"] == "empty"
    assert "No usable" in document["metadata"]["warning"]


def _engine_with(primary, fallback):
    from app.ingestion.loaders.ocr.ocr import OCREngine
    engine = OCREngine("paddleocr", fallback_name="indra")
    engine._recognize_processed = primary
    engine.fallback._recognize_processed = fallback
    return engine


def test_ocr_fallback_on_main_engine_failure():
    import numpy as np

    def broken(image):
        raise RuntimeError("paddle crashed")

    engine = _engine_with(broken, lambda image: [{"string": "INVOICE", "bbox": [1, 1, 50, 10], "score": 0.9}])
    result = engine.recognize_array(np.full((100, 200, 3), 255, np.uint8), name="page")
    assert result["engine"] == "indra"
    assert "paddle crashed" in result["fallback_reason"]
    assert result["text"][0]["string"] == "INVOICE"


def test_ocr_fallback_when_main_engine_finds_nothing():
    import numpy as np

    engine = _engine_with(lambda image: [], lambda image: [{"string": "TOTAL 5", "bbox": [1, 1, 50, 10], "score": 0.8}])
    result = engine.recognize_array(np.full((100, 200, 3), 255, np.uint8), name="page")
    assert result["engine"] == "indra" and result["fallback_reason"] == "main engine found no text"


def test_blank_page_stays_empty_with_fallback():
    import numpy as np

    engine = _engine_with(lambda image: [], lambda image: [])
    result = engine.recognize_array(np.full((100, 200, 3), 255, np.uint8), name="page")
    assert result["text"] == [] and result["engine"] == "paddleocr" and result["fallback_reason"] is None


def test_main_engine_result_is_kept_when_it_works():
    import numpy as np

    def fallback(image):
        raise AssertionError("fallback must not run")

    engine = _engine_with(lambda image: [{"string": "OK", "bbox": [1, 1, 5, 5], "score": 1.0}], fallback)
    result = engine.recognize_array(np.full((100, 200, 3), 255, np.uint8), name="page")
    assert result["engine"] == "paddleocr" and result["fallback_reason"] is None


def test_no_fallback_configured_raises():
    import numpy as np
    from app.ingestion.loaders.ocr.ocr import OCREngine

    engine = OCREngine("paddleocr", fallback_name="")
    def broken(image):
        raise RuntimeError("paddle crashed")
    engine._recognize_processed = broken
    with pytest.raises(RuntimeError, match="paddle crashed"):
        engine.recognize_array(np.full((100, 200, 3), 255, np.uint8), name="page")


@pytest.mark.parametrize("raw, fixed", [
    ("৩,800", "৩,৪০০"),
    ("১০8৭", "১০৪৭"),
    ("৮৫o", "৮৫০"),
    ("৳ ১২,১২৭.৫O", "৳ ১২,১২৭.৫০"),
    ("INV-2041", "INV-2041"),
    ("Total 800.00", "Total 800.00"),
    ("চাল ৫০ কেজি, 8 kg", "চাল ৫০ কেজি, 8 kg"),
])
def test_bangla_digit_lookalikes(raw, fixed):
    from app.ingestion.loaders.ocr.ocr import fix_bangla_digits
    assert fix_bangla_digits(raw) == fixed


@pytest.mark.parametrize("raw, fixed", [
    ("৬ ৪০০", "৬,৪০০"),
    ("১১৫৫০ ০০", "১১৫৫০.০০"),
    ("৫৭৭ ৫০", "৫৭৭.৫০"),
    ("ট ১২ ১২৭ ৫০", "ট ১২,১২৭.৫০"),
    ("১২ ৩৪ ৫৬৭", "১২,৩৪,৫৬৭"),
    ("তারিখ: ১৫ /০৩ ২০২৬", "তারিখ: ১৫ /০৩ ২০২৬"),
    ("৫ কেজি", "৫ কেজি"),
    ("INV 2041 00", "INV 2041 00"),
])
def test_split_bangla_numbers_are_joined(raw, fixed):
    from app.ingestion.loaders.ocr.ocr import fix_bangla_digits
    assert fix_bangla_digits(raw) == fixed


@pytest.mark.parametrize("indra, easy, merged", [
    ("করিম এন্টারপ্রাইজ", "করিম এন্টাবপ্রাইজ", "করিম এন্টারপ্রাইজ"),
    ("সয়াবিন তেল ৫ লিটার", "সয়াবিন তেল ৫ লিটাব", "সয়াবিন তেল ৫ লিটার"),
    ("৩,8০০", "৩,৪০০", "৩,৪০০"),
    ("চালান নং: ১০8৭", "চালান নং: ১০৪৭", "চালান নং: ১০৪৭"),
    ("উপমোট: 3,400.00", "উপমোট: ১১,৫৫০.০০ ৳", "উপমোট: ১১,৫৫০.০০ ৳"),
])
def test_hybrid_line_merge(indra, easy, merged):
    from app.ingestion.loaders.ocr.ocr import merge_line_readings
    assert merge_line_readings(indra, easy) == merged


def test_hybrid_keeps_indra_punctuation_when_digits_agree():
    from app.ingestion.loaders.ocr.ocr import merge_line_readings
    assert merge_line_readings("তারিখ: ১৫/০৩/২০২৬", "তারিখ: ১৫ /০৩ ২০২৬") == "তারিখ: ১৫/০৩/২০২৬"
    assert merge_line_readings("তারিখ: ১৫/০8/২০২৬", "তারিখ: ১৫ /০৩ ২০২৬") == "তারিখ: ১৫ /০৩ ২০২৬"


@pytest.mark.parametrize("text, low, high", [
    ("রহমান ট্রেডার্স চালান নং ১০৪৭", 1.0, 1.0),
    ("Invoice No: INV-2041 Total 220.00", 0.0, 0.0),
    ("চালান / INVOICE", 0.3, 0.6),
    ("", 0.0, 0.0),
])
def test_bangla_share(text, low, high):
    from app.ingestion.loaders.ocr.ocr import bangla_share
    assert low <= bangla_share(text) <= high


def _routed_engine(monkeypatch, probe_text, bangla_items=None, bangla_error=None):
    import numpy as np
    from types import SimpleNamespace
    from app.ingestion.loaders.ocr.ocr import OCREngine

    monkeypatch.setenv("OCR_BANGLA_ENGINE", "indra")
    monkeypatch.setenv("OCR_BANGLA_MIN_SHARE", "0.3")
    engine = OCREngine("paddleocr", fallback_name="")
    engine._probe_lines = lambda image: [SimpleNamespace(text=probe_text)]

    def bangla(image):
        if bangla_error:
            raise bangla_error
        return bangla_items
    engine.bangla._dispatch = lambda: bangla
    engine._recognize_processed = lambda image: [{"string": "PADDLE TEXT", "bbox": [1, 1, 9, 9], "score": 0.9}]
    return engine, np.full((60, 120, 3), 255, np.uint8)


def test_bangla_page_goes_to_the_bangla_engine(monkeypatch):
    engine, page = _routed_engine(monkeypatch, "রহমান ট্রেডার্স চালান",
                                  [{"string": "রহমান ট্রেডার্স", "bbox": [1, 1, 9, 9], "score": 0.9}])
    result = engine.recognize_array(page, name="bn")
    assert result["engine"] == "indra" and result["script"]["routed_to"] == "indra"
    assert result["text"][0]["string"] == "রহমান ট্রেডার্স"


def test_english_page_stays_on_the_main_engine(monkeypatch):
    engine, page = _routed_engine(monkeypatch, "Invoice No INV-2041 Total 220.00")
    result = engine.recognize_array(page, name="en")
    assert result["engine"] == "paddleocr" and "routed_to" not in result["script"]
    assert result["script"]["bangla_share"] == 0.0


def test_bangla_engine_failure_falls_back_to_the_main_engine(monkeypatch):
    engine, page = _routed_engine(monkeypatch, "রহমান ট্রেডার্স", bangla_error=RuntimeError("easyocr crashed"))
    result = engine.recognize_array(page, name="bn")
    assert result["engine"] == "paddleocr" and "easyocr crashed" in result["script"]["routing_error"]


def test_routing_off_without_setting(monkeypatch):
    from app.ingestion.loaders.ocr.ocr import OCREngine
    monkeypatch.setenv("OCR_BANGLA_ENGINE", "")
    assert OCREngine("paddleocr", fallback_name="").bangla is None
