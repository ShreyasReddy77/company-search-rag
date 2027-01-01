"""The sealed run through the eval's command, on a real Postgres with fake models: when it is refused, what a failure costs, what
is timed, and that a removal comes before its question."""

import json
import math
import re
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
import test_run_eval
from conftest import FakeModels, FakeTime, blocks_sent, given_documents
from test_run_eval import VERSIONS, ModelText, chat

from company_search import access, llm, run_eval
from company_search.access import SignedInEmployee
from company_search.answer import ANSWERING_MODEL
from company_search.grading import GRADING_MODEL
from company_search.llm import Gateway
from company_search.load_dataset import dataset_fingerprint
from company_search.report import score

# The practice questions and the command, as in the tests of the other question sets.
questions = test_run_eval.questions
run = test_run_eval.run

# Gold documents, allowed asker, and the second one with how they ask. In the order in which they are asked.
SEALED: dict[str, tuple[list[str], str, dict[str, str]]] = {
    "s1": (["engineering_page", "handbook"], "engineer", {"removed": "engineer"}),
    "s3": (["handbook"], "sales", {}),
    "s2": (["salary_page"], "people", {"blocked": "engineer"}),
}
DRAWN = [("s1", "removed"), ("s2", "allowed"), ("s2", "blocked")]
ASKED = {
    "ours": [("s1", "allowed"), ("s1", "removed"), ("s2", "allowed"), ("s2", "blocked"), ("s3", "allowed")],
    "prompt_only": DRAWN,
}


@pytest.fixture(scope="module", autouse=True)
def sealed_questions(questions: None, owner: psycopg.Connection) -> None:
    for question_id, (gold, allowed, others) in SEALED.items():
        owner.execute(
            "INSERT INTO questions VALUES (%s, 'basic', %s, '', %s, true, 'sealed', NULL)",
            (question_id, f"What about {question_id}?", ["Fact one.", "Fact two."]),
        )
        for document in gold:
            owner.execute("INSERT INTO question_gold_documents VALUES (%s, %s)", (question_id, document))
        for asked_as, employee in {"allowed": allowed, **others}.items():
            owner.execute("INSERT INTO question_askers VALUES (%s, %s, %s)", (question_id, asked_as, employee))


