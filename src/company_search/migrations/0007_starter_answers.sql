-- Answers that were bought in advance, so that the page opens without a model call. They belong to no visitor. The owner loads
-- them; the site only reads.
CREATE TABLE starter_answers (
    question_id text NOT NULL,
    employee_id text NOT NULL REFERENCES employees (id),
    -- What was taken away before this answer was bought. Empty for the first one.
    removed_document_ids text[] NOT NULL,
    question text NOT NULL,
    -- Empty when nothing was found.
    text text,
    -- Both as in `conversation_answers`.
    used_document_ids text[] NOT NULL,
    cited_numbers integer[] NOT NULL,
    PRIMARY KEY (question_id, employee_id, removed_document_ids)
);
GRANT SELECT ON starter_answers TO company_search_app;

-- Lock 2. Postgres applies the policy of `documents` to both looks at it, the sandbox included.
ALTER TABLE starter_answers ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_and_in_this_state ON starter_answers FOR SELECT TO company_search_app
    USING (
        employee_id = current_setting('app.employee_id', true)
        AND NOT EXISTS (
            SELECT 1 FROM unnest(used_document_ids) AS used (id)
            WHERE NOT EXISTS (SELECT 1 FROM documents WHERE documents.id = used.id)
        )
        AND NOT EXISTS (SELECT 1 FROM documents WHERE documents.id = ANY (removed_document_ids))
    );
