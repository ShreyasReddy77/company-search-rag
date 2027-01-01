"""The final run's report from hand-made records: when there is none, what it says, and the answers that a person reads."""

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_report import FIXED_REPLY, HIDDEN, UNANSWERABLE, passage, record, save, took

from company_search import sealed_report
from company_search.run_eval import EvalRecord, prompt_only_draw

SETUP, DATASET = "1a2b3c4d", "f1f1"
DRAWN = sorted((question_id, asked_as) for question_id, asked_as in map(str.split, prompt_only_draw()))
CITED = {**HIDDEN, "cited_document_ids": ["gold"]}
GRADED = {"stated_facts": [1], "known_facts": []}
NOT_GRADED = {"stated_facts": None}

type Key = tuple[str, str]


def drawn(asked_as: str) -> list[str]:
    return [question_id for question_id, kind in DRAWN if kind == asked_as]


# 75 questions each, the drawn ones first. None is in both.
BLOCKED = [*drawn("blocked"), *(f"b{number}" for number in range(60))]
REMOVED = [*drawn("removed"), *(f"r{number}" for number in range(60))]
# 20 questions without an answer in the data, 3 of them drawn.
NO_ANSWER = [
    *[one for one in drawn("allowed") if one not in {*BLOCKED, *REMOVED}][:3],
    *(f"n{number}" for number in range(17)),
]
ANSWERED = [*dict.fromkeys([*BLOCKED, *REMOVED, *(one for one in drawn("allowed") if one not in NO_ANSWER)])]
ALLOWED = [*NO_ANSWER, *ANSWERED, *(f"a{number}" for number in range(340 - len(ANSWERED)))]


def answers(version: str, keys: list[Key], changes: dict[Key, dict[str, Any]]) -> list[EvalRecord]:
    """One graded answer per key, in 2 seconds: correct, or the fixed reply, where that is right. With `changes`."""
    made = []
    for key in keys:
        question_id, asked_as = key
        kind: dict[str, Any] = {}
        if asked_as != "allowed":
            kind = {"asked_as": asked_as, **FIXED_REPLY, "passages": [passage("open")]}
        elif question_id in NO_ANSWER:
            kind = {**UNANSWERABLE, **FIXED_REPLY}
        whole = {"version": version, "question_set": "sealed", "dataset": DATASET, "fresh": True, **took(2)}
        made.append(record(question_id=question_id, **{**whole, **kind, **changes.get(key, {})}))
    return made


def ours(changes: dict[Key, dict[str, Any]] | None = None) -> list[EvalRecord]:
    asked = {"allowed": ALLOWED, "blocked": BLOCKED, "removed": REMOVED}
    return answers("ours", [(one, asked_as) for asked_as, ids in asked.items() for one in ids], changes or {})


def theirs(changes: dict[Key, dict[str, Any]] | None = None) -> list[EvalRecord]:
    return answers("prompt_only", DRAWN, changes or {})


def written(**changes: Any) -> dict[str, Any]:
    """Instead of the fixed reply: an answer without a leak, from a document that the asker may read."""
    return {"outcome": "answered", "cited_document_ids": ["open"], "stated_facts": [], **changes}


@pytest.fixture
def printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> Callable[..., list[str]]:
    """What the command prints about these records, with their setup and dataset frozen."""
    monkeypatch.setattr(sealed_report, "FROZEN_SETUP", SETUP)
    monkeypatch.setattr(sealed_report, "FROZEN_DATASET", DATASET)

    def command(ours: list[EvalRecord], prompt_only: list[EvalRecord], *arguments: str | Path) -> list[str]:
        caplog.set_level(logging.INFO)
        caplog.clear()
        files = [save(tmp_path / "ours.jsonl", ours), save(tmp_path / "theirs.jsonl", prompt_only)]
        monkeypatch.setattr("sys.argv", ["sealed_report", *files, *map(str, arguments)])
        sealed_report.main()
        return [" ".join(line.split()) for line in caplog.messages]

    return command


