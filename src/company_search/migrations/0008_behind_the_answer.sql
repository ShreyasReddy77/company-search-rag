-- What "Behind the answer" shows of a starter answer. All of it is saved in advance.
ALTER TABLE starter_answers
    -- For each used document, the place of its best passage in the keyword search and in the vector search. Empty = not found by it.
    ADD COLUMN by_words integer[] NOT NULL DEFAULT '{}',
    ADD COLUMN by_meaning integer[] NOT NULL DEFAULT '{}',
    -- [{"title", "source"}] of what the same search finds without access rules and this employee may not read. No ID, so nothing
    -- can be opened with it.
    ADD COLUMN held_back jsonb NOT NULL DEFAULT '[]';
