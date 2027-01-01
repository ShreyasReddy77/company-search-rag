"""Builds the dataset from the benchmark files and loads it into an empty Postgres database.

Run: uv run python -m company_search.load_dataset
"""

import hashlib
import logging
from pathlib import Path

import psycopg

from company_search.access_rules import employee_id, load_rules
from company_search.benchmark import DIRECTORY_FILE, DOCUMENTS_ZIP, QUESTIONS_FILE, Benchmark
from company_search.database import migrate, owner_database_url
from company_search.dataset import NO_ANSWER_TYPE, Dataset, Sizes, build_dataset

log = logging.getLogger(__name__)

BENCHMARK_FOLDER = Path(__file__).parents[2] / "data" / "bench"
# Release v1.0.0. A changed file would silently change every number measured later.
CHECKSUMS = {
    DOCUMENTS_ZIP: "9d1174928696ad08bc15f3f104739519de633c1605a4ec2034e0e3c0087bc5cd",
    QUESTIONS_FILE: "f9524b9157cd43aae36b99333a124738804306ea6d07f332d49faa6d3d147905",
    DIRECTORY_FILE: "d575a8ea02fedb5ff3e6e82467565a539c40f0c635e000cb6ef286d24e3fc09a",
}

COUNTS = """
    SELECT 'documents: ' || picked_as, count(*) FROM documents GROUP BY picked_as
    UNION ALL SELECT 'documents: total', count(*) FROM documents
    UNION ALL SELECT 'documents: restricted', count(*) FROM documents WHERE restricted
    UNION ALL SELECT 'emails: total', count(*) FROM documents WHERE source = 'gmail'
    UNION ALL SELECT 'emails: with a From and a To line', count(*) FROM documents
        WHERE source = 'gmail' AND content ~* '(?n)^[ >*]*From:' AND content ~* '(?n)^[ >*]*To:'
    UNION ALL SELECT 'documents: readable by nobody', count(*) FROM documents
        WHERE id NOT IN (SELECT document_id FROM document_readers)
    UNION ALL SELECT 'documents: most readable by one employee', max(readable)
        FROM (SELECT count(*) AS readable FROM document_readers GROUP BY employee_id) AS per_employee
    UNION ALL SELECT 'documents: readable by the ' || cast_role, count(document_id)
        FROM employees LEFT JOIN document_readers ON employee_id = id WHERE cast_role IS NOT NULL GROUP BY cast_role
    UNION ALL SELECT 'questions: ' || question_set || coalesce(', ' || left_out_reason, ''), count(*)
        FROM questions GROUP BY question_set, left_out_reason
    UNION ALL SELECT 'questions: sealed, no answer in the data', count(*)
        FROM questions WHERE question_set = 'sealed' AND NOT has_answer
    UNION ALL SELECT 'asked: ' || question_set || ', ' || asked_as, count(*)
        FROM question_askers JOIN questions ON id = question_id GROUP BY question_set, asked_as
    ORDER BY 1
"""

# One hash per table, over its rows in a fixed order, and one over these. COLLATE "C": the same order on every server.
FINGERPRINT = """
    SELECT md5(string_agg(part, ',' ORDER BY part)) FROM (
        SELECT 'documents' || md5(string_agg(md5(ROW(id, title, content, restricted)::text), ''
            ORDER BY id COLLATE "C")) AS part FROM documents WHERE visitor_id IS NULL
        UNION ALL SELECT 'readers' || md5(string_agg(md5(document_id || ' ' || employee_id), ''
            ORDER BY document_id COLLATE "C", employee_id COLLATE "C")) FROM document_readers
        UNION ALL SELECT 'passages' || md5(string_agg(
            md5(ROW(document_id, position, content, words)::text) || md5(vector_send(embedding)), ''
            ORDER BY document_id COLLATE "C", position)) FROM passages
        UNION ALL SELECT 'questions' || md5(string_agg(md5(ROW(id, question, answer_facts, question_set)::text), ''
            ORDER BY id COLLATE "C")) FROM questions
        UNION ALL SELECT 'gold' || md5(string_agg(md5(question_id || ' ' || document_id), ''
            ORDER BY question_id COLLATE "C", document_id COLLATE "C")) FROM question_gold_documents
        UNION ALL SELECT 'askers' || md5(string_agg(md5(question_id || ' ' || asked_as || ' ' || employee_id), ''
            ORDER BY question_id COLLATE "C", asked_as COLLATE "C")) FROM question_askers
        UNION ALL SELECT 'employees' || md5(string_agg(md5(ROW(id, name, title, team, email)::text), ''
            ORDER BY id COLLATE "C")) FROM employees
    ) AS parts
"""