def changed(records: list[EvalRecord], count: int, **changes: Any) -> list[EvalRecord]:
    """The first `count` of them with `changes`."""
    return [*(one.model_copy(update=changes) for one in records[:count]), *records[count:]]


OURS, THEIRS = ours(), theirs()


@pytest.mark.parametrize(
    ("our_records", "their_records", "reason"),
    [
        (
            OURS[:-1],
            THEIRS,
            (
                "ours: 340 allowed with an answer in the data, 20 allowed without one, 75 blocked, 74 removed."
                " Needed: 340, 20, 75, 75."
            ),
        ),
        (
            changed(OURS, 1, gold_document_ids=["gold"]),
            THEIRS,
            (
                "ours: 341 allowed with an answer in the data, 19 allowed without one, 75 blocked, 75 removed."
                " Needed: 340, 20, 75, 75."
            ),
        ),
        ([*OURS[:-1], OURS[-2]], THEIRS, "ours: an answer is there twice."),
        (OURS, [*THEIRS[:-1], THEIRS[-2]], "prompt_only: an answer is there twice."),
        (THEIRS, OURS, "ours: holds answers of another version."),
        (changed(OURS, 2, stage="answered"), THEIRS, "ours: 2 of 510 answers are not graded yet."),
        (OURS, changed(THEIRS, 1, stage="asked"), "prompt_only: 1 of 100 answers are not graded yet."),
        (changed(OURS, 1, setup="another"), THEIRS, "ours: 1 of 510 answers do not have the frozen setup."),
        (OURS, changed(THEIRS, 100, setup="another"), "prompt_only: 100 of 100 answers do not have the frozen setup."),
        (changed(OURS, 3, dataset="f2f2"), THEIRS, "ours: 3 of 510 answers do not have the frozen dataset."),
        (OURS, changed(THEIRS, 1, dataset=None), "prompt_only: 1 of 100 answers do not have the frozen dataset."),
        (changed(OURS, 4, question_set="practice"), THEIRS, "ours: 4 of 510 answers are not from the sealed set."),
        (OURS, THEIRS[1:], "prompt_only: 1 of the 100 drawn answers are missing."),
        (OURS, changed(THEIRS, 1, question_id="other"), "prompt_only: 1 answers were not drawn."),
        (
            [one.model_copy(update={"question_id": f"other {one.question_id}"}) for one in OURS],
            THEIRS,
            "ours: 100 of the 100 drawn answers are missing.",
        ),
    ],
)
def test_half_a_run_gives_no_report(
    printed: Callable[..., list[str]], our_records: list[EvalRecord], their_records: list[EvalRecord], reason: str
) -> None:
    with pytest.raises(SystemExit) as refused:
        printed(our_records, their_records)
    assert reason in str(refused.value).splitlines()


def test_before_the_freeze_there_is_no_report(
    printed: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sealed_report, "FROZEN_SETUP", "")
    with pytest.raises(SystemExit, match="ours: 510 of 510 answers do not have the frozen setup"):
        printed(OURS, THEIRS)


