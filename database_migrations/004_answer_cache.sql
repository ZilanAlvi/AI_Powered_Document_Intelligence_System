CREATE TABLE answer_cache (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question            text    NOT NULL,
    question_normalized text    NOT NULL,
    embedding           vector(768) NOT NULL,
    scope_key           text    NOT NULL,
    answer              text    NOT NULL,
    sources             jsonb   NOT NULL DEFAULT '[]'::jsonb,
    model               text,
    hit_count           integer NOT NULL DEFAULT 0,
    last_hit_at         timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX answer_cache_exact_idx     ON answer_cache (scope_key, question_normalized);
CREATE INDEX answer_cache_created_idx   ON answer_cache (created_at);
CREATE INDEX answer_cache_embedding_idx ON answer_cache USING hnsw (embedding vector_cosine_ops);

ALTER TABLE conversation_messages
    ADD COLUMN answer_source text CHECK (answer_source IN ('generated', 'cache', 'memory'));
