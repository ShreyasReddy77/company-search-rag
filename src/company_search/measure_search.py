"""Measures search on the full dataset with the practice questions, without any model: how often keyword search finds a gold
document, and how long both searches take. Empty vectors get random ones, which are thrown away again.

Run: uv run python -m company_search.measure_search
"""

import logging
import statistics
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg

from company_search.access import SignedInEmployee
from company_search.database import owner_database_url
from company_search.llm import VECTOR_SIZE
from company_search.search import RERANKED, RETURNED, PassageKey, keyword_search, vector_search
from company_search.visitor import Visitor

log = logging.getLogger(__name__)

TIMED_QUESTIONS = 10


@contextmanager
def asking_as(connection: psycopg.Connection, employee_id: str) -> Iterator[SignedInEmployee]:
    """Set by hand what a sign-in would set, because most employees in the directory have none. In a new sandbox each time, where
    nothing was taken away yet."""
    visitor = Visitor(id=uuid4().hex, expires_at=datetime.now(UTC) + timedelta(hours=1))
    connection.execute("SET LOCAL ROLE company_search_app")
    connection.execute(
        "SELECT set_config('app.employee_id', %s, true), set_config('app.visitor_id', %s, true)",
        (employee_id, visitor.id),
    )
    yield SignedInEmployee(employee_id, visitor, connection)
    connection.execute("RESET ROLE")


def seconds(search: Callable[[], list[PassageKey]]) -> float:
    started = time.perf_counter()
    search()
    return time.perf_counter() - started


def measure(connection: psycopg.Connection) -> None:
    [(passages,)] = connection.execute("SELECT count(*) FROM passages").fetchall()
    log.info("%d passages", passages)
    connection.execute(
        # The condition on `position` makes Postgres draw new numbers for every row.
        "UPDATE passages SET embedding = (SELECT array_agg(random() - 0.5) FROM generate_series(1, %s)"
        " WHERE position >= 0)::vector WHERE embedding IS NULL",
        (VECTOR_SIZE,),
    )
    questions = connection.execute(
        "SELECT question, employee_id, array_agg(document_id) FROM questions"
        " JOIN question_askers ON question_askers.question_id = questions.id AND asked_as = 'allowed'"
        " JOIN question_gold_documents ON question_gold_documents.question_id = questions.id"
        " WHERE question_set = 'practice' GROUP BY questions.id, employee_id ORDER BY questions.id"
    ).fetchall()
    found = {RETURNED: 0, RERANKED: 0}
    for question, employee_id, gold in questions:
        with asking_as(connection, employee_id) as employee:
            ranked = [document_id for document_id, _ in keyword_search(employee, question)]
        for top in found:
            found[top] += not set(gold).isdisjoint(ranked[:top])
    for top, count in found.items():
        log.info("Keyword search, a gold document in the top %d passages: %d of %d", top, count, len(questions))

    readers = connection.execute(
        "SELECT coalesce(cast_role, 'reads the most'), employees.id, count(*) FROM employees"
        " JOIN document_readers ON employee_id = employees.id GROUP BY employees.id ORDER BY count(*) DESC"
    ).fetchall()
    vector = [1.0] * VECTOR_SIZE
    for place, (name, employee_id, documents) in enumerate(readers):
        if place > 0 and name == "reads the most":
            continue
        with asking_as(connection, employee_id) as employee:
            for kind, times in {
                "keyword": [
                    seconds(lambda question=question: keyword_search(employee, question))  # type: ignore[misc]
                    for question, _, _ in questions[:TIMED_QUESTIONS]
                ],
                "vector": [seconds(lambda: vector_search(employee, vector)) for _ in range(TIMED_QUESTIONS)],
            }.items():
                log.info(
                    "%s (%d documents), %s search: median %.0f ms, slowest %.0f ms",
                    *(name, documents, kind, statistics.median(times) * 1000, max(times) * 1000),
                )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with psycopg.connect(owner_database_url()) as connection:
        measure(connection)
        connection.rollback()


if __name__ == "__main__":
    main()
