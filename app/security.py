from __future__ import annotations

import os
import re
from pathlib import Path

MAX_DOCUMENT_PAGES = int(os.getenv("MAX_DOCUMENT_PAGES", "50"))
MAX_IMAGE_PIXELS = int(float(os.getenv("MAX_IMAGE_MEGAPIXELS", "60")) * 1_000_000)


class UnsafeFileError(ValueError):
    pass


_ZIP = (b"PK\x03\x04",)
SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".bmp": (b"BM",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".xlsx": _ZIP,
    ".docx": _ZIP,
    ".pptx": _ZIP,
    ".xls": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
}
TEXT_TYPES = {".csv", ".txt", ".html", ".htm"}


def check_upload_content(path: Path, extension: str):
    with open(path, "rb") as handle:
        head = handle.read(8192)

    if extension == ".webp":
        if not (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
            raise UnsafeFileError(f"The content is not a {extension} file.")
    elif extension in SIGNATURES:
        if not any(head.startswith(signature) for signature in SIGNATURES[extension]):
            raise UnsafeFileError(f"The content is not a {extension} file.")
    elif extension in TEXT_TYPES:
        if b"\x00" in head:
            raise UnsafeFileError(f"The content is binary, not a {extension} text file.")

    if extension == ".pdf":
        check_pdf_pages(path)
    if extension in {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}:
        check_image_size(path)


def check_pdf_pages(path: Path):
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    try:
        with fitz.open(path) as document:
            pages = document.page_count
    except Exception as exc:
        raise UnsafeFileError("The PDF cannot be opened.") from exc
    if pages > MAX_DOCUMENT_PAGES:
        raise UnsafeFileError(f"The PDF has {pages} pages; at most {MAX_DOCUMENT_PAGES} are accepted.")


def check_image_size(path: Path):
    from PIL import Image

    try:
        with Image.open(path) as image:
            width, height = image.size
            frames = getattr(image, "n_frames", 1)
    except Exception as exc:
        raise UnsafeFileError("The image cannot be read.") from exc
    if width * height > MAX_IMAGE_PIXELS:
        raise UnsafeFileError(f"The image is {width}x{height} pixels; at most "
                              f"{MAX_IMAGE_PIXELS // 1_000_000} megapixels are accepted.")
    if frames > MAX_DOCUMENT_PAGES:
        raise UnsafeFileError(f"The image has {frames} pages; at most {MAX_DOCUMENT_PAGES} are accepted.")


_ABSOLUTE_PATH = re.compile(
    r"""(?:[A-Za-z]:[\\/]|\\\\|(?<![\w.])/(?=[\w.-]+/))[^\s'"<>|:*?]*"""
)


def public_error(text: str | None) -> str | None:
    if not text:
        return text

    def name(match: re.Match) -> str:
        path = match.group(0).rstrip(".,;)")
        tail = match.group(0)[len(path):]
        return re.split(r"[\\/]", path)[-1] + tail

    return _ABSOLUTE_PATH.sub(name, text)
