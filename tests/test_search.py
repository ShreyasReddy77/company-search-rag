"""Search on a real Postgres with fake models: what it finds, and what the models are sent."""

import json
import logging
import threading
import time
from contextvars import copy_context
from itertools import permutations
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from conftest import EMPLOYEES, READERS, FakeModels, asking, eventually, for_the_first
from psycopg.errors import QueryCanceled

from company_search import llm, passages, tracing
from company_search.access import delete_document, remove_access, restore_access
from company_search.llm import Gateway, ModelUnavailableError
from company_search.passages import embed_passages, fill_passages
from company_search.request_log import RequestLogRecord, start_request
from company_search.search import RERANKED, keyword_search, search, vector_search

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
        by_meaning = vector_search(asker, ready.embed_question(question))
    # By meaning alone the reranker would never read it.
    assert document not in [document_id for document_id, _ in by_meaning[:RERANKED]]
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


def test_equally_good_passages_come_in_a_fixed_order(app_database_url: str, owner: psycopg.Connection) -> None:
    # The same three scores, added up in another order for each passage. As fractions of the computer the sums would differ in the
    # last digit, and that also depends on how Postgres shares its work.
    texts = [
        " ".join(["zebra"] * times[0] + ["yak"] * times[1] + ["walrus"] * times[2]) for times in permutations((1, 4, 7))
    ]
    for position, text in enumerate(texts, start=1):
        owner.execute(
            "INSERT INTO passages VALUES ('engineering_page', %(position)s, %(text)s, to_tsvector('english', %(text)s))",
            {"position": position, "text": text},
        )
    try:
        with asking(app_database_url, "engineer") as asker:
            found = keyword_search(asker, "Is there a zebra, a yak or a walrus?")
    finally:
        owner.execute("DELETE FROM passages WHERE document_id = 'engineering_page' AND position > 0")
    assert found == [("engineering_page", position) for position in range(1, 7)]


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


def test_the_order_of_the_searches_counts_as_much_as_the_rerankers(
    app_database_url: str, ready: Gateway, models: FakeModels
) -> None:
    with asking(app_database_url, "engineer") as asker:
        found = search(asker, ready, "Where is the paperwork?")
    (asked,) = models.asked_of(llm.RERANK_MODEL)
    assert [text["text"] for text in asked["contexts"]] == FILLER_TEXTS[:50]
    # The fake reranker prefers the last of equally good texts, so its order is 49 to 0. Filler 49 has 1/1 from it and 1/50 from
    # the searches, filler 0 the other way round. Of two with the same sum the reranker's goes first.
    best = [49, 0, 48, 1, 47, 2, 46, 3, 45, 4]
    assert [passage.document_id for passage in found] == [FILLERS[number] for number in best]


def test_each_passage_knows_the_place_of_its_document_in_both_searches(
    owner: psycopg.Connection, app_database_url: str, ready: Gateway
) -> None:
    # Two passages, and by words the second one is far better. By meaning all are the same, so the alphabet decides.
    owner.execute(
        "INSERT INTO passages SELECT document_id, 1, 'login login login', to_tsvector('english', 'login login login'), embedding"
        " FROM passages WHERE document_id = 'engineering_page'"
    )
    try:
        with asking(app_database_url, "engineer") as asker:
            found = search(asker, ready, "What happened to the login?")
    finally:
        owner.execute("DELETE FROM passages WHERE document_id = 'engineering_page' AND position = 1")
    # Every passage of a document has the place of its best one.
    page = [passage for passage in found if passage.document_id == "engineering_page"]
    assert [(passage.position, passage.by_words, passage.by_meaning) for passage in page] == [(0, 1, 61), (1, 1, 61)]
    fillers = [passage for passage in found if passage.document_id in FILLERS]
    assert fillers and all(
        (passage.by_words, passage.by_meaning) == (None, FILLERS.index(passage.document_id) + 1) for passage in fillers
    )


