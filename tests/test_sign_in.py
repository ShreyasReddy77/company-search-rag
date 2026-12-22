"""Signing in as the cast, by one click or by email and password: the API, and the script that makes the accounts, on a
real Postgres. A stand-in answers for Neon Auth the way the real one did on 22 Dec (docs/RESEARCH.md)."""

import hashlib
import json
import runpy
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import HTTPServer

import httpx2
import jwt
import psycopg
import pytest
from conftest import (
    COOKIE_SECRET,
    EMPLOYEES,
    SERVER_URL,
    SIGN_IN_SECRET,
    TEST_KEY,
    KeyServer,
    new_visitor,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from company_search import sign_in
from company_search.api import create_app
from company_search.prepare_site import prepare_site

SESSION_COOKIE = "__Secure-neon-auth.session_token"
# What each employee may read, and one document they may not.
MAY_READ = {
    "engineer": "engineering_page", "sales": "quote_email", "people": "salary_page", "finance": "quote_email",
    "contractor": "shared_page",
}  # fmt: skip
MAY_NOT_READ = {
    "engineer": "salary_page", "sales": "engineering_page", "people": "quote_email", "finance": "salary_page",
    "contractor": "handbook",
}  # fmt: skip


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
        self.refuses = False
        self.token_seconds = 900
        self.sign_in_seconds = 0.0


@pytest.fixture(scope="module")
def running_neon() -> Iterator[FakeNeonAuth]:
    with FakeNeonAuth() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture(scope="module")
def prepared_app(
    running_neon: FakeNeonAuth, owner: psycopg.Connection, database_url: str, app_database_url: str
) -> FastAPI:
    """The app after the script has made the five accounts."""
    owner.execute("UPDATE employees SET auth_user_id = NULL")
    with psycopg.connect(f"{SERVER_URL}/postgres") as server:
        # The script sets the shared role's password; see `owner` in conftest.
        server.execute("SELECT pg_advisory_xact_lock(1)")
        with pytest.raises(SystemExit, match="sign-up is still open"):
            prepare_site(database_url, app_database_url, running_neon.url, SIGN_IN_SECRET)
    return create_app(app_database_url, running_neon.url, COOKIE_SECRET, SIGN_IN_SECRET)


@pytest.fixture
def neon(running_neon: FakeNeonAuth, prepared_app: FastAPI, owner: psycopg.Connection) -> FakeNeonAuth:
    """Working, never asked, and with no attempt or token saved on our side."""
    running_neon.sign_ins.clear()
    running_neon.refuses = False
    running_neon.sign_up_open = True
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
    for token in (one_click.json()["token"], with_password(client, neon, employee)):
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get(f"/documents/{MAY_READ[employee]}", headers=headers).status_code == 200
        assert client.get(f"/documents/{MAY_NOT_READ[employee]}", headers=headers).status_code == 404


def test_cast_lists_the_five_with_their_sign_in_address(client: TestClient) -> None:
    cast = client.get("/cast").json()
    assert [member["role"] for member in cast] == EMPLOYEES
    assert cast[0] == {
        "role": "engineer", "name": "engineer", "title": "", "email": "engineer@redwoodinference.example",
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
    assert refused.json() == {"error": "Too many sign-ins. Try again later."}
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
    with psycopg.connect(f"{SERVER_URL}/postgres") as server:
        server.execute("SELECT pg_advisory_xact_lock(1)")
        prepare_site(database_url, app_database_url, neon.url, SIGN_IN_SECRET)
        # Someone else may have made this account, so it is not taken over.
        neon.sign_up_open = True
        owner.execute("UPDATE employees SET auth_user_id = NULL WHERE id = 'sales'")
        try:
            with pytest.raises(SystemExit, match="No account made for sales@"):
                prepare_site(database_url, app_database_url, neon.url, SIGN_IN_SECRET)
        finally:
            owner.execute(
                "UPDATE employees SET auth_user_id = %s WHERE id = 'sales'", (f"id-of-{sign_in_address('sales')}",)
            )
    assert neon.passwords == before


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
    monkeypatch: pytest.MonkeyPatch, app_database_url: str, running_neon: FakeNeonAuth
) -> None:
    settings = {
        "APP_DATABASE_URL": app_database_url,
        "NEON_AUTH_BASE_URL": running_neon.url,
        "COOKIE_SECRET": COOKIE_SECRET,
        "SIGN_IN_SECRET": SIGN_IN_SECRET,
    }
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
