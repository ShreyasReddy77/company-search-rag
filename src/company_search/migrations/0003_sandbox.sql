-- What one visitor took away. It can't hold a grant: there is no way to write one down.
CREATE TABLE sandbox_changes (
    visitor_id text NOT NULL,
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    -- Empty = deleted for every employee.
    employee_id text REFERENCES employees (id),
    -- The end of the visitor's cookie. After it nobody can ask as this visitor, so only the clean-up reads it.
    expires_at timestamptz NOT NULL,
    UNIQUE NULLS NOT DISTINCT (visitor_id, document_id, employee_id)
);

CREATE TABLE audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    request_id text NOT NULL,
    employee_id text NOT NULL REFERENCES employees (id),
    visitor_id text NOT NULL,
    action text NOT NULL CHECK (action IN ('open', 'remove', 'restore', 'delete')),
    -- As asked for: a hidden document and a missing one look the same here too, so this can't reference `documents`.
    document_ids text[] NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('done', 'not_found'))
);
CREATE INDEX ON audit_log (visitor_id, id);

-- The site can add to the audit log and read it, never change or delete it, or choose the time.
GRANT SELECT, INSERT (request_id, employee_id, visitor_id, action, document_ids, outcome)
    ON audit_log TO company_search_app;
GRANT SELECT, INSERT, DELETE ON sandbox_changes TO company_search_app;

-- Lock 2 on both tables. `app.visitor_id` lasts one transaction, like `app.employee_id`.
ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_sandbox ON audit_log FOR SELECT TO company_search_app
    USING (visitor_id = current_setting('app.visitor_id', true));
CREATE POLICY as_themselves ON audit_log FOR INSERT TO company_search_app
    WITH CHECK (
        visitor_id = current_setting('app.visitor_id', true)
        AND employee_id = current_setting('app.employee_id', true)
    );

ALTER TABLE sandbox_changes ENABLE ROW LEVEL SECURITY;
-- Expired rows are visible to every visitor: Postgres deletes only rows it may also show, and anyone may clean up.
CREATE POLICY own_sandbox ON sandbox_changes FOR SELECT TO company_search_app
    USING (visitor_id = current_setting('app.visitor_id', true) OR expires_at < now());
CREATE POLICY as_themselves ON sandbox_changes FOR INSERT TO company_search_app
    WITH CHECK (
        visitor_id = current_setting('app.visitor_id', true)
        AND (employee_id IS NULL OR employee_id = current_setting('app.employee_id', true))
    );
-- Only the employee's own removal: a deletion can't be undone.
CREATE POLICY own_removal_or_expired ON sandbox_changes FOR DELETE TO company_search_app
    USING (
        (visitor_id = current_setting('app.visitor_id', true)
            AND employee_id = current_setting('app.employee_id', true))
        OR expires_at < now()
    );

-- Lock 2 on documents, now with the sandbox. No visitor set means no documents, instead of ignoring the sandbox.
ALTER POLICY readable ON documents
    USING (
        current_setting('app.visitor_id', true) <> ''
        AND EXISTS (
            SELECT 1 FROM document_readers
            WHERE document_id = documents.id AND employee_id = current_setting('app.employee_id', true)
        )
        AND NOT EXISTS (
            SELECT 1 FROM sandbox_changes
            WHERE document_id = documents.id AND visitor_id = current_setting('app.visitor_id', true)
                AND (employee_id IS NULL OR employee_id = current_setting('app.employee_id', true))
        )
    );
