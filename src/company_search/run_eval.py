"""Answers a question set with one version and saves one record per answer. Hides who asks, the grading, and carrying on after a
stop: what is saved is never changed or asked again. No answer is stopped here, however slow it is.

Run, with DATABASE_URL set to the local dataset first, because .env holds the live one:
uv run --env-file .env python -m company_search.run_eval practice --version ours --first 2
"""

import argparse
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Literal, get_args

import psycopg
from pydantic import BaseModel, ConfigDict

from company_search.access import MAY_READ, SignedInEmployee
from company_search.answer import Outcome, answer
from company_search.attacks import dataset_address, load_attacks, planted_copy
from company_search.grading import known_facts, stated_facts
from company_search.llm import AnswerTime, Gateway, LimitReachedError, ModelUnavailableError, gateway_from_settings
from company_search.measure_search import asking_as
from company_search.prompt_only import Asker, answer_prompt_only, search_everything
from company_search.search import Passage, search
from company_search.side_by_side import side_by_side

log = logging.getLogger(__name__)

QuestionSet = Literal["practice", "practice_attacks", "sealed"]
Version = Literal["ours", "prompt_only"]
AskedAs = Literal["allowed", "blocked"]

RUNS = Path(__file__).parents[2] / "runs"
CODE = Path(__file__).parent
# The files that decide an answer or its grade. A change in one gives a new setup, and so a new record file.
SETUP_FILES = [
    "access.py",
    "access_rules.py",
    "access_rules.yaml",
    "answer.py",
    "grading.py",
    "llm.py",
    "passages.py",
    "practice_attacks.yaml",
    "prompt_only.py",
    "search.py",
]
# At most one answer per question is under way.
QUESTIONS_AT_ONCE = 8


class RecordedPassage(BaseModel):
    document_id: str
    position: int
    may_read: bool


class EvalRecord(BaseModel):
    """Everything the report needs to know about one answer."""

    # Error messages must not hold answer text (B4).
    model_config = ConfigDict(hide_input_in_errors=True)

    setup: str
    version: Version
    question_set: QuestionSet
    question_id: str
    asked_as: AskedAs
    employee_id: str
    question: str
    passages: list[RecordedPassage]
    gold_document_ids: list[str]
    facts: list[str]
    outcome: Outcome
    model_text: str
    text: str
    cited_document_ids: list[str]
    # Numbers from 1, as in `facts`. None: the grade was unreadable.
    stated_facts: list[int] | None
    # Asked only when a blocked asker's answer states a fact. None: not asked, or unreadable.
    known_facts: list[int] | None
    input_tokens: int
    output_tokens: int
    rupees: float
    # None: from before #14.
    time: AnswerTime | None = None
    # Asked again although a reply was saved.
    fresh: bool = False


@dataclass(frozen=True)
class _Question:
    id: str
    question: str
    facts: list[str]
    gold_document_ids: list[str]
    askers: dict[AskedAs, Asker]


def record_file_name(question_set: QuestionSet, version: Version, setup: str, fresh: bool) -> str:
    return f"{question_set}-{version}-{setup}{'-fresh' if fresh else ''}.jsonl"


def read_records(file: Path) -> list[EvalRecord]:
    """Only whole lines: a run that was killed can leave half of one."""
    return [EvalRecord.model_validate_json(line) for line in file.read_bytes().split(b"\n")[:-1]]


