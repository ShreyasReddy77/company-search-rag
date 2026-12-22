-- Sign-in attempts per IP address. Rows whose window has ended are deleted by the next attempt.
CREATE TABLE sign_in_attempts (
    -- A keyed hash, never the address itself.
    ip_hash text PRIMARY KEY,
    attempts integer NOT NULL,
    window_ends_at timestamptz NOT NULL
);

-- The Neon Auth token each cast member is using now. The empty row is there from the start, so it can be locked.
CREATE TABLE current_tokens (
    cast_role text PRIMARY KEY,
    token text NOT NULL DEFAULT '',
    expires_at timestamptz NOT NULL DEFAULT 'epoch'
);
INSERT INTO current_tokens (cast_role) VALUES ('engineer'), ('sales'), ('people'), ('finance'), ('contractor');

-- No row level security: both are used before anyone is signed in, so there is no employee to compare with.
GRANT SELECT, INSERT, UPDATE, DELETE ON sign_in_attempts TO company_search_app;
GRANT SELECT, UPDATE (token, expires_at) ON current_tokens TO company_search_app;