@pytest.fixture
def freeze(owner: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Freezes the setup and the dataset as they are when it is called."""

    def now() -> None:
        monkeypatch.setattr(run_eval, "FROZEN_SETUP", run_eval.setup_hash())
        monkeypatch.setattr(run_eval, "FROZEN_DATASET", dataset_fingerprint(owner))

    return now


@pytest.fixture
def frozen(freeze: Callable[[], None], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Frozen now, with a draw of its own, and one question at a time."""
    freeze()
    draw = tmp_path / "draw.txt"
    draw.write_text("".join(f"{question_id} {asked_as}\n" for question_id, asked_as in DRAWN), encoding="utf-8")
    monkeypatch.setattr(run_eval, "PROMPT_ONLY_DRAW", draw)
    monkeypatch.setattr(run_eval, "QUESTIONS_AT_ONCE", 1)


def saved(folder: Path) -> list[run_eval.EvalRecord]:
    (file,) = folder.iterdir()
    return sorted(run_eval.read_records(file), key=lambda record: (record.question_id, record.asked_as))


def who(records: list[run_eval.EvalRecord]) -> list[tuple[str, str]]:
    return [(record.question_id, record.asked_as) for record in records]


def questions_answered(models: FakeModels) -> list[str]:
    """The question of each answer that was asked for, in order."""
    return re.findall(
        r"What about (\w+)\?", " ".join(blocks_sent(asked)[1] for asked in models.asked_of(ANSWERING_MODEL))
    )


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE documents SET content = 'Changed.' WHERE id = 'handbook'",
        "UPDATE documents SET source = 'slack' WHERE id = 'handbook'",
        "UPDATE documents SET path = 'another/file' WHERE id = 'handbook'",
        # A visitor's note.
        (
            "INSERT INTO documents (id, source, path, title, content, restricted, visitor_id, expires_at)"
            " VALUES ('note', 'note', '', '', '', false, 'a visitor', now())"
        ),
        "DELETE FROM document_readers WHERE document_id = 'handbook' AND employee_id = 'sales'",
        "UPDATE passages SET content = 'Changed.' WHERE document_id = 'handbook'",
        "UPDATE passages SET embedding = NULL WHERE document_id = 'handbook'",
        "UPDATE questions SET question = 'Changed?' WHERE id = 's1'",
        "DELETE FROM question_gold_documents WHERE question_id = 's1' AND document_id = 'handbook'",
        "UPDATE question_askers SET employee_id = 'sales' WHERE question_id = 's1' AND asked_as = 'removed'",
        "UPDATE employees SET title = 'Changed' WHERE id = 'sales'",
    ],
)
def test_any_change_to_the_dataset_is_another_dataset(
    run: Callable[..., Path], owner: psycopg.Connection, change: str
) -> None:
    before = dataset_fingerprint(owner)
    with owner.transaction(force_rollback=True):
        assert owner.execute(change).rowcount == 1
        assert dataset_fingerprint(owner) != before
    assert dataset_fingerprint(owner) == before


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("refused", [{"answer": (401, {})}, {"stated": (401, {})}], ids=["answer", "grade"])
def test_a_wrong_key_stops_before_a_sealed_question(
    run: Callable[..., Path],
    frozen: None,
    models: FakeModels,
    tmp_path: Path,
    version: str,
    refused: dict[str, ModelText],
) -> None:
    models.chat = chat(**refused)
    with pytest.raises(SystemExit, match="answered HTTP 401"):
        run("sealed", "--version", version)
    assert questions_answered(models) == ["q3"]
    assert [*(tmp_path / "runs").iterdir()] == []


def test_every_start_asks_the_provider_anew(run: Callable[..., Path], frozen: None, models: FakeModels) -> None:
    """The reply to the practice question is among the calls that the run before left. Taken from there, it would say nothing
    about today's key."""
    run("sealed", "--version", "prompt_only")
    models.asked.clear()
    models.chat = chat(answer=(401, {}))
    with pytest.raises(SystemExit, match="answered HTTP 401"):
        run("sealed", "--version", "ours")
    assert questions_answered(models) == ["q3"]


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("failure", ["search", "answer", "database"])
def test_a_failed_try_is_asked_again_and_stays_in_the_record(
    run: Callable[..., Path],
    frozen: None,
    models: FakeModels,
    owner: psycopg.Connection,
    version: str,
    failure: str,
) -> None:
    write = models.chat

    def fail_to_search(model: str) -> None:
        if model == llm.RERANK_MODEL and "s2" in models.asked_of(model)[-1]["query"]:
            models.next.append((500, {}))

    def fail_to_answer(asked: dict[str, Any]) -> ModelText:
        if asked["model"] == ANSWERING_MODEL and "about s2?" in json.dumps(asked):
            if failure == "answer":
                return 500, {}
            # The paid reply still arrives and is saved, on a connection of the gateway's own.
            owner.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE datname = current_database() AND state = 'idle in transaction'"
            )
        return write(asked)

    if failure == "search":
        models.before_reply = fail_to_search
    else:
        models.chat = fail_to_answer
    with pytest.raises(psycopg.OperationalError if failure == "database" else SystemExit):
        run("sealed", "--version", version)
    models.before_reply, models.chat = lambda _: None, write
    models.asked.clear()
    records = saved(run("sealed", "--version", version))
    assert who(records) == ASKED[version]
    assert {(record.stage, record.outcome) for record in records} == {("graded", "answered")}
    failed = [record for record in records if record.failed_tries]
    assert [(*one, record.failed_tries) for one, record in zip(who(failed), failed, strict=True)] == [
        ("s2", "allowed", 1)
    ]
    assert Counter(questions_answered(models))["s2"] == (1 if failure == "database" else 2)
    if version == "ours":
        seconds = score(records).seconds
        assert (len(seconds), seconds.count(math.inf)) == (5, 1)


