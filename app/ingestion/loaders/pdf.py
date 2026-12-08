import logging
import os
from pathlib import Path

import fitz
import logfire
import numpy as np


logger = logging.getLogger(__name__)

OCR_DPI = int(os.getenv("OCR_PDF_DPI", "200"))
MIN_TEXT_CHARS = int(os.getenv("PDF_MIN_TEXT_CHARS", "25"))


def _text_lines(page: "fitz.Page") -> list[dict]:
    items = []
    data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)

    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue

        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            text = " ".join(text.split())

            if text:
                items.append({
                    "text": text,
                    "confidence": 1.0,
                    "bbox": [round(value, 1) for value in line["bbox"]],
                })

    return items


def _render(page: "fitz.Page") -> np.ndarray:
    zoom = OCR_DPI / 72.0
    pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    rgb = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )
    return np.ascontiguousarray(rgb[:, :, ::-1])


def parse_pdf(file_path: str) -> dict:
    with logfire.span("PDF Parsing", filename=str(file_path)):
        path = Path(file_path)

        try:
            pages = []
            ocr_pages = []

            with fitz.open(path) as document:
                from app.security import MAX_DOCUMENT_PAGES

                if document.page_count > MAX_DOCUMENT_PAGES:
                    raise ValueError(f"The PDF has {document.page_count} pages; "
                                     f"at most {MAX_DOCUMENT_PAGES} are processed.")
                for index, page in enumerate(document, start=1):
                    items = _text_lines(page)
                    char_count = sum(len(item["text"]) for item in items)

                    if char_count >= MIN_TEXT_CHARS:
                        pages.append({
                            "page_number": index,
                            "source": "pdf_text",
                            "units": "pt",
                            "width": page.rect.width,
                            "height": page.rect.height,
                            "items": items,
                        })
                        continue

                    from app.ingestion.loaders.image import ocr_page

                    ocr_pages.append(index)
                    page_data = ocr_page(
                        _render(page),
                        page_number=index,
                        name=f"{path.stem}_p{index}",
                    )
                    page_data["units"] = "px"
                    pages.append(page_data)

            if ocr_pages:
                logfire.info(f"OCR fallback used for pages {ocr_pages}")

            logfire.info(f"Parsed {len(pages)} PDF pages from {path.name}")

            return {
                "filename": path.name,
                "page_count": len(pages),
                "pages": pages,
                "metadata": {"ocr_pages": ocr_pages},
            }

        except Exception as e:
            logger.exception("PDF parsing failed: %s", e)
            logfire.error(f"PDF Parse Failed for {file_path}: {e}")
            raise
