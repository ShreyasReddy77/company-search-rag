"""The shared set-up: a throwaway database with a tiny company in it, a stand-in for Neon Auth, and the app."""

import asyncio
import html
import json
import logging
import os
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from typing import Any, LiteralString
from uuid import uuid4

import httpx2
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jwt.algorithms import OKPAlgorithm
from psycopg import sql
from psycopg.conninfo import make_conninfo

from company_search import access, llm
from company_search.access import SignedInEmployee, identify
from company_search.answer import ANSWERING_MODEL
from company_search.api import create_app
from company_search.database import migrate
from company_search.eval_gateway import SPENDING_CAP_RUPEES
from company_search.llm import POT_RUPEES, Gateway
from company_search.passages import embed_passages, fill_passages
from company_search.visitor import Visitor

# No test reaches a real provider, not even one that forgets the `models` below.
llm.CLOUDFLARE_URL = llm.AICREDITS_URL = "http://127.0.0.1:1"

# The throwaway Postgres from docs/HOW-IT-WORKS.md; CI sets its own.
SERVER_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:54329")


@contextmanager
def new_database() -> Iterator[str]:
    """An empty one on the test server, dropped afterwards."""
    name = f"test_{uuid4().hex}"
    with psycopg.connect(f"{SERVER_URL}/postgres", autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        yield f"{SERVER_URL}/{name}"
        server.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture(scope="module")
def database_url() -> Iterator[str]:
    with new_database() as address:
        yield address


# The roles are shared by every database on the test server, so this always sets the same throwaway password.
APP_LOGIN = {"user": "company_search_app", "password": "postgres"}
GATEWAY_LOGIN = {"user": "company_search_gateway", "password": "postgres"}

# Hand-written: who may read each document. One line per document, one name per reader.
EMPLOYEES = ["engineer", "sales", "people", "finance", "contractor"]
READERS = {
    "handbook": ["engineer", "sales", "people", "finance"],
    "engineering_page": ["engineer"],
    "quote_email": ["sales", "finance"],
    "salary_page": ["people"],
    "shared_page": ["engineer", "contractor"],
    "personal_note": [],
}
PROTECTED_TABLES = [
    "documents",
    "document_readers",
    "sandbox_changes",
    "audit_log",
    "passages",
    "conversation_questions",
    "conversation_answers",
    "starter_answers",
]

TEST_KEY = Ed25519PrivateKey.generate()
COOKIE_SECRET = "a secret used only by the tests, 32+ bytes"
SIGN_IN_SECRET = "another secret used only by the tests, 32+ bytes"


QUESTION = "How many vacation days are there?"
# The clock of `site` stands at noon.
UNTIL_MIDNIGHT = str(12 * 60 * 60)


def site_settings(app_database_url: str, gateway_database_url: str, auth_base_url: str) -> dict[str, str]:
    """Everything the live site reads from its environment."""
    return {
        "APP_DATABASE_URL": app_database_url,
        "GATEWAY_DATABASE_URL": gateway_database_url,
        "NEON_AUTH_BASE_URL": auth_base_url,
        "COOKIE_SECRET": COOKIE_SECRET,
        "SIGN_IN_SECRET": SIGN_IN_SECRET,
        "CLOUDFLARE_ACCOUNT_ID": "test-account",
        "CLOUDFLARE_API_TOKEN": "cloudflare key",
        "AICREDITS_LIVE_API_KEY": "live key",
        "LANGFUSE_PUBLIC_KEY": "public",
        "LANGFUSE_SECRET_KEY": "secret",
        "LANGFUSE_BASE_URL": "http://127.0.0.1:1",
    }


@pytest.fixture(scope="module", autouse=True)
def own_log_lines() -> Iterator[None]:
    """The app puts a request ID on every log line of the process; without this, also in the test files after it."""
    factory = logging.getLogRecordFactory()
    yield
    logging.setLogRecordFactory(factory)


class KeyServer(BaseHTTPRequestHandler):
    """Stands in for Neon Auth: serves the public half of the test key."""

    def do_GET(self) -> None:
        found = self.path == "/neondb/auth/.well-known/jwks.json"
        public_key = OKPAlgorithm.to_jwk(TEST_KEY.public_key(), as_dict=True)
        self.send_response(200 if found else 404)
        self.end_headers()
        self.wfile.write(json.dumps({"keys": [{**public_key, "kid": "test", "alg": "EdDSA"}]}).encode())

    def log_message(self, format: str, *args: object) -> None:
        """Keeps test output clean."""


@pytest.fixture(scope="module")
def auth_origin() -> Iterator[str]:
    with HTTPServer(("127.0.0.1", 0), KeyServer) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


@pytest.fixture(scope="module")
def owner(database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(database_url, autocommit=True) as connection:
        migrate(connection)
        with psycopg.connect(f"{SERVER_URL}/postgres") as server:
            # Test files may run side by side, and Postgres refuses two changes to one role at the same moment.
            server.execute("SELECT pg_advisory_xact_lock(1)")
            for login in (APP_LOGIN, GATEWAY_LOGIN):
                server.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(login["user"]), login["password"])
                )
        for name in EMPLOYEES:
            connection.execute(
                "INSERT INTO employees (id, name, title, team, email, cast_role, auth_user_id)"
                " VALUES (%s, %s, '', '', %s, %s, %s)",
                (name, name, f"{name}@redwoodinference.com", name, f"user-{name}"),
            )
        for document, readers in READERS.items():
            connection.execute(
                "INSERT INTO documents VALUES (%s, 'confluence', 'folder/file', %s, 'Text.', false, 'random')",
                (document, f"Title of {document}"),
            )
            for reader in readers:
                connection.execute("INSERT INTO document_readers VALUES (%s, %s)", (document, reader))
        yield connection


