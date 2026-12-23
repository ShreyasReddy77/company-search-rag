"""Search gives the best documents whole: how much of them, and behind both locks. On a real Postgres with fake models."""

from typing import Any
from uuid import uuid4

import psycopg
import pytest
from conftest import EMPLOYEES, READERS, FakeModels, asking

from company_search import llm
from company_search.access import SignedInEmployee, remove_access
from company_search.llm import Gateway
from company_search.passages import embed_passages, fill_passages
from company_search.search import PassageKey, search

# The fake reranker counts shared words, so the first passage of each of these is found, and fillers come after them.
QUESTION = "alpha beta gamma"
LONG_QUESTION = "north south east west centre"
# Only Finance reads these. Their words in `LONG_QUESTION`, and how many passages of 1,000 characters they have.
LONG_DOCUMENTS = {
    "first": ("north south east west centre", 9),
    "second": ("north south east west", 9),
    "third": ("north south east", 5),
    "fourth": ("north south", 2),
}
FILLERS = [f"filler_{number:02}" for number in range(12)]


def paragraphs(words: str, count: int) -> str:
    """Text that is split into `count` passages of 1,000 characters, with `words` only in the first."""
    return "\n\n".join(text.ljust(1000, ".") for text in [f"{words} ", *["Nothing. "] * (count - 1)])


@pytest.fixture(scope="module", autouse=True)
def full_documents(owner: psycopg.Connection) -> None:
    for document in READERS:
        owner.execute("UPDATE documents SET content = %s WHERE id = %s", (paragraphs(QUESTION, 3), document))
    added = [(document, paragraphs(*long), ["finance"]) for document, long in LONG_DOCUMENTS.items()]
    added += [(filler, f"alpha north {filler}", EMPLOYEES) for filler in FILLERS]
    for document, content, readers in added:
        owner.execute(
            "INSERT INTO documents VALUES (%s, 'jira', 'folder/file', 'Paper', %s, false, 'random')",
            (document, content),
        )
        for reader in readers:
            owner.execute("INSERT INTO document_readers VALUES (%s, %s)", (document, reader))
    fill_passages(owner)


@pytest.fixture(autouse=True)
def vectors(owner: psycopg.Connection, gateway: Gateway) -> None:
    embed_passages(owner, gateway)


def found_by(asker: SignedInEmployee, gateway: Gateway, question: str) -> list[PassageKey]:
    return [(passage.document_id, passage.position) for passage in search(asker, gateway, question)]


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_a_whole_document_is_read_behind_both_locks(
    app_database_url: str, gateway: Gateway, locks: None, employee: str
) -> None:
    with asking(app_database_url, employee) as asker:
        found = found_by(asker, gateway, QUESTION)
    readable = {document for document, readers in READERS.items() if employee in readers}
    assert {key for key in found if key[0] not in FILLERS} == {
        (document, position) for document in readable for position in range(3)
    }


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_a_removal_between_the_reranker_and_the_whole_document_counts(
    app_database_url: str,
    gateway: Gateway,
    models: FakeModels,
    locks: None,
    monkeypatch: pytest.MonkeyPatch,
    employee: str,
) -> None:
    visitor_id = str(uuid4())
    readable = [document for document, readers in READERS.items() if employee in readers]
    reply = models.reply

    def remove_first(path: str, body: dict[str, Any]) -> tuple[int, Any] | str:
        if path.endswith(llm.RERANK_MODEL):
            with asking(app_database_url, employee, visitor_id) as other_request:
                assert remove_access(other_request, readable[0])
        return reply(path, body)

    monkeypatch.setattr(models, "reply", remove_first)
    with asking(app_database_url, employee, visitor_id) as asker:
        found = found_by(asker, gateway, QUESTION)
    assert {document for document, _ in found} - {*FILLERS} == {*readable[1:]}


def test_the_first_documents_are_given_whole_within_the_limit(app_database_url: str, gateway: Gateway) -> None:
    with asking(app_database_url, "finance") as asker:
        found = found_by(asker, gateway, LONG_QUESTION)
    # 9,000 and 5,000 characters fit in 15,000. The second document's 9,000 do not, and the fourth is one too many.
    whole = [("first", position) for position in range(9)] + [("third", position) for position in range(5)]
    # Of the ten passages, those that the whole documents do not hold already stay, best first.
    assert found == [*whole, ("second", 0), ("fourth", 0), *[(filler, 0) for filler in FILLERS[:5:-1]]]