def test_the_50_come_from_both_searches(
    owner: psycopg.Connection, app_database_url: str, ready: Gateway, models: FakeModels
) -> None:
    # The first 30 fillers now mean the opposite of the question. By words the order is 00 to 59. By meaning it is 30 to 59,
    # the three other documents, then 00 to 29.
    owner.execute(
        "UPDATE passages SET embedding = embedding * array_fill(-1, ARRAY[768])::vector WHERE document_id < 'a_filler_30'"
    )
    try:
        with asking(app_database_url, "engineer") as asker:
            search(asker, ready, "Where is the paperwork?")
    finally:
        owner.execute("UPDATE passages SET embedding = NULL WHERE document_id < 'a_filler_30'")
    (asked,) = models.asked_of(llm.RERANK_MODEL)
    # Each search gives up to 100, so both found every filler. The best 50 places added up are 00 to 23 and 30 to 55.
    # With only 50 from each they would be 00 to 24 and 30 to 54.
    sent = [text["text"] for text in asked["contexts"]]
    assert sorted(sent) == sorted(FILLER_TEXTS[:24] + FILLER_TEXTS[30:56])


def test_a_removal_during_the_search_counts(
    app_database_url: str, ready: Gateway, models: FakeModels, locks: None
) -> None:
    visitor_id = str(uuid4())

    def remove() -> None:
        with asking(app_database_url, "engineer", visitor_id) as other_request:
            assert remove_access(other_request, "engineering_page")

    models.before_reply = for_the_first(llm.EMBEDDING_MODEL, remove)
    with asking(app_database_url, "engineer", visitor_id) as asker:
        search(asker, ready, "What happened in ENG-4711?")
    assert len(models.asked_of(llm.RERANK_MODEL)) == 1
    assert "ENG-4711 broke" not in json.dumps(models.asked)


def test_the_keyword_search_runs_beside_the_embedding(
    owner: psycopg.Connection, app_database_url: str, database_url: str, ready: Gateway, models: FakeModels
) -> None:
    were_beside: list[bool] = []

    def keyword_search_waits() -> bool:
        """For the table that is locked here."""
        waiting = "SELECT count(*) FROM pg_locks WHERE NOT granted AND relation = 'passages'::regclass"
        return owner.execute(waiting).fetchone() == (1,)

    with psycopg.connect(database_url) as other, asking(app_database_url, "engineer") as asker:
        other.execute("LOCK TABLE passages")
        # One after the other, one of the two would wait for ever.
        asker.connection.execute("SET LOCAL statement_timeout = '30s'")

        def look_and_unlock() -> None:
            were_beside.append(eventually(keyword_search_waits))
            other.rollback()

        models.before_reply = for_the_first(llm.EMBEDDING_MODEL, look_and_unlock)
        assert search(asker, ready, "What happened in ENG-4711?")[0].document_id == "engineering_page"
    assert were_beside == [True]


def test_a_failed_keyword_search_does_not_wait_for_the_embedding(
    app_database_url: str, database_url: str, ready: Gateway, models: FakeModels
) -> None:
    provider_goes_on = threading.Event()
    waited: list[bool] = []
    models.before_reply = lambda _: waited.append(provider_goes_on.wait(timeout=10))
    with psycopg.connect(database_url) as other, asking(app_database_url, "engineer") as asker:
        other.execute("LOCK TABLE passages")
        asker.connection.execute("SET LOCAL statement_timeout = '100ms'")
        with pytest.raises(QueryCanceled):
            search(asker, ready, "What happened in ENG-4711?")
        provider_goes_on.set()
        asker.connection.rollback()
    # The three copies went on once this test let them, not because their own wait was over.
    assert eventually(lambda: len(waited) == 3) and all(waited)


def test_a_failed_embedding_is_an_error_of_the_search(
    app_database_url: str, ready: Gateway, models: FakeModels
) -> None:
    models.next = [(400, {})] * 3
    with asking(app_database_url, "engineer") as asker, pytest.raises(ModelUnavailableError, match="HTTP 400"):
        search(asker, ready, "What happened in ENG-4711?")
    assert models.asked_of(llm.RERANK_MODEL) == []


def test_the_embedding_is_logged_with_its_request(
    app_database_url: str, ready: Gateway, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise TimeoutError

    monkeypatch.setattr(tracing, "urlopen", fail)
    logging.setLogRecordFactory(RequestLogRecord)

    def request() -> str:
        request_id = start_request()
        with asking(app_database_url, "engineer") as asker:
            search(asker, ready, "What happened in ENG-4711?")
        return request_id

    request_id = copy_context().run(request)
    assert eventually(lambda: f"[{request_id}] Trace lost for {llm.EMBEDDING_MODEL}" in caplog.text)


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
