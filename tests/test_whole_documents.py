"""The best documents are given whole: how much of them, behind both locks, and as one block each. On a real Postgres with
fake models."""

import re
from collections import Counter
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from conftest import EMPLOYEES, READERS, FakeModels, asking

from company_search import llm
from company_search.access import SignedInEmployee, remove_access
from company_search.answer import ANSWERING_MODEL, answer, write_answer
from company_search.llm import Gateway
from company_search.passages import embed_passages, fill_passages
from company_search.search import Passage, PassageKey, search

# The fake reranker counts shared words, so the first passage of each of these is found, and fillers come after them.
QUESTION = "alpha beta gamma"
LONG_QUESTION = "north south east west centre"
# Only Finance reads these. Their words in `LONG_QUESTION`, and how many passages of 1,000 characters they have. In the
# alphabet they stand in the same order as by their words, so both searches and the reranker agree on it.
LONG_DOCUMENTS = {
    "a_first": ("north south east west centre", 14),
    "b_second": ("north south east west", 14),
    "c_third": ("north south east", 5),
    "d_fourth": ("north south", 6),
    "e_fifth": ("north", 2),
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
    # 14,000, 5,000 and 6,000 characters are exactly 25,000. The second document's 14,000 do not fit. The fifth is not one of the
    # first four.
    whole = [
        (document, position)
        for document, count in (("a_first", 14), ("c_third", 5), ("d_fourth", 6))
        for position in range(count)
    ]
    # Of the ten passages, those that the whole documents do not hold already stay, best first. The searches put the fifth
    # document before the fillers, the reranker after them and the fillers the other way round.
    others = ["b_second", FILLERS[11], "e_fifth", FILLERS[10], FILLERS[0], FILLERS[9], FILLERS[1]]
    assert found == [*whole, *[(document, 0) for document in others]]


def test_the_fifth_document_is_not_given_whole_though_it_would_fit(
    owner: psycopg.Connection, app_database_url: str, gateway: Gateway
) -> None:
    more = ["engineering_page", "salary_page", "shared_page"]
    for document in more:
        owner.execute("INSERT INTO document_readers VALUES (%s, 'finance')", (document,))
    try:
        with asking(app_database_url, "finance") as asker:
            found = found_by(asker, gateway, QUESTION)
    finally:
        owner.execute("DELETE FROM document_readers WHERE employee_id = 'finance' AND document_id = ANY(%s)", (more,))
    # Finance reads five now, and all five have three passages, of which the first has the words.
    passages = Counter(document for document, _ in found if document not in FILLERS)
    assert sorted(passages.values()) == [1, 3, 3, 3, 3]


def test_a_document_is_one_block_with_one_number(app_database_url: str, gateway: Gateway, models: FakeModels) -> None:
    models.chat = lambda _: "Yes [D2][D3][D11]."
    with asking(app_database_url, "finance") as asker:
        given = answer(asker, gateway, LONG_QUESTION)
    (asked,) = models.asked_of(ANSWERING_MODEL)
    sent = asked["messages"][-1]["content"]
    blocks = re.findall(r'<document id="D(\d+)" title="Paper">(.*?)</document>', sent, re.DOTALL)
    assert [int(number) for number, _ in blocks] == [*range(1, 11)]
    assert blocks[0][1] == paragraphs(*LONG_DOCUMENTS["a_first"])
    assert blocks[1][1] == paragraphs(*LONG_DOCUMENTS["c_third"])
    # [D2] is the second document, not the second passage.
    assert (given.text, given.cited_document_ids) == ("Yes [D2][D3].", ["c_third", "d_fourth"])


def test_passages_are_in_reading_order_and_what_is_left_out_is_marked(gateway: Gateway, models: FakeModels) -> None:
    passages = [Passage("page", position, "Page", f"Part {position}.") for position in (4, 1, 2)]
    passages.insert(1, Passage("note", 0, "Note", "All of it."))
    write_answer(gateway, "What is on the page?", passages)
    (asked,) = models.asked_of(ANSWERING_MODEL)
    page = "[...]\n\nPart 1.\n\nPart 2.\n\n[...]\n\nPart 4."
    assert asked["messages"][-1]["content"] == (
        f'<document id="D1" title="Page">{page}</document>\n\n<document id="D2" title="Note">All of it.</document>'
        "\n\nWhat is on the page?"
    )
