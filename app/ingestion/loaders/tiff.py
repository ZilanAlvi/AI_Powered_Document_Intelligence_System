import logging
from pathlib import Path

import logfire
import numpy as np
from PIL import Image, ImageSequence

from app.ingestion.loaders.image import ocr_page


logger = logging.getLogger(__name__)


def parse_tiff(file_path: str) -> dict:
    with logfire.span("TIFF Parsing", filename=str(file_path)):
        path = Path(file_path)

        if not path.exists():
            raise FileNotFoundError(file_path)

        try:
            pages = []

            from app.security import check_image_size

            check_image_size(path)

            with Image.open(path) as tiff:
                for page_number, frame in enumerate(
                    ImageSequence.Iterator(tiff), start=1
                ):
                    rgb = np.asarray(frame.convert("RGB"))
                    bgr = np.ascontiguousarray(rgb[:, :, ::-1])

                    pages.append(
                        ocr_page(
                            bgr,
                            page_number=page_number,
                            name=f"{path.stem}_p{page_number}",
                        )
                    )

            logfire.info(f"Successfully processed {len(pages)} TIFF pages")

            return {
                "filename": path.name,
                "page_count": len(pages),
                "pages": pages,
            }

        except Exception as e:
            logger.exception("TIFF parsing failed: %s", e)
            logfire.error(f"TIFF Parsing Failed: {e}")
            raise
