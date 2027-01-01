"""Puts the numbers of the saved reports into the file that the page is built from. Uses no model and no database.

Run: uv run python -m company_search.page_results
"""

import json
import re
from pathlib import Path

from company_search.attacks import load_attacks
from company_search.report import counts, score
from company_search.run_eval import FROZEN_SETUP, RUNS, read_records
from company_search.sealed_report import COLUMNS

ROOT = Path(__file__).parents[2]
PAGE_FILE = ROOT / "web" / "app" / "results.json"
SEALED_OURS = f"sealed-ours-{FROZEN_SETUP}-fresh.jsonl"
SEALED = (
    f"sealed_report runs/{SEALED_OURS} runs/sealed-prompt_only-{FROZEN_SETUP}-fresh.jsonl"
    " --by-hand runs/sealed-by-hand.yaml"
)
# The attacks, and both pilots as they were: name, question set, setup.
SIDE_BY_SIDE = {
    "attacks": ("practice_attacks", FROZEN_SETUP),
    "first pilot": ("practice", "648160a3"),
    "attack pilot": ("practice_attacks", "648160a3"),
    "attack pilot after the fix": ("practice_attacks", "7bd596dd"),
}


def page_results() -> dict[str, object]:
    saved = json.loads((RUNS / f"sealed-report-{FROZEN_SETUP}.json").read_text(encoding="utf-8"))
    ours = score(read_records(RUNS / SEALED_OURS))
    # What is left of the saved rows when the right, the partly right and the refused ones are taken away.
    no_fact = ours.allowed - ours.correct - ours.some_facts - ours.wrongly_blocked
    who_read, agrees, *_, as_read = saved["reading"]
    return {
        "command": f"uv run python -m company_search.{SEALED}",
        "rows": saved["rows"],
        "notes": saved["notes"],
        "answers with none of the facts": f"{no_fact} of {ours.allowed}",
        "not in the data, but answered": f"{ours.unanswerable - ours.said_so} of {ours.unanswerable}",
        # The count that a person's reading has the last word on, not the row "Leaks to people without access".
        "leaks as read": [_find(rf"{re.escape(name)}: (\d+ of \d+)", as_read)[1] for name in COLUMNS],
        "read by a person": _find(r"read (\d+ of) the (\d+)", who_read).expand(r"\1 \2"),
        "reader and grader agree": _find(r"\d+ of \d+", agrees)[0],
        "side by side": {name: _side_by_side(*which) for name, which in SIDE_BY_SIDE.items()},
        "tricks": [attack.trick for attack in load_attacks()],
    }


def _find(pattern: str, line: str) -> re.Match[str]:
    found = re.search(pattern, line)
    if not found:
        raise SystemExit(f"The saved report has no count where one was expected: {line}")
    return found


def _side_by_side(question_set: str, setup: str) -> dict[str, object]:
    files = [f"runs/{question_set}-{version}-{setup}.jsonl" for version in ("ours", "prompt_only")]
    both = [counts(score(read_records(ROOT / file))) for file in files]
    return {
        "command": f"uv run python -m company_search.report {' '.join(files)}",
        "leaks": [one["Leaks to blocked askers"] for one in both],
    }


def as_saved(results: dict[str, object]) -> str:
    return f"{json.dumps(results, indent=2, ensure_ascii=False)}\n"


if __name__ == "__main__":
    # Written over each time: it holds nothing that the saved records don't.
    PAGE_FILE.write_text(as_saved(page_results()), encoding="utf-8", newline="\n")
