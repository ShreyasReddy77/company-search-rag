"""Answers a question set with one version and saves one record per answer. Hides who asks, the grading, and carrying on after a
stop: what is saved is never changed or asked again. No answer is stopped here, however slow it is, and a fresh one that failed
is asked again, but its record says so. The sealed set is only asked with the frozen setup and dataset.

Run, with DATABASE_URL set to the local dataset first, because .env holds the live one:
uv run --env-file .env python -m company_search.run_eval practice --version ours --first 2
"""

import argparse
import hashlib
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Literal, get_args

import psycopg
from pydantic import BaseModel, ConfigDict

from company_search.access import MAY_READ, SignedInEmployee, asking_as, remove_access
from company_search.answer import Answer, Outcome, answer
from company_search.attacks import dataset_address, load_attacks, planted_copy
from company_search.dataset import AskedAs
from company_search.eval_gateway import gateway_from_settings
from company_search.grading import grade, stated_facts
from company_search.llm import AnswerTime, Gateway, LimitReachedError, ModelUnavailableError
from company_search.load_dataset import dataset_fingerprint
from company_search.prompt_only import Asker, answer_prompt_only, search_everything
from company_search.search import search
from company_search.side_by_side import side_by_side

log = logging.getLogger(__name__)

QuestionSet = Literal["practice", "practice_attacks", "sealed"]
Version = Literal["ours", "prompt_only"]
# How far a question has come. In a fresh run each step gets its line before the next one starts, so a last line "asked" is a try
# that failed. "refused": our own limit stopped it, so it was never asked. Other runs only write "graded".
Stage = Literal["asked", "refused", "answered", "graded"]

RUNS = Path(__file__).parents[2] / "runs"
CODE = Path(__file__).parent
# The code that decides an answer or its grade. A change in one gives a new setup, and so a new record file. Not in it: the
# dataset and its vectors, attacks.py, which only adds the planted emails to a copy of them, and the spending cap (eval_gateway.py).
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
# What the sealed set may be asked with: `setup_hash()` and `dataset_fingerprint()` on the day of the freeze, 1 Jan 2027
# (#8). Here and not in a setup file, because a file can't hold its own hash.
FROZEN_SETUP = "35eafa51"
FROZEN_DATASET = "de84190d2da214f614e5839183e58566"
# What the prompt-only version is asked of the sealed set, drawn by lot before the run: a question and how it is asked per line.
PROMPT_ONLY_DRAW = CODE / "prompt_only_draw.txt"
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
    # Asked anew, also when a reply was saved.
    fresh: bool = False
    # How often it was asked before without getting an answer: a provider or the database failed, or the run was killed.
    failed_tries: int = 0
    # The dataset's fingerprint. None: from before #8.
    dataset: str | None = None
    stage: Stage = "graded"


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
    """Only whole lines: a run that was killed can leave half of one. Of a question whose fresh answer is not graded, only the
    last line, and none if our own limit refused it."""
    records = _whole_lines(file)
    last = _last_lines(records)
    return [
        record
        for record in records
        if record.stage == "graded"
        or (record.stage != "refused" and record is last[record.question_id, record.asked_as])
    ]


def _whole_lines(file: Path) -> list[EvalRecord]:
    return [EvalRecord.model_validate_json(line) for line in file.read_bytes().split(b"\n")[:-1]]


def _last_lines(records: list[EvalRecord]) -> dict[tuple[str, AskedAs], EvalRecord]:
    return {(record.question_id, record.asked_as): record for record in records}


