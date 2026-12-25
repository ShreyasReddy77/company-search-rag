-- What an employee asked in one visitor's sandbox. Questions with the same `conversation_id` follow each other.
CREATE TABLE conversation_questions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id text NOT NULL,
    employee_id text NOT NULL REFERENCES employees (id),
    visitor_id text NOT NULL,
    question text NOT NULL,
    -- The end of the visitor's cookie, by the site's clock. Only the clean-up reads it.
    expires_at timestamptz NOT NULL
);
CREATE INDEX ON conversation_questions (conversation_id, id);

-- Only for a question that got an answer. So "not found" and an answer that lock 2 hides look the same: there is no row.
CREATE TABLE conversation_answers (
    question_id bigint PRIMARY KEY REFERENCES conversation_questions (id) ON DELETE CASCADE,
    text text NOT NULL,
    -- Every document it could come from: those the model was given, in the order of their D numbers, then those of the earlier
    -- answers it was shown.
    used_document_ids text[] NOT NULL,
    -- 2 for [D2].
    cited_numbers integer[] NOT NULL
);

GRANT SELECT, INSERT (conversation_id, employee_id, visitor_id, question, expires_at)
    ON conversation_questions TO company_search_app;
GRANT SELECT, INSERT ON conversation_answers TO company_search_app;

-- Lock 2 on both, for reading and for adding.
ALTER TABLE conversation_questions ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_sandbox_as_themselves ON conversation_questions TO company_search_app
    USING (
        visitor_id = current_setting('app.visitor_id', true)
        AND employee_id = current_setting('app.employee_id', true)
    );
-- Postgres applies the policies of the two other tables to these queries too, the sandbox included.
ALTER TABLE conversation_answers ENABLE ROW LEVEL SECURITY;
CREATE POLICY every_used_document_is_readable ON conversation_answers TO company_search_app
    USING (
        EXISTS (SELECT 1 FROM conversation_questions WHERE id = question_id)
        AND NOT EXISTS (
            SELECT 1 FROM unnest(used_document_ids) AS used (id)
            WHERE NOT EXISTS (SELECT 1 FROM documents WHERE documents.id = used.id)
        )
    );

-- With the owner's rights: if the site could delete ended questions itself, lock 2 would have to show it strangers' questions.
-- The 5 minutes are those of the sandbox (`CLEAN_UP_DELAY` in access.py): our clock and this one may differ.
CREATE FUNCTION delete_ended_conversations() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$ DELETE FROM public.conversation_questions WHERE expires_at < now() - interval '5 minutes' $$;
REVOKE EXECUTE ON FUNCTION delete_ended_conversations() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION delete_ended_conversations() TO company_search_app;

-- How many answers each visitor has had on a day (UTC). The visitor '' is everybody together.
CREATE TABLE answer_counts (
    day date NOT NULL,
    visitor_id text NOT NULL,
    answers integer NOT NULL,
    PRIMARY KEY (day, visitor_id)
);
-- No row level security: the count of everybody belongs to no visitor, and a number says nothing about a document.
GRANT SELECT, INSERT, UPDATE (answers), DELETE ON answer_counts TO company_search_app;

-- The role the live site's model gateway connects as. It keeps the saved replies away from the site's own role, and the
-- documents away from itself. No password here, as in 0002.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'company_search_gateway') THEN
        CREATE ROLE company_search_gateway LOGIN;
    END IF;
END
$$;
GRANT SELECT, INSERT (request_hash, provider, model, started_at, cost),
    UPDATE (cost, input_tokens, output_tokens, latency_seconds, finish_reason, reply)
    ON model_calls TO company_search_gateway;

ALTER TABLE audit_log
    DROP CONSTRAINT audit_log_action_check,
    ADD CONSTRAINT audit_log_action_check CHECK (action IN ('open', 'remove', 'restore', 'delete', 'ask')),
    DROP CONSTRAINT audit_log_outcome_check,
    ADD CONSTRAINT audit_log_outcome_check CHECK (outcome IN ('done', 'not_found', 'no_answer'));
