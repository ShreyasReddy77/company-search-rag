"""Signing in as the cast, by one click or by email and password: the API, and the script that makes the accounts, on a
real Postgres. A stand-in answers for Neon Auth the way the real one did on 22 Dec (docs/RESEARCH.md)."""

import hashlib
import itertools
import json
import runpy
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import HTTPServer
from typing import Any

import httpx2
import jwt
import psycopg
import pytest
from conftest import (
    COOKIE_SECRET,
    EMPLOYEES,
    GATEWAY_LOGIN,
    READERS,
    SERVER_URL,
    SIGN_IN_SECRET,
    TEST_KEY,
    KeyServer,
    eventually,
    held,
    move_database,
    new_visitor,
    send_and_note_the_reply,
    silent_database,
    site_settings,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.errors import ConnectionTimeout

from company_search import api, llm, search, sign_in
from company_search.access import SignedInEmployee
from company_search.api import create_app
from company_search.llm import Gateway
from company_search.prepare_site import prepare_site

SESSION_COOKIE = "__Secure-neon-auth.session_token"


class NeonAuthHandler(KeyServer):
    server: "FakeNeonAuth"

    def reply(self, status: int, body: object, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self) -> None:
        if self.path != "/neondb/auth/token":
            return super().do_GET()
        email = self.headers.get("Cookie", "").removeprefix(f"{SESSION_COOKIE}=session-of-")
        if email not in self.server.passwords:
            return self.reply(401, {})
        if self.server.token_reply is not None:
            return self.reply(200, self.server.token_reply)
        claims = {
            "sub": f"id-of-{email}", "iss": self.server.origin, "aud": self.server.origin,
            "exp": time.time() + self.server.token_seconds, "number": len(self.server.sign_ins),
        }  # fmt: skip
        return self.reply(200, {"token": jwt.encode(claims, TEST_KEY, algorithm="EdDSA", headers={"kid": "test"})})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        email = body["email"]
        if self.headers.get("Origin") != self.server.origin:
            return self.reply(403, {"code": "INVALID_ORIGIN"})
        if self.path == "/neondb/auth/sign-up/email":
            if self.server.sign_up_reply:
                return self.reply(*self.server.sign_up_reply)
            if not self.server.sign_up_open:
                return self.reply(400, {"code": "EMAIL_PASSWORD_SIGN_UP_DISABLED"})
            if email in self.server.passwords:
                return self.reply(422, {"code": "USER_ALREADY_EXISTS"})
            self.server.passwords[email] = body["password"]
            return self.reply(200, {"user": {"id": f"id-of-{email}"}})
        self.server.sign_ins.append(email)
        time.sleep(self.server.sign_in_seconds)
        if self.server.refuses:
            return self.reply(429, {}, {"X-Retry-After": "9"})
        if self.server.passwords.get(email) != body["password"]:
            return self.reply(401, {"code": "INVALID_EMAIL_OR_PASSWORD"})
        cookie = f"{SESSION_COOKIE}=session-of-{email}; Path=/; HttpOnly; Secure"
        return self.reply(200, {"token": "the session, not the token"}, {"Set-Cookie": cookie})


class FakeNeonAuth(HTTPServer):
    """Neon Auth's accounts, and every sign-in it was asked for."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), NeonAuthHandler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.url = f"{self.origin}/neondb/auth"
        self.passwords: dict[str, str] = {}
        self.sign_ins: list[str] = []
        self.sign_up_open = True
        # Sent for every sign-up instead of the usual one.
        self.sign_up_reply: tuple[int, object] | None = None
        self.refuses = False
        # Sent instead of a token.
        self.token_reply: object = None
        self.token_seconds = 900
        self.sign_in_seconds = 0.0


@pytest.fixture(scope="module")
def running_neon() -> Iterator[FakeNeonAuth]:
    with FakeNeonAuth() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def run_script(neon: FakeNeonAuth, database_url: str, app_database_url: str) -> None:
    with psycopg.connect(f"{SERVER_URL}/postgres") as server:
        # The script sets the shared roles' passwords; see `owner` in conftest.
        server.execute("SELECT pg_advisory_xact_lock(1)")
        prepare_site(
            database_url, app_database_url, make_conninfo(database_url, **GATEWAY_LOGIN), neon.url, SIGN_IN_SECRET
        )


@pytest.fixture(scope="module")
def prepared_app(
    running_neon: FakeNeonAuth,
    owner: psycopg.Connection,
    database_url: str,
    app_database_url: str,
    idle_gateway: Gateway,
) -> FastAPI:
    """The app after the script has made the five accounts."""
    owner.execute("UPDATE employees SET auth_user_id = NULL")
    with pytest.raises(SystemExit, match="sign-up is still open"):
        run_script(running_neon, database_url, app_database_url)
    return create_app(app_database_url, running_neon.url, COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)


@pytest.fixture
def neon(running_neon: FakeNeonAuth, prepared_app: FastAPI, owner: psycopg.Connection) -> FakeNeonAuth:
    """Working, never asked, and with no attempt or token saved on our side."""
    running_neon.sign_ins.clear()
    running_neon.refuses = False
    running_neon.sign_up_open = True
    running_neon.sign_up_reply = None
    running_neon.token_reply = None
    running_neon.token_seconds = 900
    running_neon.sign_in_seconds = 0
    owner.execute("DELETE FROM sign_in_attempts")
    owner.execute("UPDATE current_tokens SET token = DEFAULT, expires_at = DEFAULT")
    return running_neon


@pytest.fixture
def client(prepared_app: FastAPI, neon: FakeNeonAuth) -> TestClient:
    return new_visitor(prepared_app)


def sign_in_address(employee: str) -> str:
    return f"{employee}@redwoodinference.example"


def with_password(client: TestClient, neon: FakeNeonAuth, employee: str) -> str:
    email = sign_in_address(employee)
    reply = client.post("/sign-in", json={"email": email, "password": neon.passwords[email]})
    assert reply.status_code == 200
    return str(reply.json()["token"])


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_one_click_and_password_sign_in_open_a_document(client: TestClient, neon: FakeNeonAuth, employee: str) -> None:
    one_click = client.post(f"/sign-in/{employee}")
    assert one_click.status_code == 200
    assert neon.passwords[sign_in_address(employee)] not in one_click.text
    readable = next(document for document, readers in READERS.items() if employee in readers)
    hidden = next(document for document, readers in READERS.items() if employee not in readers)
    for token in (one_click.json()["token"], with_password(client, neon, employee)):
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get(f"/documents/{readable}", headers=headers).status_code == 200
        assert client.get(f"/documents/{hidden}", headers=headers).status_code == 404


@pytest.fixture
def searches(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Which search was sent to Postgres, and as whom."""
    sent: list[tuple[str, str]] = []
    execute = psycopg.Connection.execute

    def note(connection: psycopg.Connection, query: Any, *values: Any, **more: Any) -> Any:
        for kind, sign in {"by words": "ts_rank", "by meaning": "<=>"}.items():
            if sign in str(query):
                [(employee,)] = execute(connection, "SELECT current_setting('app.employee_id')").fetchall()
                sent.append((employee, kind))
        return execute(connection, query, *values, **more)

    monkeypatch.setattr(psycopg.Connection, "execute", note)
    return sent


@pytest.mark.parametrize("way", ["one click", "password"])
def test_signing_in_warms_up_the_search(
    prepared_app: FastAPI,
    neon: FakeNeonAuth,
    owner: psycopg.Connection,
    searches: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    way: str,
) -> None:
    replied = threading.Event()
    reply_was_first: list[bool] = []
    warm_up = search.warm_up

    def look(employee: SignedInEmployee) -> None:
        reply_was_first.append(replied.wait(timeout=2))
        warm_up(employee)

    monkeypatch.setattr(api, "warm_up", look)
    email = sign_in_address("sales")
    path, body = {
        "one click": ("/sign-in/sales", {}),
        "password": ("/sign-in", {"email": email, "password": neon.passwords[email]}),
    }[way]
    assert send_and_note_the_reply(prepared_app, path, body, {}, replied) == 200
    assert reply_was_first == [True]
    assert searches == [("sales", "by words"), ("sales", "by meaning")]
    # Nothing is asked, counted or written down.
    for table in ("model_calls", "answer_counts", "audit_log WHERE action = 'ask'"):
        assert owner.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


def test_a_failing_warm_up_leaves_the_sign_in_working(
    client: TestClient, owner: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    owner.execute("REVOKE SELECT ON passages FROM company_search_app")
    try:
        reply = client.post("/sign-in/sales")
    finally:
        owner.execute("GRANT SELECT ON passages TO company_search_app")
    assert reply.status_code == 200
    assert "The warm-up failed." in caplog.text
    assert reply.json()["token"] not in caplog.text


def test_a_slow_warm_up_is_stopped(
    client: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(search, "WARM_UP_SECONDS", 0.2)
    with psycopg.connect(database_url) as other:
        # Without the limit the test fails instead of hanging.
        other.execute("SET idle_in_transaction_session_timeout = '10s'")
        other.execute("LOCK TABLE passages")
        assert client.post("/sign-in/sales").status_code == 200
        other.execute("SELECT 1")
    assert "The warm-up failed." in caplog.text


def test_a_warm_up_that_hangs_on_who_asks_is_stopped_too(
    client: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(api, "WARM_UP_SECONDS", 1)
    ask_neon_auth = sign_in.ask_neon_auth
    with held(database_url, "LOCK TABLE employees") as take_lock:

        def ask_and_lock(*asked: Any) -> Any:
            """The sign-in itself has read the table by now."""
            take_lock()
            return ask_neon_auth(*asked)

        monkeypatch.setattr(sign_in, "ask_neon_auth", ask_and_lock)
        assert client.post("/sign-in/sales").status_code == 200
    assert "The warm-up failed." in caplog.text


def test_many_sign_ins_at_once_warm_up_only_once(
    client: TestClient, owner: psycopg.Connection, database_url: str, searches: list[tuple[str, str]]
) -> None:
    """Each warm-up holds a connection."""
    client.post("/sign-in/sales")
    searches.clear()
    with ThreadPoolExecutor(8) as threads, psycopg.connect(database_url) as other:
        other.execute("LOCK TABLE passages")
        sign_ins = [threads.submit(client.post, "/sign-in/sales") for _ in range(8)]
        try:
            assert eventually(lambda: sum(sign_in.done() for sign_in in sign_ins) == 7)
            assert searches == [("sales", "by words")]
        finally:
            other.rollback()
    assert [sign_in.result().status_code for sign_in in sign_ins] == [200] * 8


def test_cast_lists_the_five_with_their_sign_in_address(client: TestClient) -> None:
    cast = client.get("/cast").json()
    assert [member["role"] for member in cast] == EMPLOYEES
    assert cast[0] == {
        "role": "engineer", "name": "engineer", "title": "",
        "sign_in_address": "engineer@redwoodinference.example",
    }  # fmt: skip


def test_wrong_password_and_unknown_email_get_the_same_reply(client: TestClient, neon: FakeNeonAuth) -> None:
    password = neon.passwords[sign_in_address("sales")]
    guesses = {
        "wrong password": (sign_in_address("sales"), "guess"),
        "another member's password": (sign_in_address("people"), password),
        "unknown email": ("nobody@redwoodinference.example", password),
        "directory address": ("sales@redwoodinference.com", password),
        "not ascii": (sign_in_address("sales"), "gu\u00e9ss"),
    }
    replies = [client.post("/sign-in", json={"email": email, "password": word}) for email, word in guesses.values()]
    assert [reply.status_code for reply in replies] == [401] * len(guesses)
    assert len({reply.content for reply in replies}) == 1
    assert all(reply.headers == replies[0].headers for reply in replies)
    # Guesses must not use up Neon Auth's limit, which every visitor shares.
    assert neon.sign_ins == []


def test_a_real_account_that_is_not_an_employee_is_refused(client: TestClient, neon: FakeNeonAuth) -> None:
    neon.passwords["stranger@example.com"] = "their password"
    reply = client.post("/sign-in", json={"email": "stranger@example.com", "password": "their password"})
    assert reply.status_code == 401
    claims = {"sub": "id-of-stranger@example.com", "iss": neon.origin, "aud": neon.origin, "exp": time.time() + 900}
    token = jwt.encode(claims, TEST_KEY, algorithm="EdDSA", headers={"kid": "test"})
    reply = client.get("/documents/handbook", headers={"Authorization": f"Bearer {token}"})
    assert reply.status_code == 401


def test_sign_in_attempts_are_limited_per_ip(client: TestClient, owner: psycopg.Connection) -> None:
    def attempt(number: int, ip_address: str = "203.0.113.7") -> httpx2.Response:
        headers = {"X-Forwarded-For": ip_address}
        if number % 2:
            return client.post("/sign-in/sales", headers=headers)
        return client.post("/sign-in", json={"email": "x", "password": "x"}, headers=headers)

    # At the same moment, so a count that reads first and writes later would let too many through.
    with ThreadPoolExecutor(8) as threads:
        statuses = [reply.status_code for reply in threads.map(attempt, range(40))]
    assert statuses.count(429) == 10
    refused = attempt(1)
    assert refused.status_code == 429
    assert refused.json() == {"error": "Too many requests from your network. Try again in 10 minutes."}
    assert 0 < int(refused.headers["Retry-After"]) <= 600
    assert attempt(1, "203.0.113.8").status_code == 200

    owner.execute("UPDATE sign_in_attempts SET window_ends_at = now()")
    assert attempt(1).status_code == 200
    # The other address's ended row is gone too: nothing is kept longer than it is needed.
    assert owner.execute("SELECT count(*) FROM sign_in_attempts").fetchone() == (1,)


def test_ip_addresses_are_stored_hashed(client: TestClient, owner: psycopg.Connection) -> None:
    client.post("/sign-in/sales", headers={"X-Forwarded-For": "203.0.113.7"})
    ((saved,),) = owner.execute("SELECT ip_hash FROM sign_in_attempts").fetchall()
    # Without the secret, trying all four billion addresses would find it.
    assert saved not in ("203.0.113.7", hashlib.sha256(b"203.0.113.7").hexdigest())


def test_a_token_is_reused_until_it_is_nearly_over(client: TestClient, neon: FakeNeonAuth) -> None:
    def one_click(_: int) -> str:
        return str(client.post("/sign-in/sales").json()["token"])

    # Long enough for the others to arrive while the first is still waiting for Neon Auth.
    neon.sign_in_seconds = 0.5
    with ThreadPoolExecutor(8) as threads:
        first = set(threads.map(one_click, range(8)))
    assert len(first) == 1
    assert {with_password(client, neon, "sales")} == first
    assert neon.sign_ins == [sign_in_address("sales")]


def test_a_nearly_over_token_is_replaced_or_kept_when_neon_auth_refuses(client: TestClient, neon: FakeNeonAuth) -> None:
    neon.token_seconds = 299
    old = client.post("/sign-in/sales").json()["token"]
    neon.refuses = True
    assert client.post("/sign-in/sales").json()["token"] == old
    neon.refuses = False
    assert client.post("/sign-in/sales").json()["token"] != old
    assert len(neon.sign_ins) == 3


def test_nobody_waits_for_neon_auth_while_the_old_token_works(client: TestClient, neon: FakeNeonAuth) -> None:
    neon.token_seconds = 299
    old = client.post("/sign-in/sales").json()["token"]
    neon.token_seconds = 900
    neon.sign_in_seconds = 0.5
    with ThreadPoolExecutor(8) as threads:
        tokens = [reply.json()["token"] for reply in threads.map(client.post, ["/sign-in/sales"] * 8)]
    assert tokens.count(old) == 7
    assert len(neon.sign_ins) == 2


@pytest.mark.parametrize("reply", [{}, [], {"token": "not a token"}, {"token": None}])
def test_an_unexpected_reply_from_neon_auth_is_503(client: TestClient, neon: FakeNeonAuth, reply: object) -> None:
    neon.token_reply = reply
    assert client.post("/sign-in/sales").status_code == 503


def test_neon_auth_too_slow_is_503(client: TestClient, neon: FakeNeonAuth, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sign_in, "NEON_AUTH_TIMEOUT_SECONDS", 0.1)
    neon.sign_in_seconds = 0.5
    assert client.post("/sign-in/sales").status_code == 503


def test_sign_in_unavailable_is_503(client: TestClient, neon: FakeNeonAuth, owner: psycopg.Connection) -> None:
    neon.refuses = True
    email = sign_in_address("sales")
    replies = [
        client.post("/sign-in/sales"),
        client.post("/sign-in", json={"email": email, "password": neon.passwords[email]}),
    ]
    # An over token is never handed out, even when there is no other.
    owner.execute("UPDATE current_tokens SET token = 'over', expires_at = now() - interval '1 second'")
    replies.append(client.post("/sign-in/sales"))
    for reply in replies:
        assert reply.status_code == 503
        assert reply.json() == {"error": "Sign-in is unavailable. Try again."}
        assert reply.headers["Retry-After"] == "10"


def test_waiting_too_long_for_another_sign_in_is_503(
    client: TestClient, neon: FakeNeonAuth, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sign_in, "LOCK_TIMEOUT", "50ms")
    with psycopg.connect(database_url) as other_request:
        other_request.execute("SELECT 1 FROM current_tokens WHERE cast_role = 'sales' FOR UPDATE")
        assert client.post("/sign-in/sales").status_code == 503
        # Another employee is not held up.
        assert client.post("/sign-in/people").status_code == 200


def test_script_leaves_existing_accounts_alone_and_checks_sign_up_is_closed(
    neon: FakeNeonAuth, database_url: str, app_database_url: str, owner: psycopg.Connection
) -> None:
    before = dict(neon.passwords)
    neon.sign_up_open = False
    run_script(neon, database_url, app_database_url)
    # Someone else may have made this account, so it is not taken over.
    neon.sign_up_open = True
    owner.execute("UPDATE employees SET auth_user_id = NULL WHERE id = 'sales'")
    try:
        with pytest.raises(SystemExit, match="No account made for sales@"):
            run_script(neon, database_url, app_database_url)
        neon.sign_up_reply = (429, {})
        with pytest.raises(SystemExit, match="Wait a minute"):
            run_script(neon, database_url, app_database_url)
    finally:
        owner.execute(
            "UPDATE employees SET auth_user_id = %s WHERE id = 'sales'", (f"id-of-{sign_in_address('sales')}",)
        )
    assert neon.passwords == before


def test_script_sets_the_password_of_both_roles(
    neon: FakeNeonAuth, database_url: str, app_database_url: str, owner: psycopg.Connection
) -> None:
    def saved() -> set[tuple[str, str]]:
        # Salted, so the same password looks different each time it is set.
        rows = owner.execute("SELECT rolname, rolpassword FROM pg_authid WHERE rolname LIKE 'company_search_%'")
        return {(role, password) for role, password in rows}

    neon.sign_up_open = False
    before = saved()
    run_script(neon, database_url, app_database_url)
    assert {role for role, _ in saved() - before} == {"company_search_app", "company_search_gateway"}


def test_script_wants_each_address_with_its_own_role(
    neon: FakeNeonAuth, database_url: str, app_database_url: str
) -> None:
    gateway_url = make_conninfo(database_url, **GATEWAY_LOGIN)
    for name, addresses in {
        "APP_DATABASE_URL must log in as company_search_app": (gateway_url, gateway_url),
        "GATEWAY_DATABASE_URL must log in as company_search_gateway": (app_database_url, app_database_url),
    }.items():
        with pytest.raises(SystemExit, match=name):
            prepare_site(database_url, *addresses, neon.url, SIGN_IN_SECRET)


@pytest.mark.parametrize(
    "reply", [(200, {"token": "a session"}), (400, {"code": "OTHER"}), (400, []), (401, {}), (503, "not JSON we know")]
)
def test_script_says_sign_up_is_closed_only_when_neon_auth_says_so(
    neon: FakeNeonAuth, database_url: str, app_database_url: str, reply: tuple[int, object]
) -> None:
    neon.sign_up_reply = reply
    with pytest.raises(SystemExit, match=f"Can't tell whether sign-up is closed.*{reply[0]}") as stopped:
        run_script(neon, database_url, app_database_url)
    assert "a session" not in str(stopped.value)


def test_a_remade_account_does_not_keep_the_old_token(
    client: TestClient, neon: FakeNeonAuth, database_url: str, app_database_url: str, owner: psycopg.Connection
) -> None:
    owner.execute("UPDATE current_tokens SET token = 'old account', expires_at = now() + interval '14 minutes'")
    owner.execute("UPDATE employees SET auth_user_id = NULL WHERE id = 'sales'")
    del neon.passwords[sign_in_address("sales")]
    with pytest.raises(SystemExit, match="sign-up is still open"):
        run_script(neon, database_url, app_database_url)
    assert client.post("/sign-in/sales").json()["token"] != "old account"
    assert client.post("/sign-in/people").json()["token"] == "old account"


# Counting the attempt, reading the cast twice, and taking the token.
@pytest.mark.parametrize("working_connections", range(4))
def test_a_database_that_hangs_stops_the_sign_in(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, working_connections: int
) -> None:
    monkeypatch.setattr(sign_in, "CONNECT_SECONDS", 1)
    connect, connections = psycopg.connect, itertools.count()
    with silent_database(addresses=5) as address, monkeypatch.context() as patch:
        patch.setattr(
            psycopg,
            "connect",
            lambda real, **more: connect(real if next(connections) < working_connections else address, **more),
        )
        started = time.monotonic()
        reply = client.post("/sign-in/people")
        took = time.monotonic() - started
    assert (reply.status_code, reply.headers["Retry-After"]) == (503, "10")
    assert took < 4


def test_a_database_that_hangs_stops_the_list_of_the_cast(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sign_in, "CONNECT_SECONDS", 1)
    with silent_database(addresses=5) as address, monkeypatch.context() as patch:
        move_database(patch, address)
        started = time.monotonic()
        reply = client.get("/cast")
        took = time.monotonic() - started
    assert (reply.status_code, reply.headers["Retry-After"]) == (503, "10")
    assert took < 4


@pytest.mark.parametrize("login", ["the site's", "the gateway's"])
def test_a_database_that_hangs_stops_the_start(
    app_database_url: str, auth_origin: str, idle_gateway: Gateway, monkeypatch: pytest.MonkeyPatch, login: str
) -> None:
    for module in (api, llm):
        monkeypatch.setattr(module, "START_SECONDS", 1)
    with silent_database(addresses=5) as address:
        started = time.monotonic()
        with pytest.raises(ConnectionTimeout):
            if login == "the site's":
                create_app(address, auth_origin, COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)
            else:
                create_app(
                    app_database_url,
                    auth_origin,
                    COOKIE_SECRET,
                    SIGN_IN_SECRET,
                    Gateway(address, "", "", "", spending_cap=0),
                )
        took = time.monotonic() - started
    assert took < 4


def test_every_reply_has_security_headers(client: TestClient, owner: psycopg.Connection) -> None:
    replies = [client.get("/cast"), client.get("/no-such-address"), client.post("/sign-in", json={})]
    owner.execute("REVOKE SELECT ON employees FROM company_search_app")
    try:
        replies.append(client.get("/cast"))
    finally:
        owner.execute("GRANT SELECT ON employees TO company_search_app")
    assert [reply.status_code for reply in replies] == [200, 404, 400, 500]
    for reply in replies:
        assert reply.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert reply.headers["Referrer-Policy"] == "no-referrer"
        assert reply.headers["Strict-Transport-Security"] == "max-age=63072000"
        assert reply.headers["X-Content-Type-Options"] == "nosniff"
        assert reply.headers["Cache-Control"] == "private, no-store"


@pytest.mark.usefixtures("prepared_app")
def test_a_missing_setting_stops_startup_with_its_name(
    monkeypatch: pytest.MonkeyPatch, app_database_url: str, gateway_database_url: str, running_neon: FakeNeonAuth
) -> None:
    settings = site_settings(app_database_url, gateway_database_url, running_neon.url)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    for name, value in settings.items():
        monkeypatch.setenv(name, "")
        with pytest.raises(SystemExit, match=f"^{name} is not set"):
            runpy.run_module("company_search.main")
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("SIGN_IN_SECRET", "short")
    with pytest.raises(SystemExit, match="^SIGN_IN_SECRET must be"):
        runpy.run_module("company_search.main")
    monkeypatch.setenv("SIGN_IN_SECRET", SIGN_IN_SECRET)
    live = TestClient(runpy.run_module("company_search.main")["app"], base_url="https://testserver")
    assert live.get("/api/cast").status_code == 200
