"""
Bangla invoice photo test: can the OCR (and the whole pipeline) read a
Bangladeshi invoice written in Bangla script with Bangla digits?

    python -m app.evaluation.bangla_ocr_test            # OCR only
    python -m app.evaluation.bangla_ocr_test --extract  # + Gemini extraction per engine (2 calls)

1. Renders an invoice (Bangla labels, names, items, amounts in Bangla
   digits) with real text shaping (PyMuPDF / HarfBuzz, Nirmala UI font),
   then turns it into a phone photo: perspective tilt on a desk, uneven
   light and a shadow, sensor noise, slight blur, JPEG compression.
2. Runs each OCR engine on the photo through the production preprocessing
   and measures character accuracy of the Bangla text and which key values
   were read.
3. (--extract) Runs the Gemini extraction on each engine's text and checks
   the extracted fields against the truth.

Files: app/evaluation/dataset/bangla/ (the clean render, the photo, truth.json);
report: app/evaluation/reports/bangla_ocr.md.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
import warnings
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np

from app.evaluation.common import REPORTS_DIR

warnings.filterwarnings("ignore")

OUT_DIR = Path(__file__).resolve().parent / "dataset" / "bangla"
FONT_DIR = "C:/Windows/Fonts"
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def bn(number: str) -> str:
    return number.translate(str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯"))


ITEMS = [
    ("চাল (মিনিকেট) ৫০ কেজি", "২ বস্তা", "৩,২০০", "৬,৪০০", 6400),
    ("সয়াবিন তেল ৫ লিটার", "৪", "৮৫০", "৩,৪০০", 3400),
    ("চিনি ১ কেজি", "১০", "১২০", "১,২০০", 1200),
    ("মসুর ডাল", "৫ কেজি", "১১০", "৫৫০", 550),
]

TRUTH = {
    "supplier_name": "রহমান ট্রেডার্স",
    "customer_name": "করিম এন্টারপ্রাইজ",
    "invoice_number": "১০৪৭",
    "invoice_date": "১৫/০৩/২০২৬",
    "invoice_date_iso": "2026-03-15",
    "subtotal": 11550.0,
    "tax": 577.5,
    "tax_rate": 5.0,
    "total": 12127.5,
    "currency": "BDT",
    "line_items": [{"description": d, "amount": a} for d, _, _, _, a in ITEMS],
}

LINES = [
    "রহমান ট্রেডার্স", "১২৩ মতিঝিল বাণিজ্যিক এলাকা, ঢাকা-১০০০", "মোবাইল: ০১৭১১-২৩৪৫৬৭",
    "চালান", "চালান নং: ১০৪৭", "তারিখ: ১৫/০৩/২০২৬",
    "ক্রেতা: করিম এন্টারপ্রাইজ", "ঠিকানা: আগ্রাবাদ, চট্টগ্রাম",
    "ক্রমিক", "পণ্যের বিবরণ", "পরিমাণ", "দর (৳)", "মোট (৳)",
    *[part for number, (d, q, p, a, _) in enumerate(ITEMS, start=1) for part in (bn(str(number)), d, q, p, a)],
    "উপমোট:", "১১,৫৫০.০০", "ভ্যাট (৫%):", "৫৭৭.৫০", "সর্বমোট:", "৳ ১২,১২৭.৫০",
    "কথায়: বারো হাজার একশত সাতাশ টাকা পঞ্চাশ পয়সা মাত্র", "ধন্যবাদ, আবার আসবেন", "স্বাক্ষর ও সিল",
]

KEY_VALUES = {
    "supplier": "রহমান ট্রেডার্স", "customer": "করিম এন্টারপ্রাইজ", "invoice no": "১০৪৭",
    "date": "১৫/০৩/২০২৬", **{f"item {n}": d for n, (d, *_rest) in enumerate(ITEMS, start=1)},
    "subtotal": "১১,৫৫০.০০", "vat": "৫৭৭.৫০", "total": "১২,১২৭.৫০",
}


def render_clean() -> np.ndarray:
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    archive = fitz.Archive(FONT_DIR)
    css = "@font-face {font-family: bn; src: url(Nirmala.ttc);} * {font-family: bn; margin: 0;}"

    def text(x0, y0, x1, y1, value, size=12, align="left", bold=False):
        weight = "bold" if bold else "normal"
        page.insert_htmlbox(fitz.Rect(x0, y0, x1, y1),
                            f"<p style='font-size:{size}px; text-align:{align}; font-weight:{weight}'>{value}</p>",
                            css=css, archive=archive)

    text(45, 40, 550, 70, "রহমান ট্রেডার্স", 22, "center", True)
    text(45, 72, 550, 90, "১২৩ মতিঝিল বাণিজ্যিক এলাকা, ঢাকা-১০০০", 12, "center")
    text(45, 90, 550, 108, "মোবাইল: ০১৭১১-২৩৪৫৬৭", 12, "center")
    page.draw_line((45, 116), (550, 116), width=1.2)
    text(45, 124, 550, 148, "চালান", 18, "center", True)

    text(55, 158, 330, 176, "চালান নং: ১০৪৭", 12)
    text(330, 158, 545, 176, "তারিখ: ১৫/০৩/২০২৬", 12, "right")
    text(55, 178, 330, 196, "ক্রেতা: করিম এন্টারপ্রাইজ", 12)
    text(300, 178, 545, 196, "ঠিকানা: আগ্রাবাদ, চট্টগ্রাম", 12, "right")

    xs = [50, 95, 300, 375, 455, 545]
    top, header_h, row_h = 210, 24, 26
    rows = len(ITEMS)
    bottom = top + header_h + rows * row_h
    page.draw_rect(fitz.Rect(xs[0], top, xs[-1], top + header_h), color=None, fill=(0.91, 0.91, 0.91))
    for x in xs:
        page.draw_line((x, top), (x, bottom), width=0.8)
    for y in [top, top + header_h] + [top + header_h + (i + 1) * row_h for i in range(rows)]:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.8)
    for (x0, x1), title in zip(zip(xs, xs[1:]), ["ক্রমিক", "পণ্যের বিবরণ", "পরিমাণ", "দর (৳)", "মোট (৳)"]):
        text(x0 + 3, top + 5, x1 - 3, top + header_h, title, 11, "center", True)
    for n, (description, quantity, price, amount, _) in enumerate(ITEMS):
        y = top + header_h + n * row_h + 6
        text(xs[0] + 3, y, xs[1] - 3, y + 18, bn(str(n + 1)), 12, "center")
        text(xs[1] + 5, y, xs[2] - 3, y + 18, description, 12)
        text(xs[2] + 3, y, xs[3] - 3, y + 18, quantity, 12, "center")
        text(xs[3] + 3, y, xs[4] - 6, y + 18, price, 12, "right")
        text(xs[4] + 3, y, xs[5] - 6, y + 18, amount, 12, "right")

    y = bottom + 14
    for label, value, bold in (("উপমোট:", "১১,৫৫০.০০", False), ("ভ্যাট (৫%):", "৫৭৭.৫০", False),
                               ("সর্বমোট:", "৳ ১২,১২৭.৫০", True)):
        text(330, y, 440, y + 18, label, 12, "left", bold)
        text(440, y, 539, y + 18, value, 12, "right", bold)
        y += 22
    page.draw_line((330, y - 26), (545, y - 26), width=0.6)

    text(50, y + 14, 550, y + 34, "কথায়: বারো হাজার একশত সাতাশ টাকা পঞ্চাশ পয়সা মাত্র", 12)
    text(45, y + 70, 550, y + 90, "ধন্যবাদ, আবার আসবেন", 12, "center")
    text(380, y + 130, 545, y + 150, "স্বাক্ষর ও সিল", 11, "center")
    page.draw_line((395, y + 128), (530, y + 128), width=0.6)

    pixmap = page.get_pixmap(dpi=150)
    image = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)
    return cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2BGR)


def as_photo(clean: np.ndarray, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    h, w = clean.shape[:2]
    canvas_w, canvas_h = int(w * 1.25), int(h * 1.18)
    desk = np.full((canvas_h, canvas_w, 3), (92, 112, 135), np.uint8)
    desk = cv2.add(desk, rng.normal(0, 6, desk.shape).astype(np.int16).clip(0, 255).astype(np.uint8))

    source = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    target = np.float32([[canvas_w * 0.13, canvas_h * 0.07], [canvas_w * 0.90, canvas_h * 0.04],
                         [canvas_w * 0.94, canvas_h * 0.95], [canvas_w * 0.07, canvas_h * 0.92]])
    matrix = cv2.getPerspectiveTransform(source, target)
    paper = cv2.warpPerspective(clean, matrix, (canvas_w, canvas_h), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), matrix, (canvas_w, canvas_h))
    photo = np.where(mask[..., None] > 0, paper, desk)

    yy, xx = np.mgrid[0:canvas_h, 0:canvas_w].astype(np.float32)
    light = 1.05 - 0.25 * (xx / canvas_w) * (yy / canvas_h)
    shadow = 1 - 0.28 * np.exp(-(((xx - canvas_w * 0.78) / (canvas_w * 0.22)) ** 2
                                 + ((yy - canvas_h * 0.75) / (canvas_h * 0.18)) ** 2))
    photo = (photo.astype(np.float32) * (light * shadow)[..., None]).clip(0, 255)
    photo = cv2.GaussianBlur(photo, (0, 0), 0.8)
    photo = (photo + rng.normal(0, 6, photo.shape)).clip(0, 255).astype(np.uint8)
    ok, encoded = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, 72])
    return cv2.imdecode(encoded, cv2.IMREAD_COLOR)


def squash(text: str) -> str:
    return re.sub(r"[\s,.:;।\-–—/()|৳%*]+", "", text.translate(BN_DIGITS))


def char_accuracy(ocr_text: str) -> float:
    ocr = squash(ocr_text)
    total = matched = 0
    for line in LINES:
        target = squash(line)
        if not target:
            continue
        total += len(target)
        block = SequenceMatcher(None, ocr, target, autojunk=False).find_longest_match(0, len(ocr), 0, len(target))
        window = ocr[max(0, block.a - block.b): max(0, block.a - block.b) + len(target) + 5]
        matched += sum(b.size for b in SequenceMatcher(None, window, target, autojunk=False).get_matching_blocks())
    return matched / total if total else 0.0


def key_values_found(ocr_text: str) -> dict:
    ocr = squash(ocr_text)
    return {name: squash(value) in ocr for name, value in KEY_VALUES.items()}


def check_extraction(invoice: dict) -> dict:
    from app.evaluation.metrics.comparison import field_correct

    def same_text(a, b):
        return bool(a) and squash(str(a)) == squash(b)

    checks = {
        "supplier": same_text(invoice.get("supplier_name"), TRUTH["supplier_name"]),
        "customer": same_text(invoice.get("customer_name"), TRUTH["customer_name"]),
        "invoice number": bool(invoice.get("invoice_number")) and squash(str(invoice["invoice_number"])) == "1047",
        "date": field_correct("invoice_date", str(invoice.get("invoice_date") or "").translate(BN_DIGITS) or None,
                              "15/03/2026", TRUTH["invoice_date_iso"]),
    }
    for field in ("subtotal", "tax", "tax_rate", "total"):
        checks[field] = field_correct(field, invoice.get(field), TRUTH[field])
    checks["currency"] = (invoice.get("currency") or "").upper() == "BDT"
    items = invoice.get("line_items") or []
    checks["line items (count)"] = len(items) == len(ITEMS)
    checks["line amounts"] = sorted(float(i.get("amount") or 0) for i in items) == sorted(a for *_x, a in ITEMS)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--extract", action="store_true", help="also run the Gemini extraction (1 call per engine)")
    args = parser.parse_args()
    logging.disable(logging.WARNING)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    clean = render_clean()
    photo = as_photo(clean)
    cv2.imwrite(str(OUT_DIR / "bangla_invoice_clean.png"), clean)
    cv2.imwrite(str(OUT_DIR / "bangla_invoice_photo.jpg"), photo)
    (OUT_DIR / "truth.json").write_text(json.dumps({"truth": TRUTH, "lines": LINES}, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    print(f"Wrote {OUT_DIR / 'bangla_invoice_photo.jpg'}")

    from app.ingestion.loaders.ocr.ocr import OCREngine

    results = {}
    for engine_name in ("paddleocr", "indra", "easyocr", "indra_easyocr"):
        engine = OCREngine(engine_name, use_fallback=False)
        engine.recognize_array(photo, name="warm-up")
        for label, image in (("photo", photo), ("clean", clean)):
            started = time.perf_counter()
            result = engine.recognize_array(image, name=f"bangla_{label}")
            seconds = time.perf_counter() - started
            text = "\n".join(item["string"] for item in result["text"])
            found = key_values_found(text)
            results[f"{engine_name} / {label}"] = {
                "engine": engine_name, "image": label, "seconds": round(seconds, 2),
                "char_accuracy": round(char_accuracy(text), 3),
                "key_values": found, "key_values_found": sum(found.values()),
                "text": text,
            }
            print(f"{engine_name:9} {label:5}: {seconds:5.2f}s · Bangla character accuracy "
                  f"{char_accuracy(text):6.1%} · key values {sum(found.values())}/{len(found)}")

    if args.extract:
        from app.extraction.extractor import extract_invoice
        from app.ingestion.normalizer import normalize_document

        for key in ("paddleocr / photo", "indra / photo", "easyocr / photo", "indra_easyocr / photo"):
            item = results[key]
            pages = [{"page_number": 1, "source": "ocr", "width": photo.shape[1], "height": photo.shape[0],
                      "items": [{"text": line, "confidence": None, "bbox": None} for line in item["text"].splitlines()],
                      "metadata": {"ocr_engine": item["engine"]}}]
            document = normalize_document({"pages": pages}, filename="bangla_invoice_photo.jpg", file_type="jpg")
            try:
                invoice = extract_invoice(document).model_dump(mode="python")
                item["extraction"] = check_extraction(invoice)
                item["extracted"] = {k: (str(v) if v is not None else None) for k, v in invoice.items()
                                     if k in ("invoice_number", "invoice_date", "supplier_name", "customer_name",
                                              "subtotal", "tax", "tax_rate", "total", "currency")}
            except Exception as exc:
                item["extraction_error"] = f"{type(exc).__name__}: {exc}"[:200]
            print(f"extraction from {key}: "
                  + (f"{sum(item['extraction'].values())}/{len(item['extraction'])} checks right"
                     if "extraction" in item else item["extraction_error"]))

    write_report(results)


def write_report(results: dict):
    md = ["# Bangla invoice photo: OCR test", "",
          "A Bangladeshi invoice in Bangla script with Bangla digits, photographed at an angle on a desk "
          "(uneven light, shadow, noise, blur, JPEG). Files: `app/evaluation/dataset/bangla/`.", "",
          "| Engine / image | Time | Bangla character accuracy | Key values read |", "|---|---|---|---|"]
    for key, item in results.items():
        md.append(f"| {key} | {item['seconds']}s | {item['char_accuracy']:.1%} | "
                  f"{item['key_values_found']}/{len(item['key_values'])} |")
    md += ["", "## Key values (photo)", "", "| Value | " + " | ".join(k for k in results if k.endswith("photo")) + " |",
           "|---|" + "---|" * sum(k.endswith("photo") for k in results)]
    for name in KEY_VALUES:
        md.append(f"| {name}: {KEY_VALUES[name]} | " + " | ".join(
            "yes" if results[k]["key_values"][name] else "**no**" for k in results if k.endswith("photo")) + " |")
    extractions = {k: v for k, v in results.items() if "extraction" in v}
    if extractions:
        md += ["", "## Gemini extraction from each engine's text (photo)", "",
               "| Check | " + " | ".join(extractions) + " |", "|---|" + "---|" * len(extractions)]
        for check in next(iter(extractions.values()))["extraction"]:
            md.append(f"| {check} | " + " | ".join("yes" if v["extraction"][check] else "**no**"
                                                   for v in extractions.values()) + " |")
    md += ["", "## OCR text of the photo", ""]
    for key, item in results.items():
        if key.endswith("photo"):
            md += [f"### {key}", "", "```", item["text"][:1500], "```", ""]
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "bangla_ocr.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (REPORTS_DIR / "bangla_ocr.json").write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str),
                                                 encoding="utf-8")
    print(f"Report: {REPORTS_DIR / 'bangla_ocr.md'}")


if __name__ == "__main__":
    main()