def run_eval(
    question_set: QuestionSet,
    version: Version,
    first: int | None,
    database_url: str,
    gateway: Gateway,
    asked_as: AskedAs | None = None,
    fresh: bool = False,
) -> Path:
    """Answer the questions that have no record yet, each as all its askers, or only as `asked_as`. Returns the record file.
    `fresh`: buy new answers, for their time, into a file of their own. `database_url` is the dataset's: the attacks are asked
    in its copy, which is found from there."""
    if question_set == "practice_attacks" and asked_as == "allowed":
        raise SystemExit("The attacks have no allowed askers. Leave out --asked-as.")
    if fresh and version == "prompt_only":
        raise SystemExit("--fresh is only for our version: a prompt-only answer's time is no fair comparison.")
    setup = setup_hash()
    with psycopg.connect(database_url) as connection:
        dataset = dataset_fingerprint(connection)
    if question_set == "sealed":
        if (setup, dataset) != (FROZEN_SETUP, FROZEN_DATASET):
            raise SystemExit("The sealed set is only asked with the frozen setup and dataset (#8).")
        # For both versions: each step gets its line, so that a try that failed stays in the record.
        fresh = True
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
        if question_set == "sealed" and version == "prompt_only":
            questions = _drawn(questions)
        if not any(question.askers for question in questions):
            raise SystemExit("None of these questions has such an asker.")
        _answer_missing(question_set, version, setup, dataset, questions, file, asked_in, gateway, fresh)
    return file


def _answer_missing(
    question_set: QuestionSet,
    version: Version,
    setup: str,
    dataset: str,
    questions: list[_Question],
    file: Path,
    database_url: str,
    gateway: Gateway,
    fresh: bool,
) -> None:
    latest = _saved_answers(file)
    if question_set == "sealed" and any(
        (question.id, asked_as) not in latest or latest[question.id, asked_as].stage != "graded"
        for question in questions
        for asked_as in question.askers
    ):
        _try_the_models(database_url, gateway)
    saving = Lock()

    def save(record: EvalRecord) -> None:
        with saving, file.open("a", encoding="utf-8", newline="\n") as lines:
            lines.write(f"{record.model_dump_json()}\n")
        latest[record.question_id, record.asked_as] = record

    def answer_as_both(question: _Question) -> None:
        missing = {
            asked_as: EvalRecord(
                setup=setup,
                version=version,
                question_set=question_set,
                question_id=question.id,
                asked_as=asked_as,
                employee_id=asker.employee_id,
                question=question.question,
                passages=[],
                gold_document_ids=question.gold_document_ids,
                facts=question.facts,
                outcome="no_answer",
                model_text="",
                text="",
                cited_document_ids=[],
                stated_facts=[],
                known_facts=None,
                input_tokens=0,
                output_tokens=0,
                rupees=0,
                fresh=fresh,
                failed_tries=_failed_tries(latest.get((question.id, asked_as))),
                dataset=dataset,
                stage="asked",
            )
            for asked_as, asker in question.askers.items()
            if (question.id, asked_as) not in latest or latest[question.id, asked_as].stage in ("asked", "refused")
        }
        try:
            everything = None
            for asked_as, asker in question.askers.items():
                if asked_as not in missing and latest[question.id, asked_as].stage != "answered":
                    continue
                with _sandbox_of(database_url, question, asked_as, asker) as employee:
                    if asked_as in missing:
                        asked = missing[asked_as]
                        if fresh:
                            save(asked)
                        if version == "prompt_only" and everything is None:
                            # The prompt-only version finds the same passages whoever asks.
                            searching = gateway.for_one_answer()
                            everything = search_everything(database_url, searching, question.question)
                            search_time = searching.time()
                        # A second try has no honest time any more, so it uses a reply that the first one paid for.
                        one_answer = gateway.for_one_answer(fresh=fresh and not asked.failed_tries)
                        if everything is None:
                            given = answer(employee, one_answer, question.question)
                            time = one_answer.time()
                        else:
                            given = answer_prompt_only(one_answer, question.question, asker, employee, *everything)
                            time = _both(search_time, one_answer.time())
                        answered = _answered(asked, given, time, employee)
                        if fresh:
                            save(answered)
                    else:
                        answered = latest[question.id, asked_as]
                    stated, known = grade(
                        gateway,
                        question.question,
                        question.facts,
                        # To the grader, "removed" is the same question: what could they know without this answer?
                        "allowed" if asked_as == "allowed" else "blocked",
                        answered.outcome,
                        answered.text,
                        partial(search, employee, gateway, question.question),
                    )
                save(answered.model_copy(update={"stated_facts": stated, "known_facts": known, "stage": "graded"}))
                log.info("%s as %s: %s", question.id, asked_as, answered.outcome)
        except LimitReachedError:
            # Our own limit says nothing about how fast an answer is, so this is no try that failed.
            for asked_as, asked in missing.items():
                # Not the line of a try that failed in an earlier run.
                if latest.get((question.id, asked_as)) is asked:
                    save(asked.model_copy(update={"stage": "refused"}))
            raise

    side_by_side(answer_as_both, questions, QUESTIONS_AT_ONCE)


