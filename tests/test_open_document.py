"""Opening a document as an employee: the API on a real Postgres, and lock 2 on its own."""

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jwt.algorithms import OKPAlgorithm
from psycopg import sql
from psycopg.conninfo import make_conninfo

from company_search.access import identify_employee
from company_search.api import create_app
from company_search.database import migrate

# The role is shared by every database on the test server, so this always sets the same throwaway password.
APP_LOGIN = {"user": "company_search_app", "password": "postgres"}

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
# Every endpoint, with the documents each employee gets a 200 for. An endpoint missing here fails the first test.
PERMISSIONS = {"GET /documents/{document_id}": READERS}
CASES = [
    (endpoint, employee, document, employee in readers)
    for endpoint, documents in PERMISSIONS.items()
    for document, readers in documents.items()
    for employee in EMPLOYEES
]

TEST_KEY, OTHER_KEY = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()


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
        connection.execute(sql.SQL("ALTER ROLE company_search_app PASSWORD {}").format(APP_LOGIN["password"]))
        for name in EMPLOYEES:
            connection.execute(
                "INSERT INTO employees (id, name, title, team, email, auth_user_id) VALUES (%s, %s, '', '', %s, %s)",
                (name, name, name, f"user-{name}"),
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
def app(app_database_url: str, auth_origin: str) -> FastAPI:
    return create_app(app_database_url, f"{auth_origin}/neondb/auth")


@pytest.fixture(scope="module")
def client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def claims(origin: str, employee: str) -> dict[str, Any]:
    return {"sub": f"user-{employee}", "iss": origin, "aud": origin, "exp": int(time.time()) + 900}


def signed_in(origin: str, employee: str) -> dict[str, str]:
    token = jwt.encode(claims(origin, employee), TEST_KEY, algorithm="EdDSA", headers={"kid": "test"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(params=["both locks", "lock 1 alone"])
def locks(request: pytest.FixtureRequest, owner: psycopg.Connection) -> Iterator[None]:
    """With both locks on, one would hide a bug in the other."""
    tables = ["documents", "document_readers"] if request.param == "lock 1 alone" else []
    for table in tables:
        owner.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    yield
    for table in tables:
        owner.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def test_every_endpoint_is_in_the_permission_table(app: FastAPI) -> None:
    endpoints = {f"{method} {route.path}" for route in app.routes for method in route.methods}  # type: ignore[attr-defined]
    assert endpoints == PERMISSIONS.keys()


@pytest.mark.usefixtures("locks")
@pytest.mark.parametrize(("endpoint", "employee", "document", "allowed"), CASES)
def test_every_endpoint_and_employee_gets_what_the_table_says(
    client: TestClient, auth_origin: str, endpoint: str, employee: str, document: str, allowed: bool
) -> None:
    method, path = endpoint.split(" ")
    reply = client.request(method, path.format(document_id=document), headers=signed_in(auth_origin, employee))
    assert reply.status_code == (200 if allowed else 404)
    assert (f"Title of {document}" in reply.text) == allowed
    assert reply.headers["Cache-Control"] == "private, no-store"


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_lock_2_alone_shows_only_readable_documents(app_database_url: str, employee: str) -> None:
    with psycopg.connect(app_database_url) as connection:
        assert identify_employee(connection, f"user-{employee}") == employee
        shown = {document for (document,) in connection.execute("SELECT id FROM documents")}
    assert shown == {document for document, readers in READERS.items() if employee in readers}


def test_no_employee_set_means_no_documents(app_database_url: str) -> None:
    def count(connection: psycopg.Connection) -> list[tuple[int]]:
        return connection.execute(
            "SELECT count(*) FROM documents UNION ALL SELECT count(*) FROM document_readers"
        ).fetchall()

    with psycopg.connect(app_database_url, autocommit=True) as connection:
        assert count(connection) == [(0,), (0,)]
        with connection.transaction():
            identify_employee(connection, "user-engineer")
            assert count(connection) == [(3,), (3,)]
        # A pooled connection goes to the next request with nothing left on it.
        assert count(connection) == [(0,), (0,)]


def test_opened_document_has_its_text_and_nothing_about_the_benchmark(client: TestClient, auth_origin: str) -> None:
    reply = client.get("/documents/salary_page", headers=signed_in(auth_origin, "people"))
    assert reply.json() == {
        "id": "salary_page", "source": "confluence", "title": "Title of salary_page", "content": "Text.",
    }  # fmt: skip


def test_hidden_and_missing_documents_get_the_same_reply(client: TestClient, auth_origin: str) -> None:
    hidden, missing = (
        client.get(f"/documents/{document}", headers=signed_in(auth_origin, "sales"))
        for document in ("salary_page", "no_such_page")
    )
    assert hidden.status_code == missing.status_code == 404
    assert hidden.content == missing.content
    assert hidden.headers == missing.headers


def test_bad_tokens_are_refused(client: TestClient, auth_origin: str) -> None:
    good = claims(auth_origin, "people")
    no_expiry = {name: value for name, value in good.items() if name != "exp"}
    kid = {"kid": "test"}
    public_bytes = TEST_KEY.public_key().public_bytes_raw()
    tokens = {
        "not a token": "abc",
        "other key": jwt.encode(good, OTHER_KEY, algorithm="EdDSA", headers=kid),
        "unknown key id": jwt.encode(good, OTHER_KEY, algorithm="EdDSA", headers={"kid": "other"}),
        "no key id": jwt.encode(good, TEST_KEY, algorithm="EdDSA"),
        "unsigned": jwt.encode(good, "", algorithm="none", headers=kid),
        "public key used as a password": jwt.encode(good, public_bytes, algorithm="HS256", headers=kid),
        "expired": jwt.encode({**good, "exp": int(time.time()) - 1}, TEST_KEY, algorithm="EdDSA", headers=kid),
        "no expiry": jwt.encode(no_expiry, TEST_KEY, algorithm="EdDSA", headers=kid),
        "wrong issuer": jwt.encode({**good, "iss": "https://x.example"}, TEST_KEY, algorithm="EdDSA", headers=kid),
        "wrong audience": jwt.encode({**good, "aud": "https://x.example"}, TEST_KEY, algorithm="EdDSA", headers=kid),
        "unknown user": jwt.encode({**good, "sub": "user-nobody"}, TEST_KEY, algorithm="EdDSA", headers=kid),
    }
    headers = {name: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}
    headers |= {"missing": {}, "not a bearer token": {"Authorization": "Basic abc"}}
    replies = {name: client.get("/documents/salary_page", headers=header) for name, header in headers.items()}
    assert {name: reply.status_code for name, reply in replies.items()} == dict.fromkeys(headers, 401)
    # One message, so nobody learns which accounts exist.
    assert len({reply.content for reply in replies.values()}) == 1


def test_removed_access_applies_on_the_next_request_with_the_same_token(
    client: TestClient, auth_origin: str, owner: psycopg.Connection
) -> None:
    headers = signed_in(auth_origin, "sales")
    assert client.get("/documents/quote_email", headers=headers).status_code == 200
    owner.execute("DELETE FROM document_readers WHERE document_id = 'quote_email' AND employee_id = 'sales'")
    try:
        assert client.get("/documents/quote_email", headers=headers).status_code == 404
    finally:
        owner.execute("INSERT INTO document_readers VALUES ('quote_email', 'sales')")


def test_app_role_cannot_bypass_or_change_access(app_database_url: str) -> None:
    with psycopg.connect(app_database_url, autocommit=True) as connection:
        powers = connection.execute(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb,"
            " EXISTS (SELECT 1 FROM pg_class WHERE relowner = pg_roles.oid),"
            " EXISTS (SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid)"
            " FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        assert powers == (False,) * 6
        for refused in (
            "INSERT INTO document_readers VALUES ('salary_page', 'sales')",
            "UPDATE employees SET auth_user_id = 'user-sales' WHERE id = 'people'",
            "DELETE FROM documents",
            "ALTER TABLE documents DISABLE ROW LEVEL SECURITY",
            "SELECT gold_answer FROM questions",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(refused)


@pytest.mark.usefixtures("owner")
def test_app_refuses_to_start_as_the_owner(database_url: str, auth_origin: str) -> None:
    with pytest.raises(RuntimeError, match="row level security"):
        create_app(database_url, auth_origin)


def test_errors_share_one_format(client: TestClient, auth_origin: str, owner: psycopg.Connection) -> None:
    headers = signed_in(auth_origin, "people")
    replies = [
        client.get("/documents/a%00b", headers=headers),
        client.get("/documents/salary_page"),
        client.get("/documents/no_such_page", headers=headers),
        client.get("/no-such-address"),
        client.get("/documents/salary_page/"),
        client.post("/documents/salary_page"),
    ]
    owner.execute("REVOKE SELECT ON documents FROM company_search_app")
    try:
        replies.append(client.get("/documents/salary_page", headers=headers))
    finally:
        owner.execute("GRANT SELECT ON documents TO company_search_app")
    assert [reply.status_code for reply in replies] == [400, 401, 404, 404, 404, 405, 500]
    for reply in replies:
        assert reply.json().keys() == {"error"}
        assert isinstance(reply.json()["error"], str)
        assert reply.headers["Cache-Control"] == "private, no-store"
    assert "document_id" in replies[0].json()["error"]
    assert replies[-1].json() == {"error": "Something went wrong."}


@pytest.mark.parametrize("keys", [None, b"<html>Down</html>", b"null", b'{"keys": []}'])
def test_sign_in_outage_is_503_not_401(app_database_url: str, keys: bytes | None) -> None:
    """`None` = nothing answers; the rest are answers that hold no key."""

    class BrokenKeyServer(KeyServer):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(keys or b"")

    with HTTPServer(("127.0.0.1", 0), BrokenKeyServer) as server:
        if keys is None:
            server.server_close()
        else:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        client = TestClient(create_app(app_database_url, f"{origin}/neondb/auth"), raise_server_exceptions=False)
        reply = client.get("/documents/handbook", headers=signed_in(origin, "people"))
        if keys is not None:
            server.shutdown()
    assert reply.status_code == 503
    assert reply.json() == {"error": "Sign-in is unavailable. Try again."}
    assert reply.headers["Cache-Control"] == "private, no-store"
