CREATE TABLE conversations (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title               text,
    summary             text,
    summarized_until    integer NOT NULL DEFAULT 0,
    focus_document_ids  uuid[]  NOT NULL DEFAULT '{}',
    message_count       integer NOT NULL DEFAULT 0,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX conversations_updated_idx ON conversations (updated_at DESC);

CREATE TRIGGER conversations_updated_at BEFORE UPDATE ON conversations
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE conversation_messages (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id     uuid    NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    seq                 integer NOT NULL,
    role                text    NOT NULL CHECK (role IN ('user', 'assistant')),
    content             text    NOT NULL,

    standalone_question text,

    sources             jsonb   NOT NULL DEFAULT '[]'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, seq)
);

CREATE INDEX conversation_messages_conv_idx ON conversation_messages (conversation_id, seq);
