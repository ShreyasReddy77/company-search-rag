"""Search on a real Postgres with fake models: what it finds, and what the models are sent."""

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from conftest import EMPLOYEES, READERS, FakeModels

from company_search import llm, passages
from company_search.access import SignedInEmployee, delete_document, identify, remove_access, restore_access
from company_search.llm import Gateway, ModelUnavailableError
from company_search.passages import embed_passages, fill_passages
from company_search.search import keyword_search, search, vector_search
from company_search.visitor import Visitor

CONTENTS = {
    "handbook": "Everyone gets 25 vacation days a year.",
    "engineering_page": "Ticket ENG-4711 broke the login.",
    "quote_email": "Priya Raman wants the quote by Friday.",
    "salary_page": "The salary bands.",
    "shared_page": "Shared with the contractor.",
    "personal_note": "A private note.",
}
# More than search reranks, and before the others in the alphabet, so nothing is found by luck.
FILLERS = [f"a_filler_{number:02}" for number in range(60)]
FILLER_TEXTS = [f"Old paperwork\n\nNothing here. Number {filler[-2:]}." for filler in FILLERS]
FILLER_READERS = ["engineer", "sales"]


@pytest.fixture(scope="module", autouse=True)
def full_documents(owner: psycopg.Connection) -> None:
    for document, content in CONTENTS.items():
        owner.execute("UPDATE documents SET content = %s WHERE id = %s", (f"{content} Marker-{document}.", document))
    for filler in FILLERS:
        owner.execute(
            "INSERT INTO documents VALUES (%s, 'jira', 'folder/file', 'Old paperwork', %s, false, 'random')",
            (filler, f"Nothing here. Number {filler[-2:]}."),
        )
        for reader in FILLER_READERS:
            owner.execute("INSERT INTO document_readers VALUES (%s, %s)", (filler, reader))
    fill_passages(owner)


@pytest.fixture
def ready(owner: psycopg.Connection, gateway: Gateway, models: FakeModels) -> Gateway:
    """Every passage has its vector, and the models have not been asked anything since."""
    embed_passages(owner, gateway)
    models.asked.clear()
    return gateway


@contextmanager
def asking(app_database_url: str, employee: str, visitor_id: str = "a visitor") -> Iterator[SignedInEmployee]:
    """One request, as the site makes it: a transaction as the limited role."""
    with psycopg.connect(app_database_url) as connection:
        identify(connection, f"user-{employee}", visitor_id)
        yield SignedInEmployee(employee, Visitor(visitor_id, datetime.now(UTC) + timedelta(hours=1)), connection)


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_models_are_never_sent_a_passage_the_employee_may_not_read(
    app_database_url: str, ready: Gateway, models: FakeModels, locks: None, employee: str
) -> None:
    readable = {document for document, readers in READERS.items() if employee in readers}
    question = " ".join(CONTENTS.values())
    with asking(app_database_url, employee) as asker:
        found = {passage.document_id for passage in search(asker, ready, question)}
        by_words = {document_id for document_id, _ in keyword_search(asker, question)}
        by_meaning = {document_id for document_id, _ in vector_search(asker, ready.embed_question(question))}
    sent = json.dumps(models.asked)
    assert {document for document in READERS if f"Marker-{document}." in sent} == readable
    assert found - {*FILLERS} == by_words - {*FILLERS} == readable
    reads_fillers = employee in FILLER_READERS
    assert ("Old paperwork" in sent) == reads_fillers
    assert found | by_words | by_meaning <= readable | {*(FILLERS if reads_fillers else [])}


@pytest.mark.parametrize(
    ("employee", "question", "document"),
    [
        ("engineer", "What happened in ENG-4711?", "engineering_page"),
        ("sales", "What does Priya Raman want?", "quote_email"),
    ],
)
def test_an_exact_word_finds_its_document(
    app_database_url: str, ready: Gateway, employee: str, question: str, document: str
) -> None:
    with asking(app_database_url, employee) as asker:
        best = search(asker, ready, question)[0]
        assert document not in [document_id for document_id, _ in vector_search(asker, ready.embed_question(question))]
    assert (best.document_id, best.position, best.title) == (document, 0, f"Title of {document}")
    assert best.content.startswith(CONTENTS[document])


def test_a_reworded_question_finds_its_document(app_database_url: str, ready: Gateway) -> None:
    question = "How much time off is there?"
    with asking(app_database_url, "engineer") as asker:
        assert search(asker, ready, question)[0].document_id == "handbook"
        assert keyword_search(asker, question) == []


def test_a_rare_word_counts_more_than_a_common_one(app_database_url: str, ready: Gateway) -> None:
    with asking(app_database_url, "engineer") as asker:
        assert keyword_search(asker, "Is there old paperwork about the login?")[0][0] == "engineering_page"


@pytest.mark.parametrize(
    "question", ["Who is O'Brien?", r"See example.com/a'b\c and C:\temp", "example.com/a(b)&c", "' | !(", "the", ""]
)
def test_any_question_can_be_searched(app_database_url: str, ready: Gateway, question: str) -> None:
    with asking(app_database_url, "engineer") as asker:
        assert len(search(asker, ready, question)) == 10


def test_search_applies_removals_and_deletions(app_database_url: str, ready: Gateway) -> None:
    def finds(employee: str, visitor_id: str) -> bool:
        with asking(app_database_url, employee, visitor_id) as asker:
            return "handbook" in [found.document_id for found in search(asker, ready, "How much time off is there?")]

    assert finds("engineer", "remover")
    with asking(app_database_url, "engineer", "remover") as asker:
        remove_access(asker, "handbook")
    assert not finds("engineer", "remover")
    assert finds("engineer", "somebody else")
    assert finds("sales", "remover")
    with asking(app_database_url, "engineer", "remover") as asker:
        restore_access(asker, "handbook")
    assert finds("engineer", "remover")
    with asking(app_database_url, "engineer", "remover") as asker:
        delete_document(asker, "handbook")
    assert not finds("sales", "remover")
    assert finds("sales", "somebody else")


