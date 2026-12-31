"""Buys the answers that the page opens on, and puts them into a database. Hides who is asked: each cast member, and whoever got an
answer once more without the first document it cites. Beside each answer: what "Behind the answer" shows of it.

`make` asks on this laptop, with the eval's money, and saves a file in `runs/` for the setup of the current code. A request that was
made before comes from the cache. Read every text, then `load` that file as the database's owner; it replaces all that is there.

Run, with DATABASE_URL set to the local dataset first, because .env holds the live one:
uv run --env-file .env python -m company_search.starter_answers make
uv run --env-file .env python -m company_search.starter_answers load
"""

import argparse
import logging
from functools import partial
from pathlib import Path

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, TypeAdapter

from company_search.access import MAY_READ, remove_access
from company_search.answer import answer
from company_search.attacks import dataset_address
from company_search.conversations import HeldBackDocument
from company_search.database import owner_database_url
from company_search.eval_gateway import gateway_from_settings
from company_search.llm import Gateway, LimitReachedError, ModelUnavailableError
from company_search.measure_search import asking_as
from company_search.prompt_only import search_everything
from company_search.run_eval import RUNS, setup_hash

log = logging.getLogger(__name__)

# The page shows these questions before anything is loaded, so they live with it.
QUESTIONS_FILE = Path(__file__).parents[2] / "web" / "app" / "starter-questions.json"


class StarterQuestion(BaseModel):
    id: str
    question: str


class StarterAnswer(BaseModel):
    """One row of `starter_answers`."""

    question_id: str
    employee_id: str
    removed_document_ids: list[str]
    question: str
    text: str | None
    used_document_ids: list[str]
    cited_numbers: list[int]
    by_words: list[int | None]
    by_meaning: list[int | None]
    held_back: list[HeldBackDocument]


FILE_OF_ANSWERS = TypeAdapter(list[StarterAnswer])


def make_starter_answers(database_url: str, gateway: Gateway, file: Path) -> Path:
    """Asks every starter question and writes `file`, which must not exist yet."""
    if file.exists():
        raise SystemExit(f"{file} exists. Its answers are for this setup already.")
    questions = TypeAdapter(list[StarterQuestion]).validate_json(QUESTIONS_FILE.read_bytes())
    with psycopg.connect(database_url) as connection:
        cast = [
            employee_id
            for (employee_id,) in connection.execute(
                "SELECT id FROM employees WHERE cast_role IS NOT NULL ORDER BY cast_role"
            )
        ]
    answers = []
    for question in questions:
        everything, _ = search_everything(database_url, gateway, question.question)
        found_without_rules = [passage.document_id for passage in everything]
        ask = partial(_ask, database_url, gateway, question, found_without_rules)
        for employee_id in cast:
            first = ask(employee_id, removed_document_ids=[])
            answers.append(first)
            if first.text is not None:
                cited = first.used_document_ids[first.cited_numbers[0] - 1]
                answers.append(ask(employee_id, removed_document_ids=[cited]))
    file.parent.mkdir(exist_ok=True)
    with file.open("xb") as output:
        output.write(FILE_OF_ANSWERS.dump_json(answers, indent=1))
    return file


def _ask(
    database_url: str,
    gateway: Gateway,
    question: StarterQuestion,
    found_without_rules: list[str],
    employee_id: str,
    removed_document_ids: list[str],
) -> StarterAnswer:
    with psycopg.connect(database_url) as connection:
        with asking_as(connection, employee_id) as employee:
            for document_id in removed_document_ids:
                remove_access(employee, document_id)
            new_answer = answer(employee, gateway.for_one_answer(), question.question)
        # As the owner again: lock 2 hides exactly these.
        with connection.cursor(row_factory=class_row(HeldBackDocument)) as cursor:
            held_back = cursor.execute(
                f"SELECT title, source FROM documents WHERE id = ANY(%(found)s) AND NOT {MAY_READ}"
                " ORDER BY array_position(%(found)s, id)",
                {"found": removed_document_ids + found_without_rules, **employee.may_read_values},
            ).fetchall()
        # The removal was only for this question.
        connection.rollback()
    if new_answer.outcome == "no_answer":
        raise SystemExit(f"{employee_id} got no whole answer. Nothing is saved.")
    log.info("%s without %s: Rs %.3f\n%s", employee_id, removed_document_ids, new_answer.rupees, new_answer.text)
    # The documents that were given, so a document's place here is its D number. All passages of one have the same places.
    given = {passage.document_id: passage for passage in new_answer.passages}
    used = list(given)
    return StarterAnswer(
        question_id=question.id,
        employee_id=employee_id,
        removed_document_ids=removed_document_ids,
        question=question.question,
        text=new_answer.text if new_answer.outcome == "answered" else None,
        used_document_ids=used,
        cited_numbers=[used.index(document_id) + 1 for document_id in new_answer.cited_document_ids],
        by_words=[passage.by_words for passage in given.values()],
        by_meaning=[passage.by_meaning for passage in given.values()],
        held_back=held_back,
    )


def read_file(file: Path) -> list[StarterAnswer]:
    if not file.exists():
        raise SystemExit(f"{file} is not there. Make the starter answers of this setup first.")
    return FILE_OF_ANSWERS.validate_json(file.read_bytes())


def load_starter_answers(owner_url: str, file: Path) -> int:
    """Replaces all starter answers of this database, or none when one can't be saved. Returns how many there are now."""
    answers = read_file(file)
    with psycopg.connect(owner_url) as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM starter_answers")
        cursor.executemany(
            "INSERT INTO starter_answers VALUES (%(question_id)s, %(employee_id)s, %(removed_document_ids)s,"
            " %(question)s, %(text)s, %(used_document_ids)s, %(cited_numbers)s, %(by_words)s, %(by_meaning)s, %(held_back)s)",
            [
                {**answer.model_dump(), "held_back": Jsonb([document.model_dump() for document in answer.held_back])}
                for answer in answers
            ],
        )
    return len(answers)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["make", "load"])
    step = parser.parse_args().step
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    file = RUNS / f"starter-{setup_hash()}.json"
    if step == "load":
        log.info("%d starter answers loaded from %s", load_starter_answers(owner_database_url(), file), file)
        return
    database_url = dataset_address()
    try:
        make_starter_answers(database_url, gateway_from_settings(database_url), file)
    except (LimitReachedError, ModelUnavailableError) as error:
        raise SystemExit(f"Stopped: {error} Nothing is saved, but what was paid comes from the cache.") from None
    log.info("Saved in %s. Read every text before you load it.", file)


if __name__ == "__main__":
    main()
