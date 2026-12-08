import json
import logging
import sys

from pathlib import Path
from decimal import Decimal

from app.ingestion.processor import process_directory
from app.extraction.extractor import extract_invoice
from app.validation.validator import validate_invoice


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("processed_data")


def json_serializer(value):
    if isinstance(value, Decimal):
        return str(value)

    raise TypeError(
        f"Object of type {type(value).__name__} is not JSON serializable"
    )


def run_pipeline(data_directory: str):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    logger.info("Starting document processing: %s", data_directory)

    documents = process_directory(data_directory)

    logger.info("Successfully normalized %d documents.", len(documents))

    results = []

    for document in documents:
        filename = document.get("filename", "unknown")

        logger.info("Extracting invoice: %s", filename)

        try:
            invoice = extract_invoice(document)

            invoice_data = invoice.model_dump(mode="python")

            validation_result = validate_invoice(invoice)

            result = {
                "document_id": document["document_id"],
                "filename": filename,
                "normalized_document": document,
                "extracted_invoice": invoice_data,
                "validation": validation_result,
                "processing_status": "completed",
            }

        except Exception as exc:
            logger.exception("Failed processing: %s", filename)

            result = {
                "document_id": document.get("document_id"),
                "filename": filename,
                "processing_status": "failed",
                "error": str(exc),
            }

        document_id = document.get("document_id", "unknown")

        safe_filename = Path(filename).stem
        output_path = OUTPUT_DIR / f"{safe_filename}_{document_id}_result.json"

        with open(output_path, "w", encoding="utf-8") as file:
            json.dump(
                result,
                file,
                ensure_ascii=False,
                indent=2,
                default=json_serializer,
            )

        results.append(result)

        logger.info("Saved result: %s", output_path)

    summary = {
        "total_documents": len(results),
        "completed": sum(
            item["processing_status"] == "completed"
            for item in results
        ),
        "failed": sum(
            item["processing_status"] == "failed"
            for item in results
        ),
        "results": results,
    }

    summary_path = OUTPUT_DIR / "summary.json"

    with open(summary_path, "w", encoding="utf-8") as file:
        json.dump(
            summary,
            file,
            ensure_ascii=False,
            indent=2,
            default=json_serializer,
        )

    logger.info("Pipeline completed.")
    logger.info("Summary saved to: %s", summary_path)


if __name__ == "__main__":
    target_directory = (
        sys.argv[1] if len(sys.argv) > 1 else "DATA"
    )

    if not Path(target_directory).exists():
        logger.error("Directory does not exist: %s", target_directory)
        sys.exit(1)

    run_pipeline(target_directory)
