from __future__ import annotations

import argparse
import logging

from app.db import repository
from app.ingestion.chunking.chunker import build_chunks
from app.services.retrieval.embedding import (
    EMBEDDING_MODEL,
    embed_texts,
    to_pgvector,
)


logger = logging.getLogger(__name__)


def index_document(conn, document_id) -> int:
    data = repository.load_document_for_indexing(conn, document_id)

    if data is None:
        raise ValueError(f"Document {document_id} not found.")

    chunks = build_chunks(
        data["invoice"], data["line_items"], data["pages"], data["filename"]
    )

    if not chunks:
        return 0

    vectors = embed_texts([chunk["content"] for chunk in chunks])

    invoice_id = data["invoice"]["id"] if data["invoice"] else None

    return repository.save_chunks(
        conn,
        document_id,
        invoice_id,
        chunks,
        [to_pgvector(vector) for vector in vectors],
        EMBEDDING_MODEL,
    )


def main():
    parser = argparse.ArgumentParser(description="Build semantic-search chunks.")
    parser.add_argument("--all", action="store_true", help="rebuild every completed document")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

    with repository.connect() as conn:
        if args.all:
            document_ids = [
                row[0] for row in conn.execute(
                    "select id from documents where status = 'completed' "
                    "and duplicate_of_document_id is null order by created_at"
                ).fetchall()
            ]
        else:
            document_ids = repository.documents_missing_chunks(conn)

        logger.info("Indexing %d document(s).", len(document_ids))

        for document_id in document_ids:
            try:
                count = index_document(conn, document_id)
                repository.add_event(conn, document_id, "indexing", "succeeded",
                                     details={"chunks": count, "model": EMBEDDING_MODEL})
                conn.commit()
                logger.info("Indexed %s: %d chunk(s).", document_id, count)
            except Exception as exc:
                conn.rollback()
                logger.exception("Indexing failed for %s", document_id)
                repository.add_event(conn, document_id, "indexing", "failed",
                                     details={"error": str(exc)})
                conn.commit()


if __name__ == "__main__":
    main()
