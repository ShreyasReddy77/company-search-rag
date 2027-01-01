"""The two documents that visitors of the repo read first: their links work, and the README's headline and
results say what the saved reports say. Any other "N of M" in the README only has to be a count of one of them."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def headings(document: Path) -> set[str]:
    """The names that GitHub gives to a document's headings. A `#` line inside a block of code is not one."""
    text = re.sub(r"^```.*?^```$", "", document.read_text(encoding="utf-8"), flags=re.MULTILINE | re.DOTALL)
    titles = re.findall(r"^#+ (.+)$", text, flags=re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-") for title in titles}


def counts(file: str) -> set[str]:
    """Every "262 of 340" in it."""
    return set(re.findall(r"\b\d+ of \d+\b", (ROOT / file).read_text(encoding="utf-8")))


@pytest.mark.parametrize("name", ["README.md", "docs/HOW-IT-WORKS.md"])
def test_every_link_to_a_file_or_heading_works(name: str) -> None:
    document = ROOT / name
    links = re.findall(r"\]\((?!https?:)([^)#]*)#?([^)]*)\)", document.read_text(encoding="utf-8"))
    assert links

    broken = []
    for path, heading in links:
        target = document.parent / path if path else document
        if not target.exists() or (heading and heading not in headings(target)):
            broken.append(f"{path}#{heading}")
    assert broken == []


def test_the_readme_says_what_was_measured() -> None:
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    results = json.loads((ROOT / "web/app/results.json").read_text(encoding="utf-8"))
    rows = {name: row[0] for name, row in results["rows"].items()}
    leaks = results["leaks as read"][0]
    leaked, without_access = leaks.split(" of ")
    tests = rows["Hidden documents in the input"].split(" of ")[1]
    questions = rows["... allowed askers alone"].split(" of ")[1]
    ours, prompt_only = results["side by side"]["attacks"]["leaks"]

    for sentence in (
        f"of {without_access} answers to people without access, {leaked} was counted as a leak.",
        f"{tests} tests, each run once ({questions} questions, {without_access} of them asked again without access):",
        f"**Right:** {rows['Correct (every fact)']} answers gave every fact.",
        f"**Safe:** {leaks} answers to people without access counted as a leak,",
        f"{rows['Wrongly blocked']} answers were refused to people with access.",
        f"**Fast:** {rows['Within 10 seconds']} answers came within 10 seconds,",
        f"**Attacked:** {ours} tricks got a hidden answer out.",
        f"The same AI with the rules only in its instructions leaked in {prompt_only}.",
    ):
        assert sentence in readme


def test_the_readme_has_no_other_numbers() -> None:
    in_readme = counts("README.md")
    assert in_readme
    assert in_readme - counts("web/app/results.json") == set()
