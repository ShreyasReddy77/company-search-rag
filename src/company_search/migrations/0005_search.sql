CREATE EXTENSION IF NOT EXISTS vector;

-- What search looks through: each document in pieces of at most 1,500 characters.
CREATE TABLE passages (
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    position integer NOT NULL,
    content text NOT NULL,
    -- The words of the title and the content.
    words tsvector NOT NULL,
    -- Empty until the embedding model has read the passage.
    embedding vector(768),
    PRIMARY KEY (document_id, position)
);
GRANT SELECT ON passages TO company_search_app;

-- Lock 2: Postgres applies the policy of `documents` to this query too, the sandbox included.
ALTER TABLE passages ENABLE ROW LEVEL SECURITY;
CREATE POLICY readable ON passages FOR SELECT TO company_search_app
    USING (EXISTS (SELECT 1 FROM documents WHERE documents.id = passages.document_id));

-- Every model call: its log, the cached reply, and what the limits are counted from. Replies hold text, so the site's role
-- gets no access.
CREATE TABLE model_calls (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_hash text NOT NULL,
    provider text NOT NULL CHECK (provider IN ('cloudflare', 'aicredits')),
    model text NOT NULL,
    started_at timestamptz NOT NULL,
    -- Neurons for Cloudflare, rupees for aicredits: the most the call can cost until the reply says what it did.
    cost double precision NOT NULL,
    input_tokens integer,
    output_tokens integer,
    latency_seconds double precision,
    finish_reason text,
    -- Not jsonb, which refuses some characters that a model can send: a paid reply would be lost.
    reply json
);
CREATE INDEX ON model_calls (request_hash) WHERE reply IS NOT NULL;
CREATE INDEX ON model_calls (provider, started_at);
