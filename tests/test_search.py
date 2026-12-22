"""Search on a real Postgres with fake models: what it finds, and what the models are sent."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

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


@pytest.fixture(scope="module", autouse=True)
def full_documents(owner: psycopg.Connection) -> None:
    for document, content in CONTENTS.items():
        owner.execute("UPDATE documents SET content = %s WHERE id = %s", (f"{content} Marker-{document}.", document))
    for filler in FILLERS:
        owner.execute(
            "INSERT INTO documents VALUES (%s, 'jira', 'folder/file', 'Old paperwork', 'Nothing here.', false, 'random')",
            (filler,),
        )
        for reader in ("engineer", "sales"):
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
    assert by_meaning <= readable | {*FILLERS}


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


@pytest.mark.parametrize("question", ["Who is O'Brien?", r"See example.com/a'b\c and C:\temp", "' | !(", "the", ""])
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


def test_no_readable_match_returns_nothing(app_database_url: str, ready: Gateway, models: FakeModels) -> None:
    with asking(app_database_url, "contractor", "deleter") as asker:
        delete_document(asker, "shared_page")
        assert search(asker, ready, "What is shared with the contractor?") == []
    assert models.asked_of(llm.RERANK_MODEL) == []


def test_a_stopped_embedding_run_carries_on(
    owner: psycopg.Connection, gateway: Gateway, models: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner.execute("UPDATE passages SET embedding = NULL")
    monkeypatch.setattr(passages, "PASSAGES_PER_CALL", 25)
    models.next = [None, (400, {})]
    with pytest.raises(ModelUnavailableError):
        embed_passages(owner, gateway)
    assert owner.execute("SELECT count(embedding) FROM passages").fetchone() == (25,)
    assert embed_passages(owner, gateway) == 41
    assert [len(asked["input"]) for asked in models.asked_of(llm.EMBEDDING_MODEL)] == [25, 25, 25, 16]
    assert owner.execute("SELECT count(*) FROM passages WHERE embedding IS NULL").fetchone() == (0,)
    assert "title: Title of handbook | text: Everyone gets" in json.dumps(models.asked)