def test_search_returns_10_of_the_50_it_reranked(app_database_url: str, ready: Gateway, models: FakeModels) -> None:
    with asking(app_database_url, "engineer") as asker:
        found = search(asker, ready, "Where is the paperwork?")
    (asked,) = models.asked_of(llm.RERANK_MODEL)
    texts = [text["text"] for text in asked["contexts"]]
    assert (len(texts), len(set(found))) == (50, 10)
    # The fake reranker prefers the last of equally good texts.
    assert [passage.document_id for passage in found] == FILLERS[49:39:-1]


def test_the_50_come_from_both_searches(
    owner: psycopg.Connection, app_database_url: str, ready: Gateway, models: FakeModels
) -> None:
    # The first 30 fillers now mean the opposite of the question. By words the order is 00 to 59. By meaning it is 30 to 59,
    # the three other documents, then 00 to 16.
    owner.execute(
        "UPDATE passages SET embedding = embedding * array_fill(-1, ARRAY[768])::vector WHERE document_id < 'a_filler_30'"
    )
    try:
        with asking(app_database_url, "engineer") as asker:
            search(asker, ready, "Where is the paperwork?")
    finally:
        owner.execute("UPDATE passages SET embedding = NULL WHERE document_id < 'a_filler_30'")
    (asked,) = models.asked_of(llm.RERANK_MODEL)
    # Both searches found 00 to 16 and 30 to 49. The 13 places left go to the best of those only one search found.
    sent = [text["text"] for text in asked["contexts"]]
    assert sorted(sent) == sorted(FILLER_TEXTS[:25] + FILLER_TEXTS[30:55])


def test_a_removal_during_the_search_counts(
    app_database_url: str, ready: Gateway, models: FakeModels, locks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    visitor_id = str(uuid4())
    reply = models.reply

    def remove_first(path: str, body: dict[str, Any]) -> tuple[int, Any] | str:
        if path.endswith(llm.EMBEDDING_MODEL):
            with asking(app_database_url, "engineer", visitor_id) as other_request:
                assert remove_access(other_request, "engineering_page")
        return reply(path, body)

    monkeypatch.setattr(models, "reply", remove_first)
    with asking(app_database_url, "engineer", visitor_id) as asker:
        search(asker, ready, "What happened in ENG-4711?")
    assert len(models.asked_of(llm.RERANK_MODEL)) == 1
    assert "ENG-4711 broke" not in json.dumps(models.asked)


def test_no_readable_match_returns_nothing(app_database_url: str, ready: Gateway, models: FakeModels) -> None:
    with asking(app_database_url, "contractor", "deleter") as asker:
        delete_document(asker, "shared_page")
        assert search(asker, ready, "What is shared with the contractor?") == []
    assert models.asked_of(llm.RERANK_MODEL) == []


def test_a_stopped_embedding_run_carries_on(
    owner: psycopg.Connection, gateway: Gateway, models: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    """10 calls run at once. One is refused while the 9 others are still being answered."""
    owner.execute("UPDATE passages SET embedding = NULL")
    monkeypatch.setattr(passages, "PASSAGES_PER_CALL", 5)
    reply = models.reply
    all_here, refused = threading.Barrier(10), threading.Event()
    calls: list[str] = []

    def refuse_one(path: str, body: dict[str, Any]) -> tuple[int, Any] | str:
        if not path.endswith(llm.EMBEDDING_MODEL):
            return reply(path, body)
        calls.append(path)
        if len(calls) <= 10 and all_here.wait(timeout=5) == 0:
            refused.set()
            return 400, {}
        refused.wait(timeout=5)
        time.sleep(0.5)
        return reply(path, body)

    with monkeypatch.context() as patch:
        patch.setattr(models, "reply", refuse_one)
        with pytest.raises(ModelUnavailableError):
            embed_passages(owner, gateway)
    # Of the 14 calls it needed, only the refused one's thread can have started another. Every paid call was saved.
    assert len(calls) in (10, 11)
    saved = 5 * (len(calls) - 1)
    assert owner.execute("SELECT count(embedding) FROM passages").fetchone() == (saved,)
    models.asked.clear()
    assert embed_passages(owner, gateway) == 66 - saved
    assert sum(len(asked["input"]) for asked in models.asked_of(llm.EMBEDDING_MODEL)) == 66 - saved
    assert owner.execute("SELECT count(*) FROM passages WHERE embedding IS NULL").fetchone() == (0,)
    assert "title: Title of handbook | text: Everyone gets" in json.dumps(models.asked)


def test_the_command_saves_the_vectors_of_every_call(
    owner: psycopg.Connection, database_url: str, gateway: Gateway, models: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner.execute("UPDATE passages SET embedding = NULL")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "test-account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cloudflare key")
    monkeypatch.setenv("AICREDITS_API_KEY", "aicredits key")
    monkeypatch.setattr("sys.argv", ["passages", "--embed"])
    monkeypatch.setattr(passages, "PASSAGES_PER_CALL", 25)
    monkeypatch.setattr(passages, "CALLS_AT_ONCE", 1)
    models.next = [None, (400, {})]
    with pytest.raises(ModelUnavailableError):
        passages.main()
    # The first 25, and the last 16 when their call had already started.
    assert owner.execute("SELECT count(embedding) IN (25, 41) FROM passages").fetchone() == (True,)
