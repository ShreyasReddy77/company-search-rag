-- The Neon Auth user who signs in as this employee: the token's `sub`.
ALTER TABLE employees ADD COLUMN auth_user_id text UNIQUE;

-- The role the site connects as. It has no password here because this file is public; without one it can't log in.
-- Roles belong to the whole server, so another database may have created it already.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'company_search_app') THEN
        CREATE ROLE company_search_app LOGIN;
    END IF;
END
$$;

GRANT SELECT ON employees, documents, document_readers TO company_search_app;

-- Lock 2. `app.employee_id` lasts one transaction; when it is not set, nothing matches and nothing is readable.
ALTER TABLE document_readers ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_rows ON document_readers FOR SELECT TO company_search_app
    USING (employee_id = current_setting('app.employee_id', true));

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY readable ON documents FOR SELECT TO company_search_app
    USING (EXISTS (
        SELECT 1 FROM document_readers
        WHERE document_id = documents.id AND employee_id = current_setting('app.employee_id', true)
    ));
