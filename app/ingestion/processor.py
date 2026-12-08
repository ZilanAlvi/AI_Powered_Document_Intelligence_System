import importlib
import logging
import time
from pathlib import Path
from uuid import uuid4

from app.ingestion.normalizer import normalize_document


logger = logging.getLogger(__name__)


LOADERS = {
    ".pdf": "app.ingestion.loaders.pdf:parse_pdf",
    ".csv": "app.ingestion.loaders.csv:parse_csv",
    ".xlsx": "app.ingestion.loaders.excel:parse_excel",
    ".xls": "app.ingestion.loaders.excel:parse_excel",
    ".html": "app.ingestion.loaders.html:parse_html",
    ".htm": "app.ingestion.loaders.html:parse_html",
    ".jpg": "app.ingestion.loaders.image:parse_image",
    ".jpeg": "app.ingestion.loaders.image:parse_image",
    ".png": "app.ingestion.loaders.image:parse_image",
    ".bmp": "app.ingestion.loaders.image:parse_image",
    ".webp": "app.ingestion.loaders.image:parse_image",
    ".docx": "app.ingestion.loaders.office:parse_office",
    ".pptx": "app.ingestion.loaders.office:parse_office",
    ".txt": "app.ingestion.loaders.text:parse_text",
    ".tif": "app.ingestion.loaders.tiff:parse_tiff",
    ".tiff": "app.ingestion.loaders.tiff:parse_tiff",
}

_loader_cache = {}


def get_loader(extension: str):
    target = LOADERS[extension]

    if target not in _loader_cache:
        module_name, function_name = target.split(":")
        module = importlib.import_module(module_name)
        _loader_cache[target] = getattr(module, function_name)

    return _loader_cache[target]


def identify_file(file_path: str) -> str:
    extension = Path(file_path).suffix.lower()

    if extension not in LOADERS:
        raise ValueError(
            f"Unsupported file format: {extension or 'unknown'}"
        )

    return extension


def process_file(file_path: str) -> dict:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if not path.is_file():
        raise ValueError(f"Expected a file, received: {file_path}")

    document_id = str(uuid4())
    filename = path.name

    try:
        extension = identify_file(file_path)
        loader = get_loader(extension)

        logger.info(
            "Processing document: %s | Type: %s",
            filename,
            extension,
        )

        started = time.perf_counter()
        raw_data = loader(str(path))
        load_seconds = time.perf_counter() - started

        if raw_data is None:
            raise ValueError(
                f"Loader returned no data for {filename}"
            )

        started = time.perf_counter()
        normalized_document = normalize_document(
            raw_data=raw_data,
            filename=filename,
            file_type=extension.lstrip("."),
            document_id=document_id,
        )
        normalize_seconds = time.perf_counter() - started

        normalized_document["metadata"]["timing"] = {
            "load_seconds": round(load_seconds, 3),
            "normalize_seconds": round(normalize_seconds, 3),
        }

        has_text = bool(normalized_document["text"].strip())
        has_tables = bool(normalized_document["tables"])
        has_sheets = bool(normalized_document["sheets"])

        if not (has_text or has_tables or has_sheets):
            normalized_document["status"] = "empty"
            normalized_document["metadata"]["warning"] = (
                "No usable text, tables, or spreadsheet content found."
            )

            logger.warning(
                "No usable content extracted from %s",
                filename,
            )

        logger.info(
            "Document processed: %s (load %.2fs, normalize %.2fs)",
            filename,
            load_seconds,
            normalize_seconds,
        )

        return normalized_document

    except Exception:
        logger.exception(
            "Failed to process document: %s",
            filename,
        )
        raise


def process_directory(directory_path: str) -> list[dict]:
    directory = Path(directory_path)

    if not directory.exists() or not directory.is_dir():
        raise NotADirectoryError(
            f"Invalid directory: {directory_path}"
        )

    documents = []

    for file_path in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
        if not file_path.is_file():
            continue

        if file_path.suffix.lower() not in LOADERS:
            logger.warning(
                "Skipping unsupported file: %s",
                file_path.name,
            )
            continue

        try:
            document = process_file(str(file_path))
            documents.append(document)

        except Exception:
            logger.exception(
                "Skipping failed document: %s",
                file_path.name,
            )

    return documents
