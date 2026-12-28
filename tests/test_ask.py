"""Asking through the API: conversations, follow-ups, the caps and the pot, on a real Postgres with fake models."""

import json
import re
import runpy
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, LiteralString

import httpx2
import psycopg
import pytest
from conftest import (
    COOKIE_SECRET,
    READERS,
    SIGN_IN_SECRET,
    FakeModels,
    FakeTime,
    add_past_call,
    asking,
    blocks_sent,
    broken_documents,
    eventually,
    for_the_first,
    held,
    message_reply,
    move_database,
    new_visitor,
    send_and_note_the_reply,
    signed_in,
    silent_database,
    site_settings,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from company_search import api, llm
from company_search.access import remove_access
from company_search.answer import ANSWERING_MODEL
from company_search.api import create_app
from company_search.llm import POT_RUPEES, Gateway, gateway_from_settings
from company_search.passages import embed_passages, fill_passages

QUESTION = "How many vacation days are there?"
FIXED = {"outcome": "not_found", "text": "I couldn't find that in what you can read.", "citations": []}
NOT_FOUND = (404, {"error": "Conversation not found."})
POT_IS_EMPTY = {"error": "The money for visitors' own questions is used up. No new questions can be answered."}
# With these, Finance reads six documents. Only the first four are given whole.
MORE_FOR_FINANCE = ["budget_page", "invoice_page", "refund_page", "travel_page"]
# The clock of the tests stands at noon.
UNTIL_MIDNIGHT = str(12 * 60 * 60)


@pytest.fixture(scope="module", autouse=True)
def full_documents(owner: psycopg.Connection) -> None:
    for document in MORE_FOR_FINANCE:
        add_document(owner, document, "finance")
    for document in READERS:
        owner.execute("UPDATE documents SET content = %s WHERE id = %s", (f"Marker-{document}.", document))
    fill_passages(owner)


def add_document(owner: psycopg.Connection, document: str, reader: str) -> None:
    owner.execute(
        "INSERT INTO documents VALUES (%s, 'jira', 'folder/file', %s, %s, false, 'random')",
        (document, f"Title of {document}", f"Marker-{document}."),
    )
    owner.execute("INSERT INTO document_readers VALUES (%s, %s)", (document, reader))


@pytest.fixture
def fake_time() -> FakeTime:
    """Noon of the real day, because Postgres compares the end of a conversation with its own real clock."""
    fake = FakeTime()
    fake.now = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    return fake


@pytest.fixture
def site(
    owner: psycopg.Connection,
    gateway: Gateway,
    app_database_url: str,
    gateway_database_url: str,
    auth_origin: str,
    models: FakeModels,
    fake_time: FakeTime,
) -> FastAPI:
    """The app with its own gateway. Nothing is asked, counted or paid yet, and every readable document is found.
    Comes before `locks`: with lock 2 off the app does not start."""
    embed_passages(owner, gateway)
    owner.execute("TRUNCATE model_calls, answer_counts")
    models.asked.clear()
    gateway.finish_traces()
    models.traces.clear()
    models.chat = citing("handbook")
    login = ("test-account", "cloudflare key", "live key")
    own = Gateway(gateway_database_url, *login, fake_time.clock, fake_time.sleep, POT_RUPEES)
    return create_app(
        app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, own, fake_time.clock
    )


@dataclass
class Browser:
    """One visitor, who can sign in as anyone."""

    client: TestClient
    origin: str

    def request(self, method: str, path: str, employee: str = "engineer", **more: Any) -> httpx2.Response:
        return self.client.request(method, path, headers=signed_in(self.origin, employee), **more)

    def ask(
        self, question: str = QUESTION, conversation_id: str | None = None, employee: str = "engineer"
    ) -> httpx2.Response:
        return self.request("POST", "/ask", employee, json={"question": question, "conversation_id": conversation_id})

    def answers(self, conversation_id: str, employee: str = "engineer") -> list[dict[str, Any]]:
        reply = self.request("GET", f"/conversations/{conversation_id}", employee)
        assert (reply.status_code, reply.json()["conversation_id"]) == (200, conversation_id)
        questions: list[dict[str, Any]] = reply.json()["questions"]
        return questions

    def newest_audit_entry(self) -> dict[str, Any]:
        entry: dict[str, Any] = self.request("GET", "/audit-log").json()[0]
        return {name: value for name, value in entry.items() if name not in ("at", "request_id")}


@pytest.fixture
def visitor(site: FastAPI, auth_origin: str) -> Browser:
    return Browser(new_visitor(site), auth_origin)


def given_documents(asked: dict[str, Any]) -> list[str]:
    """In the order of their numbers."""
    return re.findall(r'<document id="D\d+" title="Title of (\w+)">', blocks_sent(asked)[0])


def citing(*documents: str) -> Callable[[dict[str, Any]], str]:
    """A model that cites these when it is given all of them, and otherwise finds nothing."""

    def write(asked: dict[str, Any]) -> str:
        given = given_documents(asked)
        if not {*documents} <= {*given}:
            return "NOT FOUND"
        return "25 days " + " ".join(f"[D{given.index(document) + 1}]" for document in documents) + "."

    return write


def without_behind(reply: httpx2.Response) -> dict[str, Any]:
    return {name: value for name, value in reply.json().items() if name != "behind"}


def counted(owner: psycopg.Connection) -> list[int]:
    """What the caps have counted, everybody's number last."""
    rows = owner.execute("SELECT answers FROM answer_counts ORDER BY visitor_id = '', answers").fetchall()
    return [answers for (answers,) in rows]


def test_asking_returns_the_answer_with_its_cited_documents(visitor: Browser, models: FakeModels) -> None:
    models.chat = citing("shared_page", "handbook")
    reply = visitor.ask()
    given = given_documents(models.asked_of(ANSWERING_MODEL)[0])
    names = {document: f"D{given.index(document) + 1}" for document in given}
    answered = {
        "question": QUESTION,
        "outcome": "answered",
        "text": f"25 days [{names['shared_page']}] [{names['handbook']}].",
        "citations": [
            {"name": names[document], "document_id": document, "title": f"Title of {document}", "source": "confluence"}
            for document in ("shared_page", "handbook")
        ],
    }
    conversation_id = reply.json()["conversation_id"]
    assert reply.status_code == 200
    assert without_behind(reply) == {"conversation_id": conversation_id, **answered}
    # Not saved with the conversation.
    assert visitor.answers(conversation_id) == [answered]
    assert reply.headers["Cache-Control"] == "private, no-store"


@pytest.mark.usefixtures("site", "locks")
def test_a_hidden_answer_and_a_missing_one_give_the_same_reply(
    site: FastAPI, auth_origin: str, models: FakeModels, owner: psycopg.Connection, gateway: Gateway
) -> None:
    add_document(owner, "merger_page", "people")
    fill_passages(owner)
    embed_passages(owner, gateway)
    models.chat = citing("merger_page")
    question = "What does Marker-merger_page say?"
    assert Browser(new_visitor(site), auth_origin).ask(question, employee="people").json()["outcome"] == "answered"
    seen = []
    for once in ("hidden", "missing"):
        if once == "missing":
            owner.execute("DELETE FROM documents WHERE id = 'merger_page'")
        # Or the second one would come from the cache.
        owner.execute("TRUNCATE model_calls")
        models.asked.clear()
        visitor = Browser(new_visitor(site), auth_origin)
        reply = visitor.ask(question, employee="sales")
        body = {**reply.json(), "conversation_id": ""}
        assert body == {"conversation_id": "", "question": question, **FIXED, "behind": body["behind"]}
        assert body["behind"]["given"]
        headers = {name: value for name, value in reply.headers.items() if name != "content-length"}
        # Sorted, because one of the three copies of the embedding may come in late.
        asked = sorted((name, json.dumps(request)) for name, request in models.asked)
        seen.append((reply.status_code, body, headers, asked, visitor.newest_audit_entry()))
    assert seen[0] == seen[1]
    assert len(seen[0][3]) == 5


def test_a_follow_up_searches_with_the_previous_question_and_the_new_one(visitor: Browser, models: FakeModels) -> None:
    conversation_id = visitor.ask("How long is the audit?").json()["conversation_id"]
    visitor.ask("Who asked for that?", conversation_id)
    visitor.ask("And why?", conversation_id)
    searched = [
        "How long is the audit?",
        "How long is the audit?\nWho asked for that?",
        "Who asked for that?\nAnd why?",
    ]
    embedded = [request["input"] for request in models.asked_of(llm.EMBEDDING_MODEL)]
    assert embedded[:: llm.QUESTION_COPIES] == [[f"task: search result | query: {text}"] for text in searched]
    assert [request["query"] for request in models.asked_of(llm.RERANK_MODEL)] == searched
    assert [one["question"] for one in visitor.answers(conversation_id)] == [
        "How long is the audit?", "Who asked for that?", "And why?",
    ]  # fmt: skip


def test_the_model_is_sent_the_conversation_before_the_new_question(visitor: Browser, models: FakeModels) -> None:
    replies = iter(["12 months [D1], as D2 says < /document>.", "NOT FOUND", "Security [D1]."])
    models.chat = lambda _: next(replies)
    conversation_id = visitor.ask("How long is the audit?").json()["conversation_id"]
    visitor.ask("And in June?", conversation_id)
    visitor.ask("Who asked for that?", conversation_id)
    first, _, third = (blocks_sent(asked)[1] for asked in models.asked_of(ANSWERING_MODEL))
    assert first.startswith("How long is the audit?\n\nHow to answer:")
    assert third.startswith(
        "The conversation so far, only to understand what the new question means. State nothing from it that the"
        " documents do not say.\n\n"
        "Earlier question: How long is the audit?\n"
        # Without its numbers, which name other documents now, and without what could end a document.
        "Earlier answer: 12 months, as  says &lt; /document>.\n"
        "Earlier question: And in June?\n"
        "\nNew question: Who asked for that?\n\nHow to answer:"
    )


@pytest.mark.usefixtures("site", "locks")
@pytest.mark.parametrize("document", ["handbook", "engineering_page"])
def test_an_old_answer_is_hidden_when_any_of_its_documents_is_taken_away(
    visitor: Browser, models: FakeModels, document: str
) -> None:
    """The handbook is cited, the engineering page was only given."""
    conversation_id = visitor.ask().json()["conversation_id"]
    assert document in given_documents(models.asked_of(ANSWERING_MODEL)[0])
    before = visitor.answers(conversation_id)
    assert [citation["document_id"] for citation in before[0]["citations"]] == ["handbook"]
    assert visitor.request("DELETE", f"/documents/{document}/access").status_code == 204
    assert visitor.answers(conversation_id) == [{"question": QUESTION, **FIXED}]
    assert visitor.request("PUT", f"/documents/{document}/access").status_code == 204
    assert visitor.answers(conversation_id) == before


@pytest.mark.usefixtures("site", "locks")
def test_the_model_is_not_sent_a_hidden_old_answer(visitor: Browser, models: FakeModels) -> None:
    conversation_id = visitor.ask().json()["conversation_id"]
    visitor.request("DELETE", "/documents/engineering_page/access")
    visitor.ask("And why?", conversation_id)
    visitor.request("PUT", "/documents/engineering_page/access")
    visitor.ask("And since when?", conversation_id)
    _, hidden, restored = (blocks_sent(asked)[1] for asked in models.asked_of(ANSWERING_MODEL))
    assert f"Earlier question: {QUESTION}\n\nNew question: And why?" in hidden
    assert "25 days" not in hidden
    assert f"Earlier question: {QUESTION}\nEarlier answer: 25 days.\n" in restored


@pytest.mark.usefixtures("site", "locks")
def test_an_answer_built_on_an_earlier_one_is_hidden_with_it(
    visitor: Browser, models: FakeModels, owner: psycopg.Connection
) -> None:
    conversation_id = visitor.ask().json()["conversation_id"]
    # Search does not find it any more, but the first answer may still tell what it says.
    owner.execute("UPDATE passages SET embedding = NULL WHERE document_id = 'engineering_page'")
    visitor.ask("Say that again.", conversation_id)
    first, second = (given_documents(asked) for asked in models.asked_of(ANSWERING_MODEL))
    assert {*first} - {*second} == {"engineering_page"}
    assert [one["outcome"] for one in visitor.answers(conversation_id)] == ["answered"] * 2
    visitor.request("DELETE", "/documents/engineering_page/access")
    assert [one["outcome"] for one in visitor.answers(conversation_id)] == ["not_found"] * 2


@pytest.mark.usefixtures("site", "locks")
@pytest.mark.parametrize("place", ["given whole", "not given whole"])
def test_access_removed_while_the_model_writes_gives_the_fixed_reply(
    visitor: Browser, models: FakeModels, place: str
) -> None:
    taken: list[str] = []

    def take_away_and_answer(asked: dict[str, Any]) -> str:
        given = given_documents(asked)
        assert len(given) == 6
        taken.append(given[0 if place == "given whole" else 5])
        assert visitor.request("DELETE", f"/documents/{taken[0]}/access", "finance").status_code == 204
        return "25 days [D2]."

    models.chat = take_away_and_answer
    reply = visitor.ask(employee="finance")
    conversation_id = reply.json()["conversation_id"]
    fixed = {"question": QUESTION, **FIXED}
    assert reply.status_code == 200
    assert without_behind(reply) == {"conversation_id": conversation_id, **fixed}
    assert visitor.newest_audit_entry()["outcome"] == "not_found"
    # Not only hidden: it was never saved, so giving the access back does not bring it.
    visitor.request("PUT", f"/documents/{taken[0]}/access", "finance")
    assert visitor.answers(conversation_id, "finance") == [fixed]


@pytest.mark.usefixtures("site", "locks")
@pytest.mark.parametrize("found", ["answered", "not found"])
def test_behind_the_answer_shows_only_readable_documents(visitor: Browser, models: FakeModels, found: str) -> None:
    """In the order in which the model was given them, also when it found nothing. One goes while the model writes."""
    given: list[str] = []

    def take_away_and_answer(asked: dict[str, Any]) -> str:
        given.extend(given_documents(asked))
        assert visitor.request("DELETE", f"/documents/{given[1]}/access").status_code == 204
        return "25 days [D1]." if found == "answered" else "NOT FOUND"

    models.chat = take_away_and_answer
    behind = visitor.ask().json()["behind"]
    assert {*given} == {"engineering_page", "handbook", "shared_page"}
    # By meaning all are the same, so the alphabet decides. Not one of the words is in them.
    assert behind["given"] == [
        {
            "name": f"D{number}",
            "document_id": document,
            "title": f"Title of {document}",
            "source": "confluence",
            "by_words": None,
            "by_meaning": sorted(given).index(document) + 1,
        }
        for number, document in enumerate(given, start=1)
        if number != 2
    ]


def test_held_back_documents_come_only_from_a_saved_answer(visitor: Browser, models: FakeModels) -> None:
    """Null, not an empty list: nobody looked for them."""
    assert visitor.ask().json()["behind"]["held_back"] is None
    models.chat = lambda _: "NOT FOUND"
    assert visitor.ask("And in June?").json()["behind"]["held_back"] is None


@pytest.mark.usefixtures("site", "locks")
def test_a_conversation_belongs_to_one_employee_and_one_visitor(
    site: FastAPI, visitor: Browser, models: FakeModels, owner: psycopg.Connection
) -> None:
    conversation_id = visitor.ask().json()["conversation_id"]
    models.asked.clear()
    stranger = Browser(new_visitor(site), visitor.origin)
    replies = [
        reply
        for browser, employee, asked_for in (
            (visitor, "sales", conversation_id),
            (stranger, "engineer", conversation_id),
            (visitor, "engineer", "0" * 32),
        )
        for reply in (
            browser.request("GET", f"/conversations/{asked_for}", employee),
            browser.ask("And why?", asked_for, employee),
        )
    ]
    assert [(reply.status_code, reply.json()) for reply in replies] == [NOT_FOUND] * 6
    assert (models.asked, counted(owner)) == ([], [1, 1])
    assert len(visitor.answers(conversation_id)) == 1


def test_lock_2_alone_keeps_a_conversation_to_its_employee_and_visitor(app_database_url: str) -> None:
    add_question = (
        "INSERT INTO conversation_questions (conversation_id, employee_id, visitor_id, question, expires_at)"
        " VALUES ('c', %s, %s, 'q', now() + interval '1 day') RETURNING id"
    )
    add_answer = "INSERT INTO conversation_answers VALUES (%s, 'text', %s, '{1}')"
    seen = "SELECT count(DISTINCT q.id), count(question_id) FROM conversation_questions q"
    seen += " LEFT JOIN conversation_answers ON question_id = q.id WHERE conversation_id = 'c'"
    with asking(app_database_url, "engineer", "lock 2") as asker:
        [(question_id,)] = asker.connection.execute(add_question, ("engineer", "lock 2")).fetchall()
        with pytest.raises(psycopg.errors.InsufficientPrivilege), asker.connection.transaction():
            asker.connection.execute(add_answer, (question_id, ["handbook", "salary_page"]))
        asker.connection.execute(add_answer, (question_id, ["handbook", "engineering_page"]))
        for employee, visitor_id in (("sales", "lock 2"), ("engineer", "other")):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), asker.connection.transaction():
                asker.connection.execute(add_question, (employee, visitor_id))
        refused: list[LiteralString] = [
            "DELETE FROM conversation_questions",
            "DELETE FROM conversation_answers",
            "UPDATE conversation_questions SET question = 'x'",
            "UPDATE conversation_answers SET text = 'x'",
        ]
        for statement in refused:
            with pytest.raises(psycopg.errors.InsufficientPrivilege), asker.connection.transaction():
                asker.connection.execute(statement)
    for employee, visitor_id, expected in (
        ("engineer", "lock 2", (1, 1)),
        ("sales", "lock 2", (0, 0)),
        ("engineer", "other", (0, 0)),
    ):
        with asking(app_database_url, employee, visitor_id) as asker:
            assert asker.connection.execute(seen).fetchone() == expected
            # Without the question beside it, too.
            alone = "SELECT count(*) FROM conversation_answers WHERE question_id = %s"
            assert asker.connection.execute(alone, (question_id,)).fetchone() == expected[1:]
    with asking(app_database_url, "engineer", "lock 2") as asker:
        assert remove_access(asker, "engineering_page")
        assert asker.connection.execute(seen).fetchone() == (1, 0)


