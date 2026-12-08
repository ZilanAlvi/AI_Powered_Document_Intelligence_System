import logging
from pathlib import Path

import logfire
import numpy as np

from app.ingestion.loaders.ocr.ocr import get_ocr_engine


logger = logging.getLogger(__name__)


def ocr_page(image: np.ndarray, page_number: int, name: str) -> dict:
    result = get_ocr_engine().recognize_array(image, name=name)

    items = [
        {
            "text": item["string"],
            "confidence": item["score"],
            "bbox": item["bbox"],
        }
        for item in result["text"]
    ]

    height, width = image.shape[:2]

    return {
        "page_number": page_number,
        "source": "ocr",
        "width": width,
        "height": height,
        "items": items,
        "metadata": {
            "ocr_engine": result["engine"],
            "ocr_script": result.get("script") or None,
            "ocr_fallback_reason": result.get("fallback_reason"),
            "preprocessing": result["preprocessing"],
            "timing": result["timing"],
        },
    }


def parse_image(file_path: str) -> dict:
    with logfire.span("Image OCR Parsing", filename=str(file_path)):
        path = Path(file_path)

        if not path.exists():
            raise FileNotFoundError(file_path)

        try:
            engine = get_ocr_engine()
            image = engine.preprocessor.load_image(path)
            page = ocr_page(image, page_number=1, name=path.stem)

            logfire.info(f"Extracted {len(page['items'])} text regions")

            return {
                "filename": path.name,
                "page_count": 1,
                "pages": [page],
            }

        except Exception as e:
            logger.exception("Image OCR failed: %s", e)
            logfire.error(f"Image OCR Failed: {e}")
            raise