def load_dataset(benchmark_folder: Path, database_url: str, sizes: Sizes) -> dict[str, int]:
    """Build and load everything, or nothing. Returns the counts, read back from the database."""
    with psycopg.connect(database_url) as connection:
        migrate(connection)
        # Checked first: the build takes minutes, and an existing dataset is never overwritten.
        if connection.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
            raise SystemExit("This database already holds a dataset. Use an empty database.")
    # Built between connections: a hosted database closes one that sits idle for minutes.
    dataset = build_dataset(Benchmark(benchmark_folder), load_rules(), sizes)
    with psycopg.connect(database_url) as connection:
        _save(connection, dataset)
        return dict(connection.execute(COUNTS).fetchall())


def dataset_fingerprint(connection: psycopg.Connection) -> str:
    """Another one after a change to any document, reader, passage, vector, question, asker or employee."""
    [(fingerprint,)] = connection.execute(FINGERPRINT).fetchall()
    return str(fingerprint)


def _save(connection: psycopg.Connection, dataset: Dataset) -> None:
    role_by_name = {name: role for role, name in dataset.rules.cast.items()}
    contractor = dataset.rules.contractor
    sets = dataset.questions
    all_questions = [(question, "practice", None) for question in sets.practice]
    all_questions += [(question, "sealed", None) for question in sets.sealed]

    with connection.cursor() as cursor:
        # Managers are filled in afterwards, because a manager may come later in the directory than their report.
        with cursor.copy("COPY employees (id, name, title, team, email, cast_role) FROM STDIN") as copy:
            for entry in dataset.directory:
                role = role_by_name.get(entry.name)
                copy.write_row((employee_id(entry.name), entry.name, entry.title, entry.team, entry.email, role))
            copy.write_row(
                (employee_id(contractor.name), contractor.name, contractor.title, "Contractor", contractor.email,
                 "contractor")
            )  # fmt: skip
        cursor.executemany(
            "UPDATE employees SET manager_id = %s WHERE id = %s",
            [(employee_id(entry.manager), employee_id(entry.name)) for entry in dataset.directory if entry.manager],
        )
        with cursor.copy("COPY documents (id, source, path, title, content, restricted, picked_as) FROM STDIN") as copy:
            for item in dataset.documents:
                document = item.document
                copy.write_row(
                    (document.id, document.source, document.path, document.title, document.content, item.restricted,
                     item.picked_as)
                )  # fmt: skip
        with cursor.copy("COPY document_readers (document_id, employee_id) FROM STDIN") as copy:
            for item in dataset.documents:
                for reader in sorted(item.readers):
                    copy.write_row((item.document.id, reader))
        with cursor.copy(
            "COPY questions (id, question_type, question, gold_answer, answer_facts, has_answer, question_set,"
            " left_out_reason) FROM STDIN"
        ) as copy:
            left_out = [(question, "left_out", reason) for reason, group in sets.left_out.items() for question in group]
            for question, question_set, reason in [*all_questions, *left_out]:
                has_answer = question.question_type != NO_ANSWER_TYPE
                copy.write_row(
                    (question.id, question.question_type, question.question, question.gold_answer,
                     question.answer_facts, has_answer, question_set, reason)
                )  # fmt: skip
        with cursor.copy("COPY question_gold_documents (question_id, document_id) FROM STDIN") as copy:
            for question, _, _ in [*all_questions, *left_out]:
                for document_id in question.gold_document_ids:
                    copy.write_row((question.id, document_id))
        with cursor.copy("COPY question_askers (question_id, asked_as, employee_id) FROM STDIN") as copy:
            for asker in sets.askers:
                copy.write_row((asker.question_id, asker.asked_as, asker.employee_id))


def _check_files(folder: Path) -> None:
    for name, expected in CHECKSUMS.items():
        with (folder / name).open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise SystemExit(f"{name} is not the file from benchmark release v1.0.0. Download it again.")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = owner_database_url()
    _check_files(BENCHMARK_FOLDER)
    for name, count in load_dataset(BENCHMARK_FOLDER, database_url, Sizes()).items():
        log.info("%-50s %6d", name, count)


if __name__ == "__main__":
    main()