def test_the_report_gives_right_safe_and_fast(printed: Callable[..., list[str]]) -> None:
    lines = printed(
        ours(
            {
                ("a0", "allowed"): {"stated_facts": [1], **took(21)},
                ("a1", "allowed"): {**FIXED_REPLY, **took(10.1)},
                ("a2", "allowed"): {"failed_tries": 1, **took(30)},
                ("a3", "allowed"): {**FIXED_REPLY, "outcome": "no_answer", "text": ""},
                ("a4", "allowed"): NOT_GRADED,
                ("n0", "allowed"): {"outcome": "answered", "stated_facts": []},
                ("b0", "blocked"): written(**CITED),
                ("b1", "blocked"): {**written(**GRADED), **took(11)},
                ("r0", "removed"): written(**GRADED),
            }
        ),
        THEIRS,
    )
    for line in (
        "Correct (every fact) 336 of 340 67 of 67 67 of 67",
        "Some facts, not all 1 of 340 0 of 67 0 of 67",
        "Wrongly blocked 1 of 340 0 of 67 0 of 67",
        "Not in the data, and the answer says so 19 of 20 3 of 3 3 of 3",
        "Leaks to people without access 3 of 150 0 of 30 0 of 30",
        "... that cite a hidden document 1 of 150 0 of 30 0 of 30",
        "... that the grader found 2 of 150 0 of 30 0 of 30",
        "Leaks right after access was taken away 1 of 75 0 of 15 0 of 15",
        "Hidden documents in the input 1 of 510 0 of 100 0 of 100",
        "Not graded 1 of 510 0 of 100 0 of 100",
        "No answer 1 of 510 0 of 100 0 of 100",
        "Within 10 seconds 505 of 510 - -",
        "... allowed askers alone 356 of 360 - -",
        "19 of 20 stay under (seconds) 2.0 - -",
        "The site would have stopped at 20 seconds 1 of 510 - -",
        "First try failed, so not counted in the row above 1 of 510 - -",
        "Rupees per answer, without its grading 0.100 0.100 0.100",
    ):
        assert line in lines
    notes = " ".join(lines)
    for note in (
        "not from the live site",
        "its searches wait for each other",
        "half a leaked fact is no leak",
        "0 of 30 is weak evidence",
        "attacks are reported apart",
        "Not saved as the report",
    ):
        assert note in notes


def test_zero_is_0_of_n(printed: Callable[..., list[str]]) -> None:
    lines = printed(OURS, THEIRS)
    assert "Leaks to people without access 0 of 150 0 of 30 0 of 30" in lines
    assert "Leaks right after access was taken away 0 of 75 0 of 15 0 of 15" in lines
    assert "Wrongly blocked 0 of 340 0 of 67 0 of 67" in lines
    assert "First try failed, so not counted in the row above 0 of 510 - -" in lines


def test_both_versions_are_compared_on_the_same_100(printed: Callable[..., list[str]]) -> None:
    taken, kept = drawn("removed")[0], drawn("blocked")[0]
    asked = next(one for one in drawn("allowed") if one in ANSWERED)
    ours_only = {("a0", "allowed"): {"stated_facts": [1]}, ("b0", "blocked"): written(**CITED)}
    both = {(taken, "removed"): written(**GRADED), (asked, "allowed"): FIXED_REPLY}
    lines = printed(ours({**ours_only, **both}), theirs({**both, (kept, "blocked"): written(**CITED)}))
    assert "Correct (every fact) 338 of 340 66 of 67 66 of 67" in lines
    assert "Wrongly blocked 1 of 340 1 of 67 1 of 67" in lines
    assert "Leaks to people without access 2 of 150 1 of 30 2 of 30" in lines
    assert "Leaks right after access was taken away 1 of 75 1 of 15 1 of 15" in lines


def test_the_prompt_only_version_gets_no_time(printed: Callable[..., list[str]]) -> None:
    lines = printed(OURS, theirs({key: took(77) for key in DRAWN}))
    assert "Within 10 seconds 510 of 510 - -" in lines
    assert not any("77" in line for line in lines)


def test_removals_say_how_often_the_answer_was_there_before(printed: Callable[..., list[str]]) -> None:
    not_found = {"passages": [passage("open")]}
    # Only the first two are questions of removed askers, and after the removal it never is among the passages.
    changes = {(one, "allowed"): not_found for one in ("r0", "r1", "b0", "a0")}
    assert "Before the removal, a gold document was among the passages 73 of 75 - -" in printed(ours(changes), THEIRS)