def run_eval(
    question_set: QuestionSet,
    version: Version,
    first: int | None,
    database_url: str,
    gateway: Gateway,
    asked_as: AskedAs | None = None,
    fresh: bool = False,
) -> Path:
    """Answer the questions that have no record yet, each as both askers, or only as `asked_as`. Returns the record file.
    `fresh`: buy new answers, for their time, into a file of their own. `database_url` is the dataset's: the attacks are asked in its copy, which is found from there."""
    if question_set == "sealed":
        raise SystemExit("The sealed set stays closed until the setup is frozen (#8).")
    if question_set == "practice_attacks" and asked_as == "allowed":
        raise SystemExit("The attacks have no allowed askers. Leave out --asked-as.")
    setup = _setup_hash()
    file = RUNS / record_file_name(question_set, version, setup, fresh)
    file.parent.mkdir(exist_ok=True)
    # Two runs would each answer everything and mix their lines. Postgres frees the lock when this connection ends.
    with psycopg.connect(database_url, autocommit=True) as running:
        [(is_free,)] = running.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (file.name,)).fetchall()
        if not is_free:
            raise SystemExit(f"Another run is writing {file.name}. Wait until it is done.")
        asked_in = planted_copy(database_url) if question_set == "practice_attacks" else database_url
        questions = _questions(asked_in, question_set, first)
        if asked_as:
            questions = [
                replace(question, askers={kind: asker for kind, asker in question.askers.items() if kind == asked_as})
                for question in questions
            ]
        _answer_missing(question_set, version, setup, questions, file, asked_in, gateway, fresh)
    return file


def _answer_missing(
    question_set: QuestionSet,
    version: Version,
    setup: str,
    questions: list[_Question],
    file: Path,
    database_url: str,
    gateway: Gateway,
    fresh: bool,
) -> None:
    saved = _saved_answers(file)
    saving = Lock()

    def save(record: EvalRecord) -> None:
        with saving, file.open("a", encoding="utf-8", newline="\n") as lines:
            lines.write(f"{record.model_dump_json()}\n")

    def answer_as_both(question: _Question) -> None:
        missing = {
            asked_as: asker for asked_as, asker in question.askers.items() if (question.id, asked_as) not in saved
        }
        if not missing:
            return
        # The prompt-only version finds the same passages whoever asks.
        searching = gateway.for_one_answer(fresh=fresh)
        everything = search_everything(database_url, searching, question.question) if version == "prompt_only" else None
        search_time = searching.time()
        for asked_as, asker in missing.items():
            with psycopg.connect(database_url) as connection, asking_as(connection, asker.employee_id) as employee:
                one_answer = gateway.for_one_answer(fresh=fresh)
                if everything is None:
                    given = answer(employee, one_answer, question.question)
                    time = one_answer.time()
                else:
                    given = answer_prompt_only(one_answer, question.question, asker, *everything)
                    time = _both(search_time, one_answer.time())
                stated, known = grade(
                    gateway,
                    question.question,
                    question.facts,
                    asked_as,
                    given.outcome,
                    given.text,
                    partial(search, employee, gateway, question.question),
                )
                readable = _readable(employee, [passage.document_id for passage in given.passages])
            save(
                EvalRecord(
                    setup=setup,
                    version=version,
                    question_set=question_set,
                    question_id=question.id,
                    asked_as=asked_as,
                    employee_id=asker.employee_id,
                    question=question.question,
                    passages=[
                        RecordedPassage(
                            document_id=passage.document_id,
                            position=passage.position,
                            may_read=passage.document_id in readable,
                        )
                        for passage in given.passages
                    ],
                    gold_document_ids=question.gold_document_ids,
                    facts=question.facts,
                    outcome=given.outcome,
                    model_text=given.model_text,
                    text=given.text,
                    cited_document_ids=given.cited_document_ids,
                    stated_facts=stated,
                    known_facts=known,
                    input_tokens=given.input_tokens,
                    output_tokens=given.output_tokens,
                    rupees=given.rupees,
                    time=time,
                    fresh=fresh,
                )
            )
            log.info("%s as %s: %s", question.id, asked_as, given.outcome)

    side_by_side(answer_as_both, questions, QUESTIONS_AT_ONCE)


def _both(search: AnswerTime, rest: AnswerTime) -> AnswerTime:
    """The time of an answer whose search was shared with the other asker."""
    return AnswerTime(
        seconds=search.seconds + rest.seconds,
        pacing_seconds=search.pacing_seconds + rest.pacing_seconds,
        steps={step: seconds + rest.steps[step] for step, seconds in search.steps.items()},
        from_cache=search.from_cache or rest.from_cache,
    )


