"""The two documents that visitors of the repo read first: their links work, and the README's numbers are measured ones."""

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


def test_the_readme_has_no_other_numbers() -> None:
    in_readme = counts("README.md")
    assert in_readme
    assert in_readme - counts("web/app/results.json") == set()