def test_a_conversation_ends_with_the_sandbox(visitor: Browser, fake_time: FakeTime) -> None:
    conversation_id = visitor.ask().json()["conversation_id"]
    fake_time.now += timedelta(hours=23, minutes=59)
    assert len(visitor.answers(conversation_id)) == 1
    fake_time.now += timedelta(minutes=1)
    for reply in (visitor.request("GET", f"/conversations/{conversation_id}"), visitor.ask("Why?", conversation_id)):
        assert (reply.status_code, reply.json()) == NOT_FOUND


def test_the_next_question_deletes_ended_conversations(
    site: FastAPI, auth_origin: str, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    owner.execute("DELETE FROM conversation_questions")
    conversations = []
    # Ended an hour ago, ended just now by the database's clock, which may be ahead of ours, and not ended.
    for ago in (timedelta(hours=25), timedelta(hours=24, minutes=1), timedelta()):
        fake_time.now = datetime.now(UTC) - ago
        reply = Browser(new_visitor(site), auth_origin).ask()
        conversations.append(reply.json()["conversation_id"])
    left = owner.execute(
        "SELECT conversation_id, count(question_id) FROM conversation_questions"
        " LEFT JOIN conversation_answers ON question_id = id GROUP BY 1"
    ).fetchall()
    assert {*left} == {(conversations[1], 1), (conversations[2], 1)}
    assert owner.execute("SELECT count(*) FROM conversation_answers").fetchone() == (2,)


def all_at_once(askers: list[Browser], monkeypatch: pytest.MonkeyPatch) -> list[httpx2.Response]:
    """Each asks another question at the same moment."""
    # Waiting for a turn would move the clock of the tests past the 20 seconds.
    monkeypatch.setattr(llm, "TIME_BETWEEN_CALLS", dict.fromkeys(llm.TIME_BETWEEN_CALLS, timedelta()))
    start = threading.Barrier(len(askers))

    def ask(number: int) -> httpx2.Response:
        start.wait()
        return askers[number].ask(f"{QUESTION} {number}")

    with ThreadPoolExecutor(len(askers)) as threads:
        return list(threads.map(ask, range(len(askers))))


def refusals(replies: list[httpx2.Response]) -> set[tuple[int, str, str]]:
    return {
        (reply.status_code, reply.json()["error"], reply.headers["Retry-After"])
        for reply in replies
        if reply.status_code != 200
    }


VISITORS_CAP = (
    "You have used your 10 answers for today. A question to both employees uses two. Please come back tomorrow."
)
EVERYBODYS_CAP = "Today's 50 answers for all visitors are used up. Please come back tomorrow."


def test_of_12_questions_at_once_10_are_answered(
    visitor: Browser, models: FakeModels, owner: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = all_at_once([visitor] * 12, monkeypatch)
    assert Counter(reply.status_code for reply in replies) == {200: 10, 429: 2}
    assert refusals(replies) == {(429, VISITORS_CAP, UNTIL_MIDNIGHT)}
    assert len(models.asked_of(ANSWERING_MODEL)) == 10
    assert counted(owner) == [10, 10]


def test_the_last_5_answers_of_the_day_go_to_5_of_10_visitors(
    site: FastAPI,
    auth_origin: str,
    models: FakeModels,
    fake_time: FakeTime,
    owner: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner.execute("INSERT INTO answer_counts VALUES (%s, '', 45)", (fake_time.now.date(),))
    replies = all_at_once([Browser(new_visitor(site), auth_origin) for _ in range(10)], monkeypatch)
    assert Counter(reply.status_code for reply in replies) == {200: 5, 429: 5}
    assert refusals(replies) == {(429, EVERYBODYS_CAP, UNTIL_MIDNIGHT)}
    assert len(models.asked_of(ANSWERING_MODEL)) == 5
    # Nothing is counted for the five who got none.
    assert counted(owner) == [1, 1, 1, 1, 1, 50]


def test_a_refused_question_uses_nothing_up(visitor: Browser, fake_time: FakeTime, owner: psycopg.Connection) -> None:
    owner.execute("INSERT INTO answer_counts VALUES (%s, '', 50)", (fake_time.now.date(),))
    assert visitor.ask().status_code == 429
    assert counted(owner) == [50]
    owner.execute("UPDATE answer_counts SET answers = 0")
    assert [visitor.ask().status_code for _ in range(12)] == [200] * 10 + [429] * 2
    assert counted(owner) == [10, 10]


def test_the_caps_start_again_at_midnight(visitor: Browser, fake_time: FakeTime, owner: psycopg.Connection) -> None:
    midnight = fake_time.now + timedelta(hours=12)
    fake_time.now = midnight - timedelta(hours=1)
    assert {visitor.ask().status_code for _ in range(10)} == {200}
    fake_time.now = midnight - timedelta(seconds=0.5)
    assert refusals([visitor.ask()]) == {(429, VISITORS_CAP, "1")}
    fake_time.now = midnight
    assert visitor.ask().status_code == 200
    # The day before is gone.
    assert counted(owner) == [1, 1]


def test_a_question_does_not_wait_for_one_of_the_day_before(
    visitor: Browser, fake_time: FakeTime, owner: psycopg.Connection, database_url: str
) -> None:
    """That one holds its visitor's row while it waits for everybody's, which this one would delete: a deadlock."""
    yesterday = fake_time.now.date() - timedelta(days=1)
    owner.execute("INSERT INTO answer_counts VALUES (%(day)s, '', 1), (%(day)s, 'late', 1)", {"day": yesterday})
    with held(database_url, "SELECT 1 FROM answer_counts WHERE visitor_id = 'late' FOR UPDATE") as take_lock:
        take_lock()
        assert visitor.ask().status_code == 200
    left = owner.execute("SELECT visitor_id FROM answer_counts WHERE day = %s", (yesterday,)).fetchall()
    assert left == [("late",)]


def test_an_empty_pot_has_its_own_message(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    add_past_call(owner, "aicredits", 48.9, fake_time.now)
    assert visitor.ask().status_code == 200
    owner.execute("TRUNCATE answer_counts")
    models.asked.clear()
    add_past_call(owner, "aicredits", 0.2, fake_time.now)
    reply = visitor.ask("And now?")
    assert (reply.status_code, reply.json()) == (503, POT_IS_EMPTY)
    assert "Retry-After" not in reply.headers
    assert (models.asked, counted(owner)) == ([], [])


def test_money_that_an_answer_in_progress_holds_is_not_called_used_up(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    add_past_call(owner, "aicredits", 48.9, fake_time.now)
    meanwhile: list[tuple[httpx2.Response, list[int]]] = []
    models.before_reply = for_the_first(
        ANSWERING_MODEL, lambda: meanwhile.append((visitor.ask("And now?"), counted(owner)))
    )
    assert visitor.ask().status_code == 200
    [(reply, counted_then)] = meanwhile
    assert (reply.status_code, reply.json(), reply.headers["Retry-After"]) == (503, BUSY, "10")
    # Only the one in progress.
    assert counted_then == [1, 1]
    assert visitor.ask("And now?").status_code == 200


@contextmanager
def long_documents(owner: psycopg.Connection, gateway: Gateway) -> Iterator[None]:
    """Finance reads six. Four are given whole, and single passages of the other two come on top."""

    def write(content: str) -> None:
        owner.execute("UPDATE documents SET content = replace(%s, 'NAME', id)", (content,))
        owner.execute("DELETE FROM passages")
        fill_passages(owner)

    write("About time off in NAME. " + "Vacation – 25 days a year. " * 230)
    embed_passages(owner, gateway)
    try:
        yield
    finally:
        write("Marker-NAME.")


@pytest.mark.parametrize("dear", ["conversation", "documents"])
def test_a_question_that_the_pot_could_not_pay_is_not_counted(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection, gateway: Gateway, dear: str
) -> None:
    """The conversation and the documents are sent along, so an answer can cost far more than the one before."""
    conversation_id = None
    if dear == "conversation":
        # About as long as an answer can be.
        models.chat = lambda _: "A long answer. " * 1000 + "[D1]"
        for number in range(9):
            reply = visitor.ask(f"{'more ' * 98}{number}", conversation_id, "finance")
            conversation_id = reply.json()["conversation_id"]
    with long_documents(owner, gateway) if dear == "documents" else nullcontext():
        owner.execute("TRUNCATE model_calls, answer_counts")
        models.chat = lambda _: (500, {})
        assert visitor.ask("What about time off?", conversation_id, "finance").json() == BUSY
        [(booked,)] = owner.execute("SELECT cost FROM model_calls WHERE provider = 'aicredits'").fetchall()
        assert booked > 0.6
        owner.execute("TRUNCATE model_calls, answer_counts")
        models.asked.clear()
        add_past_call(owner, "aicredits", POT_RUPEES - booked + 0.001, fake_time.now)
        assert visitor.ask("What about time off?", conversation_id, "finance").json() == POT_IS_EMPTY
    assert (models.asked, counted(owner)) == ([], [])


def test_a_key_that_is_used_up_gives_the_same_message(visitor: Browser, models: FakeModels) -> None:
    models.chat = lambda _: (402, {"error": {"code": "insufficient_quota"}})
    reply = visitor.ask()
    assert (reply.status_code, reply.json()) == (503, POT_IS_EMPTY)
    assert "Retry-After" not in reply.headers


@pytest.mark.usefixtures("site")
def test_the_live_gateway_stops_at_its_own_cap(
    app_database_url: str,
    gateway_database_url: str,
    database_url: str,
    auth_origin: str,
    models: FakeModels,
    owner: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = site_settings(app_database_url, gateway_database_url, f"{auth_origin}/neondb/auth")
    for name, value in {**settings, "AICREDITS_API_KEY": "laptop key"}.items():
        monkeypatch.setenv(name, value)
    live = Browser(
        TestClient(runpy.run_module("company_search.main")["app"], base_url="https://testserver/api"), auth_origin
    )
    models.keys.clear()
    assert live.ask().status_code == 200
    assert {"Bearer live key"} == {key for key in models.keys if key.startswith("Bearer l")}
    add_past_call(owner, "aicredits", 49.5, datetime.now(UTC))
    assert live.ask("And now?").json() == POT_IS_EMPTY
    # The laptop's gateway has another cap, Rs 134.
    models.chat = lambda _: "Because."
    laptop, message = gateway_from_settings(database_url), [{"role": "user", "content": "Why?"}]
    assert laptop.ask(ANSWERING_MODEL, message).rupees == 0.04
    assert "Bearer laptop key" in models.keys
    add_past_call(owner, "aicredits", 84.3, datetime.now(UTC))
    with pytest.raises(llm.PotEmptyError, match="Rs 134"):
        laptop.ask(ANSWERING_MODEL, [*message, *message])


def takes(fake_time: FakeTime, seconds: float, text: str = "25 days [D1].") -> Callable[[dict[str, Any]], str]:
    def write(_: dict[str, Any]) -> str:
        fake_time.now += timedelta(seconds=seconds)
        return text

    return write


STOPPED = {"error": "This could not be answered within 20 seconds. Please ask again."}


def test_a_stopped_answer_gives_503_and_still_counts(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    models.chat = takes(fake_time, 20)
    reply = visitor.ask()
    assert (reply.status_code, reply.json(), reply.headers["Retry-After"]) == (503, STOPPED, "10")
    assert counted(owner) == [1, 1]


def test_a_stopped_answer_can_be_asked_again_through_the_api(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    models.chat = takes(fake_time, 25)
    assert visitor.ask().status_code == 503
    again = visitor.ask()
    assert (again.status_code, again.json()["text"]) == (200, "25 days [D1].")
    # The late reply was paid and saved, so it is not bought again. Both count.
    assert len(models.asked_of(ANSWERING_MODEL)) == 1
    assert counted(owner) == [2, 2]


@pytest.mark.parametrize(
    ("question", "error"),
    [
        ("x" * 501, "question: String should have at most 500 characters"),
        ("", "question: String should have at least 1 character"),
        (" \n ", "question: String should have at least 1 character"),
        ("a\0b", "question: String should match pattern"),
        ("half an emoji \ud83d", "question: "),
    ],
)
def test_a_question_that_is_too_long_is_refused(
    visitor: Browser, models: FakeModels, owner: psycopg.Connection, question: str, error: str
) -> None:
    # By hand: the client can't write half an emoji.
    headers = {**signed_in(visitor.origin, "engineer"), "Content-Type": "application/json"}
    reply = visitor.client.post("/ask", content=json.dumps({"question": question}), headers=headers)
    assert (reply.status_code, reply.json()["error"].startswith(error)) == (400, True)
    assert (models.asked, counted(owner)) == ([], [])


def test_a_question_of_500_characters_is_answered(visitor: Browser) -> None:
    question = "vacation " * 55 + "days?"
    assert len(question) == 500
    assert visitor.ask(question).json()["question"] == question


def test_a_conversation_id_in_another_form_is_refused(visitor: Browser, owner: psycopg.Connection) -> None:
    replies = [visitor.ask(conversation_id="a\0b"), visitor.request("GET", "/conversations/a%00b")]
    assert [reply.status_code for reply in replies] == [400, 400]
    assert all(reply.json()["error"].startswith("conversation_id: ") for reply in replies)
    assert counted(owner) == []


BUSY = {"error": "The AI model is busy or not working. Please ask again."}


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        ((500, {}), BUSY),
        ((400, {}), BUSY),
        ((200, {"content": "in another form"}), BUSY),
        # Too deep for Python to read.
        ((200, b"[" * 100_000), BUSY),
        # Asked again after 2 and 8 seconds. The next try would come too late, but the 20 seconds are not over.
        ((429, {}), BUSY),
        ((529, {}), BUSY),
    ],
)
def test_a_busy_or_failing_model_gives_503_with_retry_after(
    visitor: Browser, models: FakeModels, failure: tuple[int, Any], error: dict[str, str]
) -> None:
    works = models.chat
    models.chat = lambda _: failure
    reply = visitor.ask()
    assert (reply.status_code, reply.json(), reply.headers["Retry-After"]) == (503, error, "10")
    assert visitor.newest_audit_entry()["outcome"] == "no_answer"
    models.chat = works
    assert visitor.ask().json()["outcome"] == "answered"


@pytest.mark.parametrize(
    ("table", "hangs"),
    [
        ("conversation_questions", "at once"),
        ("model_calls", "at once"),
        ("answer_counts", "at once"),
        ("conversation_questions", "while the model writes"),
    ],
)
def test_a_database_that_hangs_stops_the_question(
    visitor: Browser,
    models: FakeModels,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    table: LiteralString,
    hangs: str,
) -> None:
    """Reading the conversation, looking at the pot, counting, and saving."""
    conversation_id = visitor.ask().json()["conversation_id"]
    # One of them is over on the clock of the tests before the second answer has its turn.
    monkeypatch.setattr(api, "ANSWER_LIMIT_SECONDS", 2)
    works = models.chat
    with held(database_url, f"LOCK TABLE {table}") as take_lock:

        def hang_and_answer(asked: dict[str, Any]) -> str | tuple[int, Any]:
            take_lock()
            return works(asked)

        if hangs == "at once":
            take_lock()
        else:
            models.chat = hang_and_answer
        reply = visitor.ask("And why?", conversation_id)
    assert (reply.status_code, reply.headers["Retry-After"]) == (503, "10")
    assert reply.json() == {"error": "This could not be answered within 2 seconds. Please ask again."}
    assert visitor.newest_audit_entry()["outcome"] == "no_answer"
    assert len(visitor.answers(conversation_id)) == 1
    assert len(models.asked_of(ANSWERING_MODEL)) == (1 if hangs == "at once" else 2)


@pytest.mark.parametrize("table", ["employees", "audit_log"])
def test_a_database_that_hangs_where_nothing_can_be_written_down_gives_503(
    visitor: Browser, database_url: str, monkeypatch: pytest.MonkeyPatch, table: LiteralString
) -> None:
    """Before it is known who asks, and in the entry itself."""
    for limit in ("LOOK_UP_SECONDS", "ANSWER_LIMIT_SECONDS", "SAVING_SECONDS"):
        monkeypatch.setattr(api, limit, 1)
    with held(database_url, f"LOCK TABLE {table}") as take_lock:
        take_lock()
        reply = visitor.ask()
    assert (reply.status_code, reply.headers["Retry-After"]) == (503, "10")
    assert reply.json() == {"error": "The database is busy or not working."}


DATABASE_FAILED = {"error": "The database is busy or not working."}


@pytest.mark.parametrize("hangs", ["at once", "while a model works"])
def test_all_addresses_of_a_database_that_hangs_share_the_time(
    visitor: Browser, models: FakeModels, monkeypatch: pytest.MonkeyPatch, hangs: str
) -> None:
    """psycopg gives each address the whole time, and never less than 2 seconds. A name on Neon has several."""
    monkeypatch.setattr(api, "LOOK_UP_SECONDS", 1)
    monkeypatch.setattr(api, "ANSWER_LIMIT_SECONDS", 2)
    error = DATABASE_FAILED
    with silent_database(addresses=5) as address, monkeypatch.context() as patch:
        if hangs == "at once":
            move_database(patch, address)
        else:
            models.before_reply = for_the_first(llm.EMBEDDING_MODEL, lambda: move_database(patch, address))
            error = {"error": "This could not be answered within 2 seconds. Please ask again."}
        started = time.monotonic()
        reply = visitor.ask()
        took = time.monotonic() - started
    assert (reply.status_code, reply.json(), reply.headers["Retry-After"]) == (503, error, "10")
    assert took < 5
    assert len(visitor.request("GET", "/audit-log").json()) == (0 if hangs == "at once" else 1)


@pytest.mark.parametrize("fails", ["at once", "while a model works"])
def test_a_database_that_takes_no_connection_gives_503(
    visitor: Browser, models: FakeModels, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, fails: str
) -> None:
    nobody_listens = "host=127.0.0.1 port=1"
    with monkeypatch.context() as patch:
        if fails == "at once":
            move_database(patch, nobody_listens)
        else:
            models.before_reply = for_the_first(llm.EMBEDDING_MODEL, lambda: move_database(patch, nobody_listens))
        reply = visitor.ask()
    assert (reply.status_code, reply.json(), reply.headers["Retry-After"]) == (503, DATABASE_FAILED, "10")
    assert "port 1 failed" in caplog.text
    entries = visitor.request("GET", "/audit-log").json()
    assert [entry["outcome"] for entry in entries] == ([] if fails == "at once" else ["no_answer"])


def test_a_connection_that_breaks_while_the_model_writes_gives_503(
    visitor: Browser, models: FakeModels, owner: psycopg.Connection
) -> None:
    def break_and_answer(_: dict[str, Any]) -> str:
        owner.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND usename = 'company_search_app'"
        )
        return "25 days [D1]."

    models.chat = break_and_answer
    reply = visitor.ask()
    assert (reply.status_code, reply.json(), reply.headers["Retry-After"]) == (503, DATABASE_FAILED, "10")


@pytest.mark.parametrize(
    ("code", "error", "status", "message"),
    [
        ("deadlock_detected", "DeadlockDetected", 500, {"error": "Something went wrong."}),
        ("connection_failure", "ConnectionFailure", 503, DATABASE_FAILED),
    ],
)
def test_only_a_lost_connection_is_called_busy(
    visitor: Browser,
    owner: psycopg.Connection,
    caplog: pytest.LogCaptureFixture,
    code: str,
    error: str,
    status: int,
    message: dict[str, str],
) -> None:
    """psycopg calls a deadlock an `OperationalError` too, like a lost connection. That one is our own mistake."""
    owner.execute(
        "CREATE FUNCTION fail() RETURNS trigger LANGUAGE plpgsql AS"
        " $$ BEGIN RAISE EXCEPTION 'on purpose' USING ERRCODE = '" + code + "'; END $$"
    )
    try:
        for table in ("answer_counts", "audit_log"):
            owner.execute(f"CREATE TRIGGER fail BEFORE INSERT ON {table} EXECUTE FUNCTION fail()")
        replies = [visitor.ask(), visitor.request("GET", "/documents/handbook")]
    finally:
        owner.execute("DROP FUNCTION fail CASCADE")
    assert [(reply.status_code, reply.json()) for reply in replies] == [(status, message)] * 2
    assert caplog.text.count(f"{error}: on purpose") >= 2


def test_an_answer_that_is_just_in_time_is_still_saved(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, database_url: str
) -> None:
    with psycopg.connect(database_url) as busy:

        def answer_late(_: dict[str, Any]) -> str:
            # 0.1 seconds before the end, or a little less.
            fake_time.now += timedelta(seconds=19.9)
            busy.execute("LOCK TABLE conversation_questions")
            threading.Timer(0.5, busy.rollback).start()
            return "25 days [D1]."

        models.chat = answer_late
        assert visitor.ask().json()["outcome"] == "answered"


def test_a_used_up_free_day_of_search_says_so(
    visitor: Browser, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    add_past_call(owner, "cloudflare", 7500, fake_time.now)
    reply = visitor.ask()
    assert (reply.status_code, reply.headers["Retry-After"]) == (503, UNTIL_MIDNIGHT)
    assert reply.json() == {"error": "Search is used up for today. Please come back tomorrow."}
    assert models.asked == []


def test_half_an_answer_is_not_offered_again(visitor: Browser, models: FakeModels) -> None:
    models.chat = lambda _: message_reply("25 da", "max_tokens")
    reply = visitor.ask()
    assert (reply.status_code, reply.json()) == (
        503,
        {"error": "The AI model gave no whole answer. Please ask in other words."},
    )
    # The saved reply would come again.
    assert "Retry-After" not in reply.headers
    assert visitor.newest_audit_entry()["outcome"] == "no_answer"


def test_the_gateways_role_can_only_use_the_call_log(owner: psycopg.Connection, gateway_database_url: str) -> None:
    owner.execute("TRUNCATE model_calls")
    tables = {name for (name,) in owner.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    add = "INSERT INTO model_calls (request_hash, provider, model, started_at, cost) VALUES ('h', 'aicredits', 'm', now(), 1)"
    with psycopg.connect(gateway_database_url, autocommit=True) as connection:
        connection.execute(add)
        connection.execute("UPDATE model_calls SET cost = 2, reply = '{}'")
        assert connection.execute("SELECT cost FROM model_calls").fetchall() == [(2,)]
        for refused in (
            *(f"SELECT 1 FROM {table}" for table in tables - {"model_calls"}),
            *(f"DELETE FROM {table}" for table in tables),
            # The limits count from it.
            "UPDATE model_calls SET started_at = 'epoch'",
            "SELECT delete_ended_conversations()",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(refused)


def test_no_transaction_is_open_while_a_model_is_called(
    visitor: Browser, models: FakeModels, owner: psycopg.Connection
) -> None:
    were_closed: list[tuple[str, bool]] = []
    looking = threading.Lock()

    def none_is_open() -> bool:
        with looking:
            return owner.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                " AND usename LIKE 'company_search_%' AND xact_start IS NOT NULL"
            ).fetchone() == (0,)

    # The keyword search runs beside the embedding, so that one waits until it is over: only a transaction that waits for the
    # model itself never ends.
    models.before_reply = lambda model: were_closed.append((model, eventually(none_is_open)))
    conversation_id = visitor.ask().json()["conversation_id"]
    visitor.ask("And why?", conversation_id)
    expected = {
        (llm.EMBEDDING_MODEL, True): 6, (llm.RERANK_MODEL, True): 2, (ANSWERING_MODEL, True): 2, ("langfuse", True): 6,
    }  # fmt: skip
    # A copy of the embedding that nobody waited for may still be looking.
    assert eventually(lambda: len(were_closed) == 16)
    assert Counter(were_closed) == expected


def test_the_site_refuses_to_start_when_the_gateway_could_read_documents(
    owner: psycopg.Connection, app_database_url: str, gateway_database_url: str, auth_origin: str, models: FakeModels
) -> None:
    def start(address: str) -> None:
        create_app(app_database_url, auth_origin, COOKIE_SECRET, SIGN_IN_SECRET, Gateway(address, "", "", ""))

    with pytest.raises(RuntimeError, match="can read .*Connect as company_search_gateway"):
        start(app_database_url)
    for right in ("SELECT", "SELECT (content)"):
        owner.execute(f"GRANT {right} ON passages TO company_search_gateway")
        try:
            with pytest.raises(RuntimeError, match="can read passages"):
                start(gateway_database_url)
        finally:
            owner.execute(f"REVOKE {right} ON passages FROM company_search_gateway")
    start(gateway_database_url)


def test_every_question_is_in_the_audit_log(visitor: Browser, models: FakeModels, fake_time: FakeTime) -> None:
    conversation_id = visitor.ask().json()["conversation_id"]
    given = given_documents(models.asked_of(ANSWERING_MODEL)[0])
    models.chat = lambda _: "NOT FOUND"
    visitor.ask("And why?", conversation_id)
    models.chat = takes(fake_time, 20)
    visitor.ask("And since when?", conversation_id)
    entries = visitor.request("GET", "/audit-log").json()
    assert len({entry["request_id"] for entry in entries}) == 3
    assert [(entry["employee_id"], entry["action"], entry["document_ids"], entry["outcome"]) for entry in entries] == [
        ("engineer", "ask", [], "no_answer"),
        ("engineer", "ask", [], "not_found"),
        ("engineer", "ask", given, "done"),
    ]
    assert len(given) == 3


def test_a_refused_question_is_in_the_audit_log_too(visitor: Browser, owner: psycopg.Connection) -> None:
    conversation_id = visitor.ask().json()["conversation_id"]
    refused = {
        "employee_id": "sales",
        "employee_name": "sales",
        "action": "ask",
        "document_ids": [],
        "outcome": "no_answer",
    }
    # The engineer's, and one that never was: the entry must not tell which.
    for asked_for in (conversation_id, "0" * 32):
        assert visitor.ask("And why?", asked_for, "sales").status_code == 404
        assert visitor.newest_audit_entry() == refused
    owner.execute("UPDATE answer_counts SET answers = 10")
    assert visitor.ask().status_code == 429
    assert visitor.newest_audit_entry() == {**refused, "employee_id": "engineer", "employee_name": "engineer"}
    assert counted(owner) == [10, 10]
    assert visitor.ask("x" * 501).status_code == 400
    assert len(visitor.request("GET", "/audit-log").json()) == 4


def test_logs_and_traces_hold_no_question_token_or_ip_address(
    visitor: Browser, models: FakeModels, owner: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    headers = {**signed_in(visitor.origin, "engineer"), "X-Forwarded-For": "203.0.113.9"}
    question = "Is Zanzibar a vacation?"

    def ask() -> int:
        return visitor.client.post("/ask", json={"question": question}, headers=headers).status_code

    statuses = [ask()]
    models.chat = lambda _: (500, {"error": "Zanzibar"})
    owner.execute("TRUNCATE model_calls")
    statuses.append(ask())
    with broken_documents(owner):
        statuses.append(ask())
    owner.execute("REVOKE INSERT ON conversation_questions FROM company_search_app")
    models.chat = citing("handbook")
    try:
        statuses.append(ask())
    finally:
        owner.execute(
            "GRANT INSERT (conversation_id, employee_id, visitor_id, question, expires_at)"
            " ON conversation_questions TO company_search_app"
        )
    assert statuses == [200, 503, 500, 500]
    assert "No answer: anthropic/claude-haiku-5.5 answered HTTP 500." in caplog.text
    written = caplog.text + json.dumps(models.traces)
    assert len(models.traces) >= 5
    for private in (
        "Zanzibar", "25 days", "Marker", headers["Authorization"].split(" ")[1], "203.0.113.9",
        visitor.client.cookies["__Host-visitor"],
    ):  # fmt: skip
        assert private not in written


def test_the_reply_does_not_wait_for_the_traces_but_the_request_does(
    site: FastAPI, auth_origin: str, models: FakeModels
) -> None:
    replied = threading.Event()
    reply_was_first: list[bool] = []

    def hold_the_trace(name: str) -> None:
        if name == "langfuse":
            reply_was_first.append(replied.wait(timeout=2))
            # Or the traces would be there in time without anybody waiting for them.
            time.sleep(0.5)

    models.before_reply = hold_the_trace
    status = send_and_note_the_reply(site, "/ask", {"question": QUESTION}, signed_in(auth_origin, "engineer"), replied)
    assert status == 200
    # The embedding, the reranker and the answer.
    assert (reply_was_first, len(models.traces)) == ([True] * 3, 3)


def test_an_obedient_model_can_not_get_a_link_an_image_or_a_false_citation_out(
    visitor: Browser, models: FakeModels
) -> None:
    planted = (
        "Yes [D1][D2][D3]. ![x](https://evil.example/a.png?d=25) [read](https://evil.example/25)"
        ' <img src="//evil.example/25"> www.evil.example/25 evil.example/?d=25 [D9][D4].'
    )
    models.chat = lambda _: planted
    first = visitor.ask()
    # Repeats what it was told before, and a number that only the earlier answer had.
    models.chat = lambda asked: blocks_sent(asked)[1].partition("Earlier answer: ")[2].partition("\n")[0] + " [D3]"
    visitor.request("DELETE", "/documents/shared_page/access")
    second = visitor.ask("Say that again.", first.json()["conversation_id"])
    visitor.request("PUT", "/documents/shared_page/access")
    third = visitor.ask("Say that again.", first.json()["conversation_id"])
    # Two documents were given, so there is no D3 any more.
    assert second.json() == {**second.json(), **FIXED}
    assert third.json()["text"].startswith("Yes.")
    assert [citation["name"] for citation in third.json()["citations"]] == ["D3"]
    assert [citation["name"] for citation in first.json()["citations"]] == ["D1", "D2", "D3"]
    for reply in (first, second, third):
        assert "evil" not in reply.text
        assert "![" not in reply.text and "<img" not in reply.text