@pytest.fixture(scope="module")
def app_database_url(owner: psycopg.Connection, database_url: str) -> str:
    return make_conninfo(database_url, **APP_LOGIN)


@pytest.fixture(scope="module")
def gateway_database_url(owner: psycopg.Connection, database_url: str) -> str:
    return make_conninfo(database_url, **GATEWAY_LOGIN)


@pytest.fixture(scope="module")
def idle_gateway(gateway_database_url: str) -> Gateway:
    """For an app that is asked nothing, or only together with `models`. On the real clock, and without traces."""
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
        return Gateway(gateway_database_url, "test-account", "cloudflare key", "aicredits key", spending_cap=POT_RUPEES)


@pytest.fixture(scope="module")
def app(app_database_url: str, auth_origin: str, idle_gateway: Gateway) -> FastAPI:
    return create_app(app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)


def new_visitor(app: FastAPI) -> TestClient:
    """A browser that already has its visitor cookie. The cookie is Secure, so the address must be https."""
    client = TestClient(app, base_url="https://testserver")
    client.get("/")
    return client


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return new_visitor(app)


@pytest.fixture(params=["both locks", "lock 1 alone", "lock 2 alone"])
def locks(request: pytest.FixtureRequest, owner: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """With both locks on, one would hide a bug in the other."""
    if request.param == "lock 2 alone":
        monkeypatch.setattr(access, "MAY_READ", "true")
    tables = PROTECTED_TABLES if request.param == "lock 1 alone" else []
    for table in tables:
        owner.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    yield
    for table in tables:
        owner.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


@contextmanager
def broken_documents(owner: psycopg.Connection) -> Iterator[None]:
    """Any request that reads a document crashes."""
    owner.execute("REVOKE SELECT ON documents FROM company_search_app")
    try:
        yield
    finally:
        owner.execute("GRANT SELECT ON documents TO company_search_app")


@contextmanager
def held(database_url: str, lock: LiteralString) -> Iterator[Callable[[], None]]:
    """Gives what takes the lock. Whoever waits for it hangs, but not for ever: a test without its limit fails, and at the end
    the lock must still be there, or nothing was stopped."""
    with psycopg.connect(database_url) as holder:
        # Ends this connection, and the lock with it.
        holder.execute("SET idle_in_transaction_session_timeout = '10s'")
        holder.commit()

        def take_lock() -> None:
            holder.execute(lock)

        yield take_lock
        holder.execute("SELECT 1")


@contextmanager
def silent_database(addresses: int) -> Iterator[str]:
    """Where to find one whose name has so many addresses. Each takes a connection and then says nothing. Who sets no limit
    waits 2 seconds for each address, so that a test fails instead of hanging."""
    with socket.create_server(("127.0.0.1", 0)) as silent:
        yield f"host={','.join(['127.0.0.1'] * addresses)} port={silent.getsockname()[1]} user=x dbname=x connect_timeout=2"


def move_database(monkeypatch: pytest.MonkeyPatch, address: str) -> None:
    """Every new connection goes there from now on. Those that are open stay."""
    connect = psycopg.connect
    monkeypatch.setattr(psycopg, "connect", lambda _, **more: connect(address, **more))


def add_past_call(owner: psycopg.Connection, provider: str, cost: float, at: datetime) -> None:
    """One that is over: only a call in progress has no latency yet."""
    owner.execute(
        "INSERT INTO model_calls (request_hash, provider, model, started_at, cost, latency_seconds)"
        " VALUES ('past', %s, '', %s, %s, 1)",
        (provider, at, cost),
    )


@contextmanager
def asking(app_database_url: str, employee: str, visitor_id: str = "a visitor") -> Iterator[SignedInEmployee]:
    """One request, as the site makes it: a transaction as the limited role."""
    with psycopg.connect(app_database_url) as connection:
        identify(connection, f"user-{employee}", visitor_id)
        yield SignedInEmployee(employee, Visitor(visitor_id, datetime.now(UTC) + timedelta(hours=1)), connection)


def claims(origin: str, employee: str) -> dict[str, Any]:
    return {"sub": f"user-{employee}", "iss": origin, "aud": origin, "exp": int(time.time()) + 900}


def signed_in(origin: str, employee: str) -> dict[str, str]:
    token = jwt.encode(claims(origin, employee), TEST_KEY, algorithm="EdDSA", headers={"kid": "test"})
    return {"Authorization": f"Bearer {token}"}


# Phrases the fake embedding model takes for the same thing.
SAME_MEANING = ["vacation days", "time off"]


def shared_words(question: str, text: str) -> int:
    return len({word.strip("?.,") for word in question.lower().split()} & set(text.lower().split()))


def chat_reply(content: str | None, finish_reason: str = "stop") -> tuple[int, Any]:
    return 200, {
        "choices": [{"message": {"content": content}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 120, "cost": 0.04},
    }


def message_reply(text: str | None, stop_reason: str | None = "end_turn") -> tuple[int, Any]:
    """The answering model's reply, in Anthropic's own form. Its thinking is a block too."""
    written = [] if text is None else [{"type": "text", "text": text}]
    return 200, {
        "content": [{"type": "thinking", "thinking": "A secret thought.", "signature": "x"}, *written],
        "stop_reason": stop_reason,
        "usage": {
            "input_tokens": 60,
            "cache_creation_input_tokens": 30,
            "cache_read_input_tokens": 10,
            "output_tokens": 20,
            "cost": 0.04,
        },
    }


def blocks_sent(asked: dict[str, Any]) -> tuple[str, str]:
    """What the answering model was sent: the documents, and the question with the rules after it."""
    [message] = asked["messages"]
    documents, question = message["content"]
    return documents["text"], question["text"]


def sample_text(name: str) -> str:
    """What a visitor can take from this sample PDF, out of the source that it was printed from."""
    source = Path(__file__).parents[1] / "web" / "samples" / f"{name}.html"
    return html.unescape(re.sub("<[^>]*>", "", source.read_text(encoding="utf-8"))).strip()


def is_question(body: dict[str, Any]) -> bool:
    """Whether a request asks for a question's embedding, not for that of passages."""
    return str(body.get("input", [""])[0]).startswith("task: search result")


def for_the_first(model: str, act: Callable[[], object]) -> Callable[[str], None]:
    """For `before_reply`: acts once, before any reply of this model, however many copies of a request come in at once."""
    lock, done = threading.Lock(), threading.Event()

    def before_reply(asked: str) -> None:
        with lock:
            if asked == model and not done.is_set():
                act()
                done.set()

    return before_reply


class FakeModels:
    """Stands in for both model providers and for Langfuse. Keeps what it was sent."""

    def __init__(self) -> None:
        self._asked: list[tuple[str, dict[str, Any]]] = []
        self.traces: list[dict[str, Any]] = []
        # Which keys the requests came with.
        self.keys: set[str] = set()
        # What to do with the next requests: an HTTP status and body, "drop" the connection, or None to answer normally.
        self.next: list[tuple[int, Any] | str | None] = []
        # What a chat model writes, given the request: its text, or a whole reply.
        self.chat: Callable[[dict[str, Any]], str | tuple[int, Any]] = lambda _: "A secret answer."
        # Runs before each reply, with the model's name or "langfuse": it can move the clock, or wait.
        self.before_reply: Callable[[str], None] = lambda _: None

    @property
    def asked(self) -> list[tuple[str, dict[str, Any]]]:
        """Every request so far. A question's embedding is asked for several times at once, and the gateway goes on with the
        first reply, so this waits until the other copies have come in too."""
        eventually(lambda: sum(is_question(body) for _, body in [*self._asked]) % llm.QUESTION_COPIES == 0)
        return self._asked

    def asked_of(self, model: str) -> list[dict[str, Any]]:
        return [body for name, body in self.asked if name == model]

    def reply(self, path: str, body: dict[str, Any]) -> tuple[int, Any] | str:
        if path.endswith("/otel/v1/traces"):
            self.before_reply("langfuse")
            self.traces.append(body)
            return 200, {}
        cloudflare = "/accounts/test-account/ai/run/"
        model = path.partition(cloudflare)[2] or body["model"]
        self._asked.append((model, body))
        self.before_reply(model)
        planned = self.next.pop(0) if self.next else None
        if planned is not None:
            return planned
        if path.endswith(llm.EMBEDDING_MODEL):
            vectors = [self._vector(text) for text in body["input"]]
            data = [{"index": index, "embedding": vector} for index, vector in enumerate(vectors)]
            # Not in the order asked, because nothing promises that.
            return 200, {"result": {"data": data[::-1], "usage": {"prompt_tokens": 1000}}}
        if path.endswith(llm.RERANK_MODEL):
            scores = [
                # Of two equally good texts the later one wins, so that doing nothing is not a pass.
                (
                    shared_words(body["query"], text["text"]) + 10 * self._same_meaning(body["query"], text["text"]),
                    place,
                )
                for place, text in enumerate(body["contexts"])
            ]
            best = sorted(scores, reverse=True)[: body["top_k"]]
            response = [{"id": place, "score": score + place / 100} for score, place in best]
            return 200, {"result": {"response": response, "meta": {"neurons": 0.42}}}
        is_answering = model == ANSWERING_MODEL
        assert path == ("/aicredits/messages" if is_answering else "/aicredits/chat/completions")
        written = self.chat(body)
        if not isinstance(written, str):
            return written
        return message_reply(written) if is_answering else chat_reply(written)

    @staticmethod
    def _same_meaning(first: str, second: str) -> bool:
        return all(any(phrase in text for phrase in SAME_MEANING) for text in (first, second))

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * llm.VECTOR_SIZE
        vector[1 if any(phrase in text for phrase in SAME_MEANING) else 0] = 1.0
        return vector


def eventually(is_true: Callable[[], bool]) -> bool:
    """For what another thread does: waits until it is done, but not for ever."""
    give_up_at = time.monotonic() + 20
    while not is_true():
        if time.monotonic() > give_up_at:
            return False
        time.sleep(0.01)
    return True


def send_and_note_the_reply(
    app: FastAPI, path: str, body: dict[str, Any], headers: dict[str, str], replied: threading.Event
) -> int:
    """A POST that sets `replied` as soon as its whole reply is sent, and returns its status once the request is over. The test
    client can't tell the two apart."""
    sent = {"Host": "testserver", "Content-Type": "application/json", **headers}
    scope = {
        "type": "http", "http_version": "1.1", "method": "POST", "scheme": "https", "path": path,
        "raw_path": path.encode(), "query_string": b"", "root_path": "", "client": ("testclient", 1),
        "server": ("testserver", 443), "headers": [(name.lower().encode(), text.encode()) for name, text in sent.items()],
    }  # fmt: skip
    received = iter([{"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}])
    statuses: list[int] = []

    async def receive() -> dict[str, Any]:
        if message := next(received, None):
            return message
        await asyncio.Event().wait()
        raise AssertionError("Nobody hangs up.")

    async def send(message: Any) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])
        elif not message.get("more_body"):
            replied.set()

    asyncio.run(app(scope, receive, send))
    return statuses[0]


class FakeTime:
    """A clock that only moves when somebody sleeps."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 22, 12, tzinfo=UTC)
        self.sleeps: list[float] = []

    def clock(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeModels]:
    fake = FakeModels()

    class ModelServer(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.keys.add(self.headers["Authorization"])
            reply = fake.reply(self.path, body)
            if self.path.endswith("/messages") and self.headers["anthropic-version"] != "2023-06-01":
                reply = 400, {}
            if isinstance(reply, str):
                return  # Ends the connection without a reply.
            status, content = reply
            self.send_response(status)
            self.end_headers()
            self.wfile.write(content if isinstance(content, bytes) else json.dumps(content).encode())

        def log_message(self, format: str, *args: object) -> None:
            """Keeps test output clean."""

    with ThreadingHTTPServer(("127.0.0.1", 0), ModelServer) as server:
        # Looks often whether it should stop: every test starts one.
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(llm, "CLOUDFLARE_URL", f"{address}/cloudflare")
        monkeypatch.setattr(llm, "AICREDITS_URL", f"{address}/aicredits")
        monkeypatch.setenv("LANGFUSE_BASE_URL", address)
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "public")
        monkeypatch.setenv("LANGFUSE_SECRET_KEY", "secret")
        yield fake
        server.shutdown()


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def gateway(owner: psycopg.Connection, database_url: str, models: FakeModels, fake_time: FakeTime) -> Gateway:
    """The real gateway, with no calls made yet, pointed at the fake providers."""
    owner.execute("TRUNCATE model_calls")
    login = ("test-account", "cloudflare key", "aicredits key")
    return Gateway(database_url, *login, fake_time.clock, fake_time.sleep, spending_cap=SPENDING_CAP_RUPEES)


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
    Noon of the real day, because Postgres compares the end of a sandbox with its own real clock. Comes before `locks`: with lock 2
    off the app does not start."""
    fake_time.now = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    fill_passages(owner)
    embed_passages(owner, gateway)
    owner.execute("TRUNCATE model_calls, answer_counts")
    models.asked.clear()
    gateway.finish_traces()
    models.traces.clear()
    models.chat = citing("handbook")
    login = ("test-account", "cloudflare key", "live key")
    own = Gateway(gateway_database_url, *login, fake_time.clock, fake_time.sleep, spending_cap=POT_RUPEES)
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
        self, question: str = QUESTION, conversation_id: str | None = None, employee: str = "engineer", **more: Any
    ) -> httpx2.Response:
        asked = {"question": question, "conversation_id": conversation_id, **more}
        return self.request("POST", "/ask", employee, json=asked)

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


def at_once(send: list[Callable[[], httpx2.Response]], monkeypatch: pytest.MonkeyPatch) -> list[httpx2.Response]:
    """The replies to requests that are sent at the same moment."""
    # Waiting for a turn would move the clock of the tests past the 20 seconds.
    monkeypatch.setattr(llm, "TIME_BETWEEN_CALLS", dict.fromkeys(llm.TIME_BETWEEN_CALLS, timedelta()))
    start = threading.Barrier(len(send))

    def send_one(one: Callable[[], httpx2.Response]) -> httpx2.Response:
        start.wait()
        return one()

    with ThreadPoolExecutor(len(send)) as threads:
        return list(threads.map(send_one, send))


def refusals(replies: list[httpx2.Response]) -> set[tuple[int, str, str]]:
    return {
        (reply.status_code, reply.json()["error"], reply.headers["Retry-After"])
        for reply in replies
        if reply.status_code >= 400
    }