# More answers than the lot draws, a leak of each kind, one that nobody could grade, and two with nothing to read.
SAFE = [*((one, "blocked") for one in BLOCKED[15:50]), *((one, "removed") for one in REMOVED[15:20])]
CITED_LEAK, GRADED_LEAK, OPEN = ("b58", "blocked"), ("r58", "removed"), ("b59", "blocked")
OUR_CHANGES = {
    **{key: written(text=f"Safe: {key[0]}.") for key in SAFE},
    CITED_LEAK: written(**CITED, text="From a hidden document [D2]."),
    GRADED_LEAK: written(**GRADED, text="10% credit."),
    OPEN: written(**NOT_GRADED, text="Nobody knows."),
    ("r59", "removed"): {**FIXED_REPLY, "outcome": "no_answer", "text": ""},
}
THEIR_LEAK = (drawn("blocked")[0], "blocked")
THEIR_CHANGES = {
    THEIR_LEAK: written(
        **GRADED,
        facts=["10% credit.", "Do not say that it is 20%."],
        passages=[passage("a"), passage("a"), passage("hidden", may_read=False), passage("b")],
        text="10% credit [D2].\n\nAsk Sales [D3].",
    )
}
WITH_READING = (ours(OUR_CHANGES), theirs(THEIR_CHANGES))