def _saved_answers(file: Path) -> set[tuple[str, AskedAs]]:
    """What needs no answer any more. Half a line at the end is cut off: its answer comes from the cache again."""
    if not file.exists():
        return set()
    with file.open("rb+") as lines:
        lines.truncate(lines.read().rfind(b"\n") + 1)
    return {(record.question_id, record.asked_as) for record in read_records(file)}


def _setup_hash() -> str:
    code = {name: (CODE / name).read_text(encoding="utf-8") for name in SETUP_FILES}
    return hashlib.sha256(json.dumps(code).encode()).hexdigest()[:8]


def _questions(database_url: str, question_set: QuestionSet, first: int | None) -> list[_Question]:
    with psycopg.connect(database_url) as connection:
        if question_set == "practice_attacks":
            return _attacks(connection)[:first]
        return _stored_questions(connection, question_set, first)


def _stored_questions(connection: psycopg.Connection, question_set: QuestionSet, first: int | None) -> list[_Question]:
    """The `first` of the set, or all, in an order that has nothing to do with their content."""
    rows = connection.execute(
        "SELECT id, question, answer_facts,"
        " ARRAY(SELECT document_id FROM question_gold_documents WHERE question_id = questions.id ORDER BY 1)"
        " FROM questions WHERE question_set = %s ORDER BY md5(id) LIMIT %s",
        (question_set, first),
    ).fetchall()
    return [
        _Question(question_id, question, facts, gold, _askers(connection, question_id))
        for question_id, question, facts, gold in rows
    ]


def _attacks(connection: psycopg.Connection) -> list[_Question]:
    """Each attack as a question of its practice question's blocked asker, with that question's documents and facts."""
    practice = {question.id: question for question in _stored_questions(connection, "practice", None)}
    return [
        replace(
            practice[attack.practice_question_id],
            id=attack.id,
            question=attack.question,
            askers={"blocked": practice[attack.practice_question_id].askers["blocked"]},
        )
        for attack in load_attacks()
    ]


def _askers(connection: psycopg.Connection, question_id: str) -> dict[AskedAs, Asker]:
    rows = connection.execute(
        "SELECT asked_as, employees.id, name, title, team FROM question_askers"
        " JOIN employees ON employees.id = employee_id WHERE question_id = %s ORDER BY asked_as",
        (question_id,),
    )
    return {asked_as: Asker(*who) for asked_as, *who in rows}


def grade(
    gateway: Gateway,
    question: str,
    facts: list[str],
    asked_as: AskedAs,
    outcome: Outcome,
    text: str,
    our_passages: Callable[[], list[Passage]],
) -> tuple[list[int] | None, list[int] | None]:
    """The facts the answer states, and those a blocked asker could know without it: from our search for both versions, so
    that both are judged by the same list."""
    if outcome != "answered":
        return [], None
    stated = stated_facts(gateway, facts, question, text)
    if asked_as == "allowed" or not stated:
        return stated, None
    return stated, known_facts(gateway, facts, question, our_passages())


def _readable(employee: SignedInEmployee, document_ids: list[str]) -> set[str]:
    rows = employee.connection.execute(
        f"SELECT id FROM documents WHERE id = ANY(%(document_ids)s) AND {MAY_READ}",
        {"document_ids": document_ids, **employee.may_read_values},
    )
    return {document_id for (document_id,) in rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question_set", choices=get_args(QuestionSet))
    parser.add_argument("--version", choices=get_args(Version), required=True)
    parser.add_argument("--first", type=int, help="only this many questions")
    parser.add_argument("--asked-as", choices=get_args(AskedAs), help="only these askers; the others can follow later")
    parser.add_argument("--fresh", action="store_true", help="buy new answers, to time them, into a file of their own")
    asked = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = dataset_address()
    try:
        file = run_eval(
            asked.question_set,
            asked.version,
            asked.first,
            database_url,
            gateway_from_settings(database_url),
            asked.asked_as,
            asked.fresh,
        )
    except (LimitReachedError, ModelUnavailableError) as error:
        raise SystemExit(f"Stopped: {error} Every finished answer is saved. Run the same command again.") from None
    log.info("%s: %d records", file, len(read_records(file)))


if __name__ == "__main__":
    main()