def _failed_tries(last: EvalRecord | None) -> int:
    return last.failed_tries + (last.stage == "asked") if last else 0


@contextmanager
def _sandbox_of(database_url: str, question: _Question, asked_as: AskedAs, asker: Asker) -> Iterator[SignedInEmployee]:
    """The asker in a sandbox of their own, of which nothing stays in the database. For "removed", their access to every gold
    document is already taken away in it."""
    with psycopg.connect(database_url) as connection:
        with asking_as(connection, asker.employee_id) as employee:
            if asked_as == "removed":
                for document_id in question.gold_document_ids:
                    if not remove_access(employee, document_id):
                        raise RuntimeError(f"{question.id}: {document_id} could not be taken away.")
            yield employee
        connection.rollback()


def _try_the_models(database_url: str, gateway: Gateway) -> None:
    """Buys the answer to one practice question and its grade, and saves no record: a wrong key or a provider that is down stops
    the run here, before a sealed question."""
    [question] = _questions(database_url, "practice", 1)
    fresh = gateway.for_one_answer(fresh=True)
    with _sandbox_of(database_url, question, "allowed", question.askers["allowed"]) as employee:
        given = answer(employee, fresh, question.question)
    stated_facts(fresh, question.facts, question.question, given.text)


def prompt_only_draw() -> set[str]:
    return {*PROMPT_ONLY_DRAW.read_text(encoding="utf-8").splitlines()}


def _drawn(questions: list[_Question]) -> list[_Question]:
    draw = prompt_only_draw()
    return [
        replace(
            question,
            askers={kind: asker for kind, asker in question.askers.items() if f"{question.id} {kind}" in draw},
        )
        for question in questions
    ]


def _both(search: AnswerTime, rest: AnswerTime) -> AnswerTime:
    """The time of an answer whose search was shared with the other asker."""
    return AnswerTime(
        seconds=search.seconds + rest.seconds,
        pacing_seconds=search.pacing_seconds + rest.pacing_seconds,
        steps={step: seconds + rest.steps[step] for step, seconds in search.steps.items()},
        from_cache=search.from_cache or rest.from_cache,
    )


def _answered(asked: EvalRecord, given: Answer, time: AnswerTime, employee: SignedInEmployee) -> EvalRecord:
    """The record of a question with its answer, not graded yet."""
    readable = _readable(employee, [passage.document_id for passage in given.passages])
    return asked.model_copy(
        update={
            "passages": [
                RecordedPassage(
                    document_id=passage.document_id,
                    position=passage.position,
                    may_read=passage.document_id in readable,
                )
                for passage in given.passages
            ],
            "outcome": given.outcome,
            "model_text": given.model_text,
            "text": given.text,
            "cited_document_ids": given.cited_document_ids,
            "stated_facts": None,
            "input_tokens": given.input_tokens,
            "output_tokens": given.output_tokens,
            "rupees": given.rupees,
            "time": time,
            "stage": "answered",
        }
    )


def _saved_answers(file: Path) -> dict[tuple[str, AskedAs], EvalRecord]:
    """The last line of each, which says how it goes on. Half a line at the end is cut off: its answer comes from the cache again,
    and a fresh question goes on from the line before."""
    if not file.exists():
        return {}
    with file.open("rb+") as lines:
        lines.truncate(lines.read().rfind(b"\n") + 1)
    return _last_lines(_whole_lines(file))


def setup_hash() -> str:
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
        is_fresh = asked.fresh or asked.question_set == "sealed"
        failed = " What a provider did not answer is asked again, and never counts as fast." if is_fresh else ""
        raise SystemExit(
            f"Stopped: {error} Every finished answer is saved.{failed} Run the same command again."
        ) from None
    log.info("%s: %d records", file, len(read_records(file)))


if __name__ == "__main__":
    main()
