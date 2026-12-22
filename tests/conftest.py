"""The shared set-up: a throwaway database with a tiny company in it, a stand-in for Neon Auth, and the app."""

import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from uuid import uuid4

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jwt.algorithms import OKPAlgorithm
from psycopg import sql
from psycopg.conninfo import make_conninfo

from company_search import access
from company_search.api import create_app
from company_search.database import migrate

# The throwaway Postgres from README.md; CI sets its own.
SERVER_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:54329")


@pytest.fixture(scope="module")
def database_url() -> Iterator[str]:
    """A new, empty database on the test server, dropped afterwards."""
    name = f"test_{uuid4().hex}"
    with psycopg.connect(f"{SERVER_URL}/postgres", autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        yield f"{SERVER_URL}/{name}"
        server.execute(f"DROP DATABASE {name} WITH (FORCE)")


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
PROTECTED_TABLES = ["documents", "document_readers", "sandbox_changes", "audit_log", "passages"]

TEST_KEY = Ed25519PrivateKey.generate()
COOKIE_SECRET = "a secret used only by the tests, 32+ bytes"
SIGN_IN_SECRET = "another secret used only by the tests, 32+ bytes"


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
            server.execute(sql.SQL("ALTER ROLE company_search_app PASSWORD {}").format(APP_LOGIN["password"]))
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
def app(app_database_url: str, auth_origin: str) -> FastAPI:
    return create_app(app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET)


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


def claims(origin: str, employee: str) -> dict[str, Any]:
    return {"sub": f"user-{employee}", "iss": origin, "aud": origin, "exp": int(time.time()) + 900}


def signed_in(origin: str, employee: str) -> dict[str, str]:
    token = jwt.encode(claims(origin, employee), TEST_KEY, algorithm="EdDSA", headers={"kid": "test"})
    return {"Authorization": f"Bearer {token}"}
