BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE document_chunks (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     uuid    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    invoice_id      uuid    REFERENCES invoices(id) ON DELETE CASCADE,
    page_number     integer,
    chunk_index     integer NOT NULL,
    chunk_type      text    NOT NULL
                    CHECK (chunk_type IN ('invoice_summary', 'page_text')),
    content         text    NOT NULL,
    embedding       vector(768) NOT NULL,
    embedding_model text    NOT NULL,

    search_vector   tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX document_chunks_embedding_idx
    ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX document_chunks_search_idx   ON document_chunks USING gin (search_vector);
CREATE INDEX document_chunks_document_idx ON document_chunks (document_id);
CREATE INDEX document_chunks_invoice_idx  ON document_chunks (invoice_id);

INSERT INTO schema_migrations (version) VALUES ('002_semantic_search');

COMMIT;
