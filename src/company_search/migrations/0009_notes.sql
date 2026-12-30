-- A visitor's own note is a document like any other, but it is only in its visitor's sandbox, and only until that ends.
ALTER TABLE documents
    ADD COLUMN visitor_id text,
    ADD COLUMN expires_at timestamptz,
    -- How the benchmark's documents were picked. A note was not.
    ALTER COLUMN picked_as DROP NOT NULL,
    DROP CONSTRAINT documents_source_check,
    ADD CONSTRAINT documents_source_check CHECK (
        source IN ('confluence', 'fireflies', 'github', 'gmail', 'google_drive', 'hubspot', 'jira', 'linear', 'slack', 'note')
    ),
    ADD CONSTRAINT only_a_note_has_a_visitor CHECK (
        (source = 'note') = (visitor_id IS NOT NULL)
        AND (source = 'note') = (expires_at IS NOT NULL)
        AND (source = 'note') = (picked_as IS NULL)
    );
CREATE INDEX ON documents (visitor_id) WHERE visitor_id IS NOT NULL;
-- Postgres looks here for the readers of each document that is deleted. Without it, 100 ended notes take 2 seconds.
CREATE INDEX ON document_readers (document_id);

-- Lock 2, as before, and a note only for its own visitor and only until its end.
ALTER POLICY readable ON documents
    USING (
        current_setting('app.visitor_id', true) <> ''
        AND EXISTS (
            SELECT 1 FROM document_readers
            WHERE document_id = documents.id AND employee_id = current_setting('app.employee_id', true)
        )
        AND (visitor_id IS NULL OR visitor_id = current_setting('app.visitor_id', true) AND expires_at > now())
        AND NOT EXISTS (
            SELECT 1 FROM sandbox_changes
            WHERE document_id = documents.id AND visitor_id = current_setting('app.visitor_id', true)
                AND (employee_id IS NULL OR employee_id = current_setting('app.employee_id', true))
        )
    );

-- The only way for the site to add a document or a reader: a whole new note for the visitor that lock 2 knows. With the owner's
-- rights, so that the site's role still can't write to the three tables. An ID that is taken stops it, so no document gets a reader.
CREATE FUNCTION add_note(
    note_id text, note_title text, note_text text, reader_roles text[], ends_at timestamptz,
    pieces text[], vectors public.vector[]
) RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        INSERT INTO public.documents (id, source, path, title, content, restricted, visitor_id, expires_at)
            VALUES (note_id, 'note', '', note_title, note_text, false, current_setting('app.visitor_id'), ends_at);
        INSERT INTO public.document_readers (document_id, employee_id)
            SELECT note_id, id FROM public.employees WHERE cast_role = ANY (reader_roles);
        INSERT INTO public.passages (document_id, position, content, words, embedding)
            SELECT note_id, place - 1, piece, to_tsvector('english', note_title || E'\n\n' || piece), vector
            FROM unnest(pieces, vectors) WITH ORDINALITY AS passage (piece, vector, place);
    $$;
REVOKE EXECUTE ON FUNCTION add_note FROM PUBLIC;
GRANT EXECUTE ON FUNCTION add_note TO company_search_app;

-- When a saved reply must go, because a visitor's note was in the request. Empty: it stays.
ALTER TABLE model_calls ADD COLUMN reply_ends_at timestamptz;
CREATE INDEX ON model_calls (reply_ends_at) WHERE reply_ends_at IS NOT NULL;
GRANT UPDATE (reply_ends_at) ON model_calls TO company_search_gateway;

-- Like `delete_ended_conversations`. The row of a call stays, because the limits are counted from it.
CREATE FUNCTION delete_ended_notes() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        DELETE FROM public.documents WHERE visitor_id IS NOT NULL AND expires_at < now() - interval '5 minutes';
        UPDATE public.model_calls SET reply = NULL, reply_ends_at = NULL
            WHERE reply_ends_at < now() - interval '5 minutes';
    $$;
REVOKE EXECUTE ON FUNCTION delete_ended_notes() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION delete_ended_notes() TO company_search_app;

-- Notes are counted beside the answers, in the same way.
ALTER TABLE answer_counts
    ALTER COLUMN answers SET DEFAULT 0,
    ADD COLUMN notes integer NOT NULL DEFAULT 0;
GRANT UPDATE (notes) ON answer_counts TO company_search_app;

ALTER TABLE audit_log
    DROP CONSTRAINT audit_log_action_check,
    ADD CONSTRAINT audit_log_action_check CHECK (action IN ('open', 'remove', 'restore', 'delete', 'ask', 'add'));

-- Or Postgres guesses that nearly no document has an empty `visitor_id`, and plans badly.
ANALYZE documents;