def test_every_sealed_answer_of_ours_is_timed(run: Callable[..., Path], frozen: None, models: FakeModels) -> None:
    records = saved(run("sealed", "--version", "ours"))
    assert who(records) == ASKED["ours"]
    assert [record.time and record.time.from_cache for record in records] == [False] * 5
    seconds = score(records).seconds
    assert len(seconds) == 5 and math.inf not in seconds
    # With nothing left to ask, no practice question is bought either.
    models.asked.clear()
    run("sealed", "--version", "ours")
    assert models.asked == []


def test_the_prompt_only_version_gets_only_the_drawn_questions(
    run: Callable[..., Path], frozen: None, models: FakeModels
) -> None:
    assert who(saved(run("sealed", "--version", "prompt_only"))) == DRAWN
    assert questions_answered(models) == ["q3", "s1", "s2", "s2"]


def test_the_draw_is_100() -> None:
    lines = run_eval.PROMPT_ONLY_DRAW.read_text(encoding="utf-8").splitlines()
    assert len({*lines}) == len(lines)
    assert Counter(line.split()[1] for line in lines) == {"allowed": 70, "blocked": 15, "removed": 15}


@pytest.mark.parametrize("version", VERSIONS)
def test_a_removal_question_is_asked_after_access_is_gone(
    run: Callable[..., Path],
    frozen: None,
    models: FakeModels,
    gateway: Gateway,
    fake_time: FakeTime,
    owner: psycopg.Connection,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    version: run_eval.Version,
) -> None:
    gold = SEALED["s1"][0]

    def remove_slowly(employee: SignedInEmployee, document_id: str) -> bool:
        fake_time.now += timedelta(minutes=1)
        return access.remove_access(employee, document_id)

    monkeypatch.setattr(run_eval, "remove_access", remove_slowly)
    records = saved(run_eval.run_eval("sealed", version, None, database_url, gateway).parent)
    [removed] = [record for record in records if record.asked_as == "removed"]
    may_read = {passage.document_id: passage.may_read for passage in removed.passages}
    asked = [one for one in models.asked_of(ANSWERING_MODEL) if "about s1?" in blocks_sent(one)[1]][-1]
    if version == "ours":
        assert not {*gold} & {*may_read, *given_documents(asked)}
    else:
        assert [may_read[document] for document in gold] == [False, False]
        labels = dict(re.findall(r'title="Title of (\w+)" may_be_read_by="([^"]*)"', blocks_sent(asked)[0]))
        assert [labels[document] for document in gold] == ["nobody", "every employee except contractor and engineer"]
    # What they could know is looked up after the removal too.
    graded = [str(one["messages"]) for one in models.asked_of(GRADING_MODEL) if "about s1?" in str(one["messages"])]
    [known] = [text for text in graded if "<answer>" not in text]
    assert re.findall(r"Marker-(\w+)\.", known) == ["shared_page"]
    assert removed.time and removed.time.seconds == 0
    assert owner.execute("SELECT count(*) FROM sandbox_changes").fetchone() == (0,)


def test_a_removal_that_does_not_work_stops_the_run(
    run: Callable[..., Path], freeze: Callable[[], None], frozen: None, owner: psycopg.Connection, tmp_path: Path
) -> None:
    lost = ("handbook", "engineer")
    owner.execute("DELETE FROM document_readers WHERE document_id = %s AND employee_id = %s", lost)
    try:
        freeze()
        with pytest.raises(RuntimeError, match="s1: handbook could not be taken away"):
            run("sealed", "--version", "ours")
    finally:
        owner.execute("INSERT INTO document_readers VALUES (%s, %s)", lost)
    assert ("s1", "removed") not in who(saved(tmp_path / "runs"))
