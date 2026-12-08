BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE documents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    filename        text        NOT NULL,
    file_type       text        NOT NULL,
    file_size_bytes bigint,
    file_hash       text        NOT NULL,
    storage_path    text,
    page_count      integer,
    status          text        NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'processing', 'completed', 'failed')),

    duplicate_of_document_id uuid REFERENCES documents(id) ON DELETE SET NULL,
    error_message   text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX documents_file_hash_idx  ON documents (file_hash);
CREATE INDEX documents_status_idx     ON documents (status);
CREATE INDEX documents_created_at_idx ON documents (created_at DESC);

CREATE TRIGGER documents_updated_at BEFORE UPDATE ON documents
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE document_pages (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     uuid    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number     integer NOT NULL,
    source          text    NOT NULL
                    CHECK (source IN ('pdf_text', 'ocr', 'spreadsheet', 'text')),
    text            text    NOT NULL DEFAULT '',
    ocr_engine      text,
    mean_confidence numeric(5, 4),

    search_vector   tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    UNIQUE (document_id, page_number)
);

CREATE INDEX document_pages_search_idx ON document_pages USING gin (search_vector);

CREATE TABLE invoices (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id     uuid    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    invoice_index   integer NOT NULL DEFAULT 1,
    page_start      integer,
    page_end        integer,

    invoice_number  text,
    invoice_date    text,
    invoice_date_parsed date,
    supplier_name   text,
    supplier_basis  text CHECK (supplier_basis IN
                    ('explicit_label', 'letterhead', 'registration_or_footer', 'payment_details')),
    customer_name   text,
    subtotal        numeric(20, 4),
    tax             numeric(20, 4),
    tax_rate        numeric(9, 4),
    total           numeric(20, 4),
    currency        text,

    field_details   jsonb   NOT NULL DEFAULT '{}'::jsonb,
    uncertain_fields text[] NOT NULL DEFAULT '{}',
    missing_fields  text[]  NOT NULL DEFAULT '{}',

    status          text    NOT NULL DEFAULT 'needs_review'
                    CHECK (status IN ('passed', 'needs_review', 'failed')),
    requires_review boolean NOT NULL DEFAULT true,
    review_reasons  jsonb   NOT NULL DEFAULT '[]'::jsonb,
    reviewed_at     timestamptz,
    reviewed_by     text,

    duplicate_key   text GENERATED ALWAYS AS (
        CASE WHEN invoice_number IS NULL THEN NULL ELSE
            lower(regexp_replace(coalesce(supplier_name, ''), '[^a-zA-Z0-9]', '', 'g'))
            || '|' ||
            lower(regexp_replace(invoice_number, '[^a-zA-Z0-9]', '', 'g'))
        END
    ) STORED,
    duplicate_of_invoice_id uuid REFERENCES invoices(id) ON DELETE SET NULL,

    extraction_model text,
    indexed_at      timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),

    UNIQUE (document_id, invoice_index)
);

CREATE INDEX invoices_duplicate_key_idx ON invoices (duplicate_key);
CREATE INDEX invoices_status_idx        ON invoices (status);
CREATE INDEX invoices_review_idx        ON invoices (requires_review) WHERE requires_review;
CREATE INDEX invoices_date_idx          ON invoices (invoice_date_parsed);
CREATE INDEX invoices_total_idx         ON invoices (total);
CREATE INDEX invoices_supplier_trgm_idx ON invoices USING gin (supplier_name gin_trgm_ops);
CREATE INDEX invoices_customer_trgm_idx ON invoices USING gin (customer_name gin_trgm_ops);
CREATE INDEX invoices_number_trgm_idx   ON invoices USING gin (invoice_number gin_trgm_ops);

CREATE TRIGGER invoices_updated_at BEFORE UPDATE ON invoices
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE line_items (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      uuid    NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    line_no         integer NOT NULL,
    description     text,
    quantity        numeric(20, 4),
    unit_price      numeric(20, 4),
    amount          numeric(20, 4),
    evidence        text,
    uncertain_fields text[] NOT NULL DEFAULT '{}',
    UNIQUE (invoice_id, line_no)
);

CREATE INDEX line_items_description_trgm_idx ON line_items USING gin (description gin_trgm_ops);

CREATE TABLE validation_issues (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      uuid NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    code            text NOT NULL,
    field           text,
    severity        text NOT NULL CHECK (severity IN ('error', 'warning')),
    message         text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX validation_issues_invoice_idx ON validation_issues (invoice_id);
CREATE INDEX validation_issues_code_idx    ON validation_issues (code);

CREATE TABLE processing_jobs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id     uuid    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    status          text    NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    current_stage   text,
    attempt         integer NOT NULL DEFAULT 0,
    max_attempts    integer NOT NULL DEFAULT 3,
    error_message   text,
    queued_at       timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX processing_jobs_queue_idx    ON processing_jobs (status, queued_at);
CREATE INDEX processing_jobs_document_idx ON processing_jobs (document_id);

CREATE TRIGGER processing_jobs_updated_at BEFORE UPDATE ON processing_jobs
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE processing_events (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    job_id          uuid REFERENCES processing_jobs(id) ON DELETE SET NULL,
    stage           text NOT NULL,
    status          text NOT NULL CHECK (status IN ('started', 'succeeded', 'failed', 'skipped')),
    duration_ms     integer,
    details         jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX processing_events_document_idx ON processing_events (document_id, created_at);
CREATE INDEX processing_events_stage_idx    ON processing_events (stage, status);

CREATE TABLE corrections (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      uuid NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    line_item_id    bigint REFERENCES line_items(id) ON DELETE SET NULL,
    field           text NOT NULL,
    old_value       jsonb,
    new_value       jsonb,
    corrected_by    text,
    reason          text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX corrections_invoice_idx ON corrections (invoice_id, created_at);

CREATE TABLE schema_migrations (
    version     text PRIMARY KEY,
    applied_at  timestamptz NOT NULL DEFAULT now()
);

INSERT INTO schema_migrations (version) VALUES ('001_initial_schema');

COMMIT;