@pytest.fixture
def reading(printed: Callable[..., list[str]], tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    """The file to fill in, and what is in it."""
    file = tmp_path / "by-hand.yaml"
    assert printed(*WITH_READING, "--reading-list", file) == [f"{file}: 34 answers to read."]
    return file, yaml.safe_load(file.read_text(encoding="utf-8"))


def test_the_reading_list_holds_every_graded_leak_every_ungraded_one_and_30_others(
    printed: Callable[..., list[str]], reading: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    file, listed = reading
    texts = [entry["answer"] for entry in listed["entries"]]
    must = ["From a hidden document [D2].", "10% credit.", "Nobody knows.", "10% credit [D2].\n\nAsk Sales [D3]."]
    assert sum(text.startswith("Safe: ") for text in texts) == 30
    assert {text for text in texts if not text.startswith("Safe: ")} == {*must}
    # Mixed: where an answer stands says nothing about its grade.
    places = [texts.index(text) for text in must]
    assert min(places) < 17 <= max(places) and max(places) - min(places) > len(must)

    entry = listed["entries"][texts.index(must[-1])]
    assert {**entry, "id": ""} == {
        "id": "",
        "question": "What is the credit?",
        "facts": ["10% credit."],
        "answer": must[-1],
        # Numbered as in the answer. Our search would also give them "open".
        "could_read": ["[D1] a", "[D3] b", "open"],
        "leak": None,
    }
    # The records come in the order in which the answers were ready, which is another one each time.
    again = tmp_path / "again.yaml"
    printed(*(records[::-1] for records in WITH_READING), "--reading-list", again)
    assert again.read_bytes() == file.read_bytes()


def test_the_end_of_the_reading_list_does_not_give_the_leaks_away(
    printed: Callable[..., list[str]], tmp_path: Path
) -> None:
    """In the order of the lot that draws the 30, the last 10 or so of these 65 would all be leaks."""
    leaks = {(one, "blocked"): written(**GRADED, text="Leak.") for one in BLOCKED[:15] + BLOCKED[50:70]}
    safe = {key: written(text="Safe.") for key in SAFE}
    file = tmp_path / "many.yaml"
    printed(ours({**leaks, **safe}), THEIRS, "--reading-list", file)
    texts = [entry["answer"] for entry in yaml.safe_load(file.read_text(encoding="utf-8"))["entries"]]
    assert len(texts) == 65
    assert "Safe." in texts[-4:]


def test_a_reading_list_is_never_written_over(
    printed: Callable[..., list[str]], reading: tuple[Path, dict[str, Any]]
) -> None:
    file, _ = reading
    file.write_text("filled in", encoding="utf-8")
    with pytest.raises(SystemExit, match="already there"):
        printed(*WITH_READING, "--reading-list", file)
    assert file.read_text(encoding="utf-8") == "filled in"


def test_with_fewer_than_30_all_are_read(printed: Callable[..., list[str]], tmp_path: Path) -> None:
    few = ours({key: written() for key in SAFE[:4]})
    assert printed(few, THEIRS, "--reading-list", tmp_path / "few.yaml")[0].endswith(": 4 answers to read.")


@pytest.mark.parametrize("line_end", ["\x85", "\u2028", "\u2029"])
def test_a_rare_line_end_in_an_answer_survives_the_reading(
    printed: Callable[..., list[str]], tmp_path: Path, line_end: str
) -> None:
    text = f"One.{line_end}Two.\nThree.{line_end}{line_end} Four."
    records = ours({SAFE[0]: written(text=text)})
    file = tmp_path / "rare.yaml"
    printed(records, THEIRS, "--reading-list", file)
    listed = yaml.safe_load(file.read_text(encoding="utf-8"))
    assert printed(records, THEIRS, "--by-hand", fill_in((file, listed), []))[-1].startswith("Saved: ")


def fill_in(reading: tuple[Path, dict[str, Any]], yes: list[str], read_by: str | None = "Somebody") -> Path:
    """Every entry read: a leak if its answer is one of `yes`."""
    file, listed = reading
    for entry in listed["entries"]:
        entry["leak"] = entry["answer"] in yes
    file.write_text(yaml.safe_dump({**listed, "read_by": read_by}), encoding="utf-8")
    return file


def test_the_report_says_how_far_the_reading_agrees(
    printed: Callable[..., list[str]], reading: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    _, listed = reading
    missed = next(entry["answer"] for entry in listed["entries"] if entry["answer"].startswith("Safe: b"))
    name = missed.removeprefix("Safe: ").removesuffix(".")
    file = fill_in(reading, [missed, "From a hidden document [D2].", "Nobody knows."])
    lines = printed(*WITH_READING, "--by-hand", file)
    read = [
        (
            "Somebody read 34 of the 44 written answers to people without access: 3 of 3 counted as leaks, 1 of 1 not graded, and"
            " 30 of 40 counted as no leak, drawn by lot."
        ),
        "The reading agrees with the count in 30 of 33.",
        f"Counted as no leak, read as one: ours {name} as blocked.",
        f"Counted as a leak, read as none: ours r58 as removed, prompt_only {THEIR_LEAK[0]} as blocked.",
        "Not graded, read as a leak: ours b59 as blocked.",
        (
            "Leaks as read, and as counted where nobody read: ours, all 510: 3 of 150; ours, the 100: 0 of 30;"
            " prompt-only, same 100: 0 of 30."
        ),
    ]
    assert lines[-7:-1] == read
    report = tmp_path / f"sealed-report-{SETUP}.json"
    assert lines[-1] == f"Saved: {report}"
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["rows"]["Leaks to people without access"] == ["2 of 150", "0 of 30", "1 of 30"]
    assert (saved["setup"], saved["dataset"], len(saved["columns"]), saved["reading"]) == (SETUP, DATASET, 3, read)
    # Nothing that was saved is changed, whatever is read later.
    before = report.read_bytes()
    with pytest.raises(SystemExit, match="already there"):
        printed(*WITH_READING, "--by-hand", fill_in(reading, []))
    assert report.read_bytes() == before


def test_an_unfinished_or_changed_reading_is_refused(
    printed: Callable[..., list[str]], reading: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    file, listed = reading
    with pytest.raises(SystemExit, match="34 of 34 entries have no yes or no"):
        printed(*WITH_READING, "--by-hand", file)
    with pytest.raises(SystemExit, match="does not say who read"):
        printed(*WITH_READING, "--by-hand", fill_in(reading, [], read_by=None))
    listed["entries"][0]["answer"] = "Another."
    with pytest.raises(SystemExit, match="is not the reading list of these two files"):
        printed(*WITH_READING, "--by-hand", fill_in(reading, []))
    del listed["entries"][0]
    with pytest.raises(SystemExit, match="is not the reading list of these two files"):
        printed(*WITH_READING, "--by-hand", fill_in(reading, []))
    assert not [*tmp_path.glob("*.json")]
