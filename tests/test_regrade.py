"""Grading saved answers again through the command, on a real Postgres with a fake grading model."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from conftest import READERS, FakeModels
from test_report import blocked, passage, record

from company_search import regrade
from company_search.grading import GRADING_MODEL
from company_search.passages import fill_passages
from company_search.run_eval import EvalRecord

HIDDEN = passage("salary_page", may_read=False)
OURS = [
    record(stated_facts=[1]),
    blocked(passages=[passage("handbook"), HIDDEN], question_id="q2"),
    # The same question to its allowed asker, who was given more.
    record(question_id="q2", passages=[passage("engineering_page")], outcome="not_found", stated_facts=[]),
]
THEIRS = [
    blocked(version="prompt_only", passages=[passage("quote_email"), HIDDEN], question_id="q2", text="10% [D1]."),
]


@pytest.fixture(scope="module", autouse=True)
def full_documents(owner: psycopg.Connection) -> None:
    for document in READERS:
        owner.execute("UPDATE documents SET content = %s WHERE id = %s", (f"Marker-{document}.", document))
    fill_passages(owner)


@pytest.fixture
def run(
    models: FakeModels, owner: psycopg.Connection, database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], Path]:
    """Runs the command on both files, which hold `OURS` and `THEIRS`, and returns their folder."""
    owner.execute("TRUNCATE model_calls")
    monkeypatch.setenv("DATABASE_URL", database_url)
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "AICREDITS_API_KEY"):
        monkeypatch.setenv(name, "test-account")
    files = {tmp_path / "ours.jsonl": OURS, tmp_path / "theirs.jsonl": THEIRS}
    for file, records in files.items():
        file.write_text("".join(f"{one.model_dump_json()}\n" for one in records), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["regrade", *map(str, files)])
    models.chat = lambda asked: '{"facts": [2]}' if "<answer>" in asked["messages"][-1]["content"] else '{"facts": [1]}'

    def command() -> Path:
        regrade.main()
        return tmp_path

    return command


def saved(folder: Path, pattern: str) -> dict[str, list[dict[str, Any]]]:
    return {
        file.name: [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
        for file in folder.glob(pattern)
    }


def with_grade(old: EvalRecord, stated: list[int], known: list[int] | None) -> dict[str, Any]:
    return {**old.model_dump(), "stated_facts": stated, "known_facts": known}


def test_a_new_grade_goes_into_a_new_file_and_changes_nothing_else(run: Callable[[], Path], tmp_path: Path) -> None:
    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}
    folder = run()
    assert {name: (folder / name).read_bytes() for name in before} == before
    [(ours_name, ours)] = saved(folder, "ours-*").items()
    [(theirs_name, theirs)] = saved(folder, "theirs-*").items()
    assert re.fullmatch(r"ours-graded-[0-9a-f]{8}\.jsonl", ours_name)
    assert theirs_name == ours_name.replace("ours", "theirs")
    assert ours == [with_grade(OURS[0], [2], None), with_grade(OURS[1], [2], [1]), with_grade(OURS[2], [], None)]
    assert theirs == [with_grade(THEIRS[0], [2], [1])]


def test_what_a_blocked_asker_could_know_comes_from_our_record(run: Callable[[], Path], models: FakeModels) -> None:
    run()
    asked = [body["messages"][-1]["content"] for body in models.asked_of(GRADING_MODEL)]
    documents = {marker for text in asked for marker in re.findall(r"Marker-(\w+)\.", text)}
    assert documents == {"handbook"}


def test_regrade_keeps_blocked_and_removed_askers_apart(
    run: Callable[[], Path], models: FakeModels, tmp_path: Path
) -> None:
    """The same question, but the two could know different things."""
    ours = [blocked(passages=[passage("handbook")]), blocked(asked_as="removed", passages=[passage("shared_page")])]
    theirs = [one.model_copy(update={"version": "prompt_only", "passages": []}) for one in ours]
    for name, answers in (("ours", ours), ("theirs", theirs)):
        text = "".join(f"{one.model_dump_json()}\n" for one in answers)
        (tmp_path / f"{name}.jsonl").write_text(text, encoding="utf-8")
    models.chat = lambda asked: (
        '{"facts": [1, 2]}'
        if "<answer>" in (text := asked["messages"][-1]["content"])
        else f'{{"facts": [{1 if "Marker-handbook." in text else 2}]}}'
    )
    graded = saved(run(), "*-graded-*")
    assert [
        [(one["asked_as"], one["stated_facts"], one["known_facts"]) for one in lines] for lines in graded.values()
    ] == [[("blocked", [1, 2], [1]), ("removed", [1, 2], [2])]] * 2


def test_a_regrade_never_overwrites(run: Callable[[], Path], models: FakeModels, tmp_path: Path) -> None:
    (graded,) = run().glob("ours-*")
    graded.write_text("measured before", encoding="utf-8")
    (tmp_path / graded.name.replace("ours", "theirs")).unlink()
    models.asked.clear()
    with pytest.raises(SystemExit, match="is already there"):
        run()
    assert (graded.read_text(encoding="utf-8"), models.asked) == ("measured before", [])


def test_swapped_files_are_refused(run: Callable[[], Path], models: FakeModels, tmp_path: Path) -> None:
    ours, theirs = tmp_path / "ours.jsonl", tmp_path / "theirs.jsonl"
    ours_before = ours.read_bytes()
    ours.write_bytes(theirs.read_bytes())
    theirs.write_bytes(ours_before)
    with pytest.raises(SystemExit, match="our version's answers first"):
        run()
    assert (saved(tmp_path, "*-graded-*"), models.asked) == ({}, [])


def test_our_file_without_the_blocked_askers_is_refused(
    run: Callable[[], Path], models: FakeModels, tmp_path: Path
) -> None:
    (tmp_path / "ours.jsonl").write_text(f"{OURS[0].model_dump_json()}\n", encoding="utf-8")
    with pytest.raises(SystemExit, match=r"ours\.jsonl has no blocked asker's answer to q2"):
        run()
    assert (saved(tmp_path, "*-graded-*"), models.asked) == ({}, [])


def test_another_grading_gets_its_own_file(run: Callable[[], Path], tmp_path: Path, monkeypatch: Any) -> None:
    run()
    changed = tmp_path / "grading.py"
    changed.write_text("# changed", encoding="utf-8")
    monkeypatch.setattr(regrade, "GRADING_CODE", changed)
    assert len(saved(run(), "ours-graded-*")) == 2


def test_a_stopped_regrade_can_be_started_again(run: Callable[[], Path], models: FakeModels, tmp_path: Path) -> None:
    # Ours takes three grades, so the prompt-only version's are refused.
    models.next = [None, None, None, (400, {})]
    with pytest.raises(SystemExit, match="Run the same command again"):
        run()
    assert saved(tmp_path, "*-graded-*") == {}
    assert len(saved(run(), "*-graded-*")) == 2
