"""Measures search on the practice questions without the answering model: for how many the documents that the model would be
given hold the whole answer. Hides the marking of the gold documents, which holds the words behind each fact.

Run, with DATABASE_URL set to the local dataset first, because .env holds the live one:
uv run --env-file .env python -m company_search.measure_evidence
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import psycopg
import yaml
from pydantic import TypeAdapter

from company_search.attacks import dataset_address
from company_search.eval_gateway import gateway_from_settings
from company_search.llm import Gateway
from company_search.measure_search import asking_as
from company_search.prompt_only import search_everything
from company_search.run_eval import QUESTIONS_AT_ONCE, Version
from company_search.search import Passage, search
from company_search.side_by_side import side_by_side

log = logging.getLogger(__name__)

EVIDENCE_FILE = Path(__file__).parent / "practice_evidence.yaml"

# By question and fact number: the quotes that are needed. Of an inner list, one is enough.
Evidence = dict[str, dict[int, list[str | list[str]]]]


@dataclass(frozen=True)
class _Question:
    id: str
    question: str
    allowed_asker: str
    gold_document_ids: list[str]


def read_evidence(file: Path) -> Evidence:
    return TypeAdapter(Evidence).validate_python(yaml.safe_load(file.read_text(encoding="utf-8")))


def measure(version: Version, database_url: str, gateway: Gateway) -> str:
    evidence = read_evidence(EVIDENCE_FILE)
    with psycopg.connect(database_url) as connection:
        questions = [
            _Question(*row)
            for row in connection.execute(
                "SELECT questions.id, question, employee_id,"
                " ARRAY(SELECT document_id FROM question_gold_documents WHERE question_id = questions.id)"
                " FROM questions JOIN question_askers ON question_id = questions.id AND asked_as = 'allowed'"
                " WHERE question_set = 'practice' ORDER BY questions.id"
            )
        ]
    with_gold: set[str] = set()
    with_answer: set[str] = set()

    def look(question: _Question) -> None:
        if version == "ours":
            with (
                psycopg.connect(database_url) as connection,
                asking_as(connection, question.allowed_asker) as employee,
            ):
                given = search(employee, gateway, question.question)
        else:
            given, _ = search_everything(database_url, gateway, question.question)
        gold = [passage for passage in given if passage.document_id in question.gold_document_ids]
        if gold:
            with_gold.add(question.id)
        if _holds_every_quote(gold, evidence[question.id]):
            with_answer.add(question.id)

    side_by_side(look, questions, QUESTIONS_AT_ONCE)
    without = [question.id for question in questions if question.id not in with_answer]
    return (
        f"{version}: a gold document for {len(with_gold)} of {len(questions)} questions,"
        f" the whole answer for {len(with_answer)}. Not for: {', '.join(without) or 'none'}."
    )


def _holds_every_quote(passages: list[Passage], facts: dict[int, list[str | list[str]]]) -> bool:
    texts = [_one_line(f"{passage.title}\n\n{passage.content}") for passage in passages]
    return all(
        any(_one_line(quote) in text for quote in ([needed] if isinstance(needed, str) else needed) for text in texts)
        for quotes in facts.values()
        for needed in quotes
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = dataset_address()
    gateway = gateway_from_settings(database_url)
    for version in get_args(Version):
        log.info(measure(version, database_url, gateway))


if __name__ == "__main__":
    main()
