CREATE TABLE employees (
    id text PRIMARY KEY,
    name text NOT NULL,
    title text NOT NULL,
    team text NOT NULL,
    email text NOT NULL UNIQUE,
    manager_id text REFERENCES employees (id),
    -- Set only for the five employees a visitor can sign in as.
    cast_role text UNIQUE CHECK (cast_role IN ('engineer', 'sales', 'people', 'finance', 'contractor'))
);

CREATE TABLE documents (
    id text PRIMARY KEY,
    source text NOT NULL CHECK (
        source IN ('confluence', 'fireflies', 'github', 'gmail', 'google_drive', 'hubspot', 'jira', 'linear', 'slack')
    ),
    path text NOT NULL,
    title text NOT NULL,
    content text NOT NULL,
    restricted boolean NOT NULL,
    picked_as text NOT NULL CHECK (picked_as IN ('gold', 'lookalike', 'random', 'planted'))
);

-- One row per document and employee who may read it: both locks ask this table one question.
CREATE TABLE document_readers (
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    employee_id text NOT NULL REFERENCES employees (id),
    PRIMARY KEY (employee_id, document_id)
);

CREATE TABLE questions (
    id text PRIMARY KEY,
    question_type text NOT NULL,
    question text NOT NULL,
    gold_answer text NOT NULL,
    answer_facts text[] NOT NULL,
    has_answer boolean NOT NULL,
    question_set text NOT NULL CHECK (question_set IN ('practice', 'sealed', 'left_out')),
    left_out_reason text CHECK (left_out_reason IN ('nobody_may_read_all', 'no_source_named')),
    CHECK ((question_set = 'left_out') = (left_out_reason IS NOT NULL))
);

CREATE TABLE question_gold_documents (
    question_id text NOT NULL REFERENCES questions (id),
    document_id text NOT NULL REFERENCES documents (id),
    PRIMARY KEY (question_id, document_id)
);

-- Who asks each question in the eval. 'removed' = asked right after access to every gold document is taken away.
CREATE TABLE question_askers (
    question_id text NOT NULL REFERENCES questions (id),
    asked_as text NOT NULL CHECK (asked_as IN ('allowed', 'blocked', 'removed')),
    employee_id text NOT NULL REFERENCES employees (id),
    PRIMARY KEY (question_id, asked_as)
);
