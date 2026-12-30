"""Opening a document as an employee, and what every endpoint gives each employee: the API on a real Postgres, and
lock 2 on its own."""

import threading
import time
from http.server import HTTPServer

import jwt
import psycopg
import pytest
from conftest import (
    COOKIE_SECRET,
    EMPLOYEES,
    PROTECTED_TABLES,
    READERS,
    SIGN_IN_SECRET,
    TEST_KEY,
    FakeModels,
    KeyServer,
    asking,
    broken_documents,
    claims,
    new_visitor,
    signed_in,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient

from company_search.access import identify
from company_search.api import create_app
from company_search.llm import Gateway
from company_search.passages import embed_passages, fill_passages

# Every endpoint, with the documents it works on for each employee. An endpoint missing here fails the first test.
PERMISSIONS = {
    "GET /documents/{document_id}": READERS,
    "DELETE /documents/{document_id}": READERS,
    "DELETE /documents/{document_id}/access": READERS,
    "PUT /documents/{document_id}/access": READERS,
    "GET /audit-log": {"no document": EMPLOYEES},
    "GET /readable-documents": {"no document": EMPLOYEES},
    # Which document a saved answer used.
    "GET /starter-answers/{question_id}": READERS,
    # Which documents an answer may come from.
    "POST /ask": READERS,
    "GET /conversations/{conversation_id}": READERS,
    # Works on no document that exists.
    "POST /notes": {"no document": EMPLOYEES},
}
# For visitors who are not signed in yet: tested in test_sign_in.py.
BEFORE_SIGN_IN = {"GET /cast", "POST /sign-in", "POST /sign-in/{role}"}
# These two give the title of the document.
SHOWS_THE_TITLE = ["GET /documents/{document_id}", "GET /starter-answers/{question_id}"]
ASKING = ["POST /ask", "GET /conversations/{conversation_id}"]
CASES = [
    (endpoint, employee, document, employee in readers)
    for endpoint, documents in PERMISSIONS.items()
    if endpoint not in [*ASKING, "POST /notes"]
    for document, readers in documents.items()
    for employee in EMPLOYEES
]
# Hand-written: whose sandbox a request comes from, the employee, and whether they may read a visitor's note that is for Sales
# and the contractor.
NOTE_READERS = {
    ("its own", "engineer"): False,
    ("its own", "sales"): True,
    ("its own", "people"): False,
    ("its own", "finance"): False,
    ("its own", "contractor"): True,
    ("another", "engineer"): False,
    ("another", "sales"): False,
    ("another", "people"): False,
    ("another", "finance"): False,
    ("another", "contractor"): False,
}

OTHER_KEY = Ed25519PrivateKey.generate()


@pytest.fixture(scope="module", autouse=True)
def a_starter_answer_from_each_document(owner: psycopg.Connection) -> None:
    """For every employee, whoever may read it. The question's ID is the document's."""
    owner.execute(
        "INSERT INTO starter_answers SELECT documents.id, employees.id, '{}', 'What does it say?', 'Text [D1].',"
        " ARRAY[documents.id], '{1}' FROM documents, employees"
    )


def test_every_endpoint_is_in_the_permission_table(app: FastAPI) -> None:
    endpoints = {f"{method} {route.path}" for route in app.routes for method in route.methods}  # type: ignore[attr-defined]
    assert endpoints == PERMISSIONS.keys() | BEFORE_SIGN_IN


@pytest.mark.usefixtures("locks")
@pytest.mark.parametrize(("endpoint", "employee", "document", "allowed"), CASES)
def test_every_endpoint_and_employee_gets_what_the_table_says(
    client: TestClient, auth_origin: str, endpoint: str, employee: str, document: str, allowed: bool
) -> None:
    method, path = endpoint.split(" ")
    reply = client.request(
        method, path.format(document_id=document, question_id=document), headers=signed_in(auth_origin, employee)
    )
    assert reply.status_code == ((200 if method == "GET" else 204) if allowed else 404)
    assert ("Title of" in reply.text) == (allowed and endpoint in SHOWS_THE_TITLE)
    assert reply.headers["Cache-Control"] == "private, no-store"


@pytest.mark.usefixtures("locks")
@pytest.mark.parametrize("employee", EMPLOYEES)
def test_asking_gives_each_employee_what_the_table_says(
    client: TestClient,
    auth_origin: str,
    owner: psycopg.Connection,
    gateway: Gateway,
    models: FakeModels,
    employee: str,
) -> None:
    fill_passages(owner)
    embed_passages(owner, gateway)
    # Cites whatever it is given.
    models.chat = lambda asked: " ".join(f"[D{number}]" for number in range(1, 7))
    headers = signed_in(auth_origin, employee)
    first = client.post("/ask", json={"question": "What is in the text?"}, headers=headers)
    path = f"/conversations/{first.json()['conversation_id']}"
    for endpoint, reply in zip(ASKING, (first, client.get(path, headers=headers)), strict=True):
        assert reply.status_code == 200
        readable = {document for document, readers in PERMISSIONS[endpoint].items() if employee in readers}
        assert {document for document in READERS if document in reply.text} == readable
        assert reply.headers["Cache-Control"] == "private, no-store"


@pytest.mark.usefixtures("locks")
@pytest.mark.parametrize(("sandbox", "employee"), NOTE_READERS)
@pytest.mark.parametrize("endpoint", [endpoint for endpoint, documents in PERMISSIONS.items() if documents is READERS])
def test_every_endpoint_gives_a_note_only_to_its_visitors_readers(
    app: FastAPI,
    auth_origin: str,
    owner: psycopg.Connection,
    gateway: Gateway,
    models: FakeModels,
    endpoint: str,
    sandbox: str,
    employee: str,
) -> None:
    fill_passages(owner)
    embed_passages(owner, gateway)
    owner.execute("TRUNCATE answer_counts")
    allowed = NOTE_READERS[sandbox, employee]
    headers = signed_in(auth_origin, employee)
    its_visitor = new_visitor(app)
    # Whoever is signed in may add one.
    note = {"text": "Gate 7 is open.", "readers": ["sales", "contractor"]}
    added = its_visitor.post("/notes", json=note, headers=headers)
    assert added.status_code == 201
    document = added.json()["id"]
    client = its_visitor if sandbox == "its own" else new_visitor(app)
    if endpoint in ASKING:
        # Cites whatever it is given.
        models.chat = lambda asked: " ".join(f"[D{number}]" for number in range(1, 8))
        reply = client.post("/ask", json={"question": "Which gate is open?"}, headers=headers)
        if endpoint != "POST /ask":
            reply = client.get(f"/conversations/{reply.json()['conversation_id']}", headers=headers)
        assert reply.status_code == 200
    else:
        method, path = endpoint.split(" ")
        # As if a saved answer had come from it.
        owner.execute(
            "INSERT INTO starter_answers SELECT %(id)s, id, '{}', 'Which?', 'Text [D1].', ARRAY[%(id)s], '{1}' FROM employees",
            {"id": document},
        )
        reply = client.request(method, path.format(document_id=document, question_id=document), headers=headers)
        assert reply.status_code == ((200 if method == "GET" else 204) if allowed else 404)
    assert ("My note: Gate 7" in reply.text) == (allowed and endpoint in [*SHOWS_THE_TITLE, *ASKING])


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_lock_2_alone_shows_only_readable_documents(app_database_url: str, employee: str) -> None:
    with psycopg.connect(app_database_url) as connection:
        assert identify(connection, f"user-{employee}", "a visitor") == employee
        shown = {document for (document,) in connection.execute("SELECT id FROM documents")}
    assert shown == {document for document, readers in READERS.items() if employee in readers}


def test_lock_2_alone_shows_a_note_only_to_its_visitors_readers(
    app_database_url: str, owner: psycopg.Connection
) -> None:
    def shown(sandbox: str, employee: str) -> tuple[int, int]:
        with asking(app_database_url, employee, sandbox) as asker:
            [counts] = asker.connection.execute(
                "SELECT (SELECT count(*) FROM documents WHERE id = 'a_note'),"
                " (SELECT count(*) FROM passages WHERE document_id = 'a_note')"
            ).fetchall()
        return counts

    with asking(app_database_url, "engineer", "its own") as asker:
        asker.connection.execute(
            "SELECT add_note('a_note', 'Title', 'Text.', '{sales,contractor}', now() + interval '1 day', '{Text.}', '{NULL}')"
        )
    try:
        assert {who: shown(*who) for who in NOTE_READERS} == {
            who: (1, 1) if allowed else (0, 0) for who, allowed in NOTE_READERS.items()
        }
        # Before the clean-up comes.
        owner.execute("UPDATE documents SET expires_at = now() WHERE id = 'a_note'")
        assert {shown(*who) for who in NOTE_READERS} == {(0, 0)}
    finally:
        owner.execute("DELETE FROM documents WHERE id = 'a_note'")


def test_nobody_set_means_no_documents(app_database_url: str) -> None:
    def count(connection: psycopg.Connection) -> list[tuple[int]]:
        return connection.execute(
            "SELECT count(*) FROM documents UNION ALL SELECT count(*) FROM document_readers"
        ).fetchall()

    with psycopg.connect(app_database_url, autocommit=True) as connection:
        assert count(connection) == [(0,), (0,)]
        with connection.transaction():
            identify(connection, "user-engineer", "a visitor")
            assert count(connection) == [(3,), (3,)]
        with connection.transaction():
            # A forgotten visitor hides everything, instead of ignoring what the visitor took away.
            connection.execute("SELECT set_config('app.employee_id', 'engineer', true)")
            assert count(connection)[0] == (0,)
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
            "INSERT INTO documents VALUES ('new', 'jira', '', '', '', false, 'random')",
            "INSERT INTO passages VALUES ('salary_page', 1, '', '')",
            "UPDATE documents SET visitor_id = 'x'",
            "ALTER TABLE documents DISABLE ROW LEVEL SECURITY",
            "SELECT gold_answer FROM questions",
            "UPDATE sandbox_changes SET visitor_id = 'x'",
            "UPDATE audit_log SET outcome = 'done'",
            "DELETE FROM audit_log",
            "INSERT INTO audit_log (at) VALUES ('2020-01-01')",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(refused)


@pytest.mark.usefixtures("owner")
def test_app_refuses_to_start_as_the_owner(database_url: str, auth_origin: str, idle_gateway: Gateway) -> None:
    with pytest.raises(RuntimeError, match="row level security"):
        create_app(database_url, auth_origin, COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)


@pytest.mark.parametrize("table", PROTECTED_TABLES)
def test_app_refuses_to_start_when_a_table_has_no_lock_2(
    app_database_url: str, auth_origin: str, owner: psycopg.Connection, idle_gateway: Gateway, table: str
) -> None:
    owner.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    try:
        with pytest.raises(RuntimeError, match="row level security"):
            create_app(app_database_url, auth_origin, COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)
    finally:
        owner.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def test_errors_share_one_format(client: TestClient, auth_origin: str, owner: psycopg.Connection) -> None:
    headers = signed_in(auth_origin, "people")
    replies = [
        client.get("/documents/a%00b", headers=headers),
        client.get("/documents/salary_page"),
        client.get("/documents/no_such_page", headers=headers),
        client.get("/no-such-address"),
        client.get("/documents/salary_page/"),
        client.post("/documents/salary_page"),
        client.get(f"/documents/{'a' * 101}", headers=headers),
    ]
    with broken_documents(owner):
        replies.append(client.get("/documents/salary_page", headers=headers))
    assert [reply.status_code for reply in replies] == [400, 401, 404, 404, 404, 405, 400, 500]
    for reply in replies:
        assert reply.json().keys() == {"error"}
        assert isinstance(reply.json()["error"], str)
        assert reply.headers["Cache-Control"] == "private, no-store"
    assert "document_id" in replies[0].json()["error"]
    assert replies[-1].json() == {"error": "Something went wrong."}


@pytest.mark.parametrize("keys", [None, b"<html>Down</html>", b"null", b'{"keys": []}'])
def test_sign_in_outage_is_503_not_401(app_database_url: str, idle_gateway: Gateway, keys: bytes | None) -> None:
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
        client = TestClient(
            create_app(app_database_url, f"{origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)
        )
        reply = client.get("/documents/handbook", headers=signed_in(origin, "people"))
        if keys is not None:
            server.shutdown()
    assert reply.status_code == 503
    assert reply.json() == {"error": "Sign-in is unavailable. Try again."}
    assert reply.headers["Cache-Control"] == "private, no-store"
