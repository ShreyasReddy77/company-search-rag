"""Taking a document away in a visitor's own sandbox, and the audit log: the API on a real Postgres, and lock 2 alone."""

import re
from datetime import UTC, datetime, timedelta

import jwt
import psycopg
import pytest
from conftest import COOKIE_SECRET, SIGN_IN_SECRET, broken_documents, new_visitor, signed_in
from fastapi import FastAPI
from fastapi.testclient import TestClient

from company_search.access import identify
from company_search.api import create_app
from company_search.llm import Gateway

COOKIE = "__Host-visitor"


def status(client: TestClient, origin: str, employee: str, request: str) -> int:
    """`request` is a method and a path, such as "GET /documents/handbook"."""
    method, path = request.split(" ")
    return client.request(method, path, headers=signed_in(origin, employee)).status_code


def audit_log(client: TestClient, origin: str, employee: str = "contractor") -> list[dict[str, object]]:
    reply = client.get("/audit-log", headers=signed_in(origin, employee))
    entries: list[dict[str, object]] = reply.json()
    return entries


@pytest.mark.usefixtures("locks")
def test_removal_restore_and_deletion_apply_on_the_next_request(client: TestClient, auth_origin: str) -> None:
    steps = [
        ("sales", "GET /documents/quote_email", 200),
        ("sales", "DELETE /documents/quote_email/access", 204),
        ("sales", "GET /documents/quote_email", 404),
        # Already taken away: like any document this employee can't read.
        ("sales", "DELETE /documents/quote_email/access", 404),
        ("sales", "DELETE /documents/quote_email", 404),
        # Only this employee's access, and only this document.
        ("finance", "GET /documents/quote_email", 200),
        ("sales", "GET /documents/handbook", 200),
        ("finance", "DELETE /documents/quote_email/access", 204),
        ("sales", "PUT /documents/quote_email/access", 204),
        ("sales", "GET /documents/quote_email", 200),
        # Restoring brings back only this employee's access.
        ("finance", "GET /documents/quote_email", 404),
        ("finance", "PUT /documents/quote_email/access", 204),
        ("finance", "GET /documents/quote_email", 200),
        ("sales", "DELETE /documents/quote_email", 204),
        ("sales", "GET /documents/quote_email", 404),
        ("finance", "GET /documents/quote_email", 404),
    ]
    assert [status(client, auth_origin, employee, request) for employee, request, _ in steps] == [
        expected for _, _, expected in steps
    ]


@pytest.mark.usefixtures("locks")
def test_restore_does_not_bring_back_a_deleted_document(client: TestClient, auth_origin: str) -> None:
    assert status(client, auth_origin, "sales", "DELETE /documents/quote_email/access") == 204
    assert status(client, auth_origin, "finance", "DELETE /documents/quote_email") == 204
    for employee in ("sales", "finance"):
        assert status(client, auth_origin, employee, "PUT /documents/quote_email/access") == 404
        assert status(client, auth_origin, employee, "GET /documents/quote_email") == 404


@pytest.mark.usefixtures("locks")
def test_a_sandbox_can_only_take_away(client: TestClient, auth_origin: str) -> None:
    replies = [
        client.request(method, f"/documents/{document}{path}", headers=signed_in(auth_origin, "sales"))
        for document in ("salary_page", "personal_note", "no_such_page")
        for method, path in (("PUT", "/access"), ("DELETE", "/access"), ("DELETE", ""), ("PUT", "/access"), ("GET", ""))
    ]
    assert {(reply.status_code, reply.text) for reply in replies} == {(404, '{"error":"Document not found."}')}
    # Trying to delete a document you can't read changes nothing for those who can.
    assert status(client, auth_origin, "people", "GET /documents/salary_page") == 200


@pytest.mark.usefixtures("locks")
def test_two_visitors_never_affect_each_other(app: FastAPI, auth_origin: str) -> None:
    first, second = new_visitor(app), new_visitor(app)
    assert status(first, auth_origin, "sales", "DELETE /documents/quote_email/access") == 204
    assert status(first, auth_origin, "sales", "DELETE /documents/handbook") == 204
    assert status(second, auth_origin, "sales", "GET /documents/quote_email") == 200
    assert status(second, auth_origin, "sales", "GET /documents/handbook") == 200
    assert status(second, auth_origin, "sales", "PUT /documents/quote_email/access") == 204
    assert status(first, auth_origin, "sales", "GET /documents/quote_email") == 404
    assert [entry["action"] for entry in audit_log(first, auth_origin)] == ["open", "delete", "remove"]
    assert [entry["action"] for entry in audit_log(second, auth_origin)] == ["restore", "open", "open"]


def test_lock_2_alone_keeps_each_sandbox_to_its_visitor(app_database_url: str) -> None:
    change = "INSERT INTO sandbox_changes VALUES (%s, 'quote_email', %s, now() + interval '1 day')"
    entry = "INSERT INTO audit_log (request_id, employee_id, visitor_id, action, document_ids, outcome)"
    with psycopg.connect(app_database_url, autocommit=True) as connection:
        with connection.transaction():
            identify(connection, "user-sales", "first")
            connection.execute(change, ("first", "sales"))
        with connection.transaction():
            identify(connection, "user-finance", "first")
            connection.execute(change, ("first", "finance"))
            connection.execute(change, ("first", None))
            connection.execute(f"{entry} VALUES ('r', 'finance', 'first', 'open', '{{}}', 'done')")
        refused = [
            (change, ("first", "sales")),
            (change, ("second", "finance")),
            (f"{entry} VALUES ('r', 'sales', 'first', 'open', '{{}}', 'done')", None),
            (f"{entry} VALUES ('r', 'finance', 'second', 'open', '{{}}', 'done')", None),
        ]
        for statement, values in refused:
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                identify(connection, "user-finance", "first")
                connection.execute(statement, values)
        with connection.transaction():
            identify(connection, "user-finance", "second")
            assert connection.execute("SELECT * FROM sandbox_changes").fetchall() == []
            assert connection.execute("SELECT * FROM audit_log").fetchall() == []
            assert connection.execute("DELETE FROM sandbox_changes").rowcount == 0
        with connection.transaction():
            identify(connection, "user-finance", "first")
            # Their own removal goes; another employee's removal and the deletion for everyone stay.
            assert connection.execute("DELETE FROM sandbox_changes").rowcount == 1
            assert set(connection.execute("SELECT employee_id FROM sandbox_changes")) == {("sales",), (None,)}


def test_sandbox_is_ignored_after_24_hours_and_its_rows_go_on_the_next_change(
    app_database_url: str, auth_origin: str, owner: psycopg.Connection, idle_gateway: Gateway
) -> None:
    # The clock starts in the past, because Postgres checks the end of a sandbox against its own real clock.
    now = datetime.now(UTC) - timedelta(hours=25)
    app = create_app(
        app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway, lambda: now
    )
    client = new_visitor(app)
    live = new_visitor(
        create_app(app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway)
    )

    def saved(document: str) -> int:
        return len(owner.execute("SELECT 1 FROM sandbox_changes WHERE document_id = %s", (document,)).fetchall())

    owner.execute("DELETE FROM sandbox_changes")
    assert status(live, auth_origin, "sales", "DELETE /documents/handbook/access") == 204
    assert status(client, auth_origin, "sales", "DELETE /documents/quote_email/access") == 204
    now += timedelta(hours=23, minutes=59)
    assert status(client, auth_origin, "sales", "GET /documents/quote_email") == 404
    now += timedelta(minutes=1)
    assert status(client, auth_origin, "sales", "GET /documents/quote_email") == 200
    assert [entry["outcome"] for entry in audit_log(client, auth_origin)] == ["done"]
    assert saved("quote_email") == 1
    assert status(client, auth_origin, "engineer", "DELETE /documents/shared_page/access") == 204
    assert (saved("quote_email"), saved("shared_page"), saved("handbook")) == (0, 1, 1)


def test_removal_holds_until_the_cookie_ends_when_the_database_clock_is_ahead(
    app_database_url: str, auth_origin: str, idle_gateway: Gateway
) -> None:
    now = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    app = create_app(
        app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, idle_gateway, lambda: now
    )
    client = new_visitor(app)
    # The sandbox is over by the database's clock, but the cookie is still good by ours.
    now += timedelta(hours=23, minutes=59)
    assert status(client, auth_origin, "sales", "DELETE /documents/quote_email/access") == 204
    # Another visitor's change cleans up.
    assert status(new_visitor(app), auth_origin, "sales", "DELETE /documents/handbook/access") == 204
    assert status(client, auth_origin, "sales", "GET /documents/quote_email") == 404


def test_visitor_cookie_is_signed_httponly_secure_and_samesite(app: FastAPI, auth_origin: str) -> None:
    client = TestClient(app, base_url="https://testserver")
    # An error reply carries it too.
    reply = client.get("/documents/no_such_page", headers=signed_in(auth_origin, "sales"))
    name_and_value, *attributes = reply.headers["Set-Cookie"].split("; ")
    assert name_and_value.startswith(f"{COOKIE}=")
    assert {attribute.lower() for attribute in attributes} == {
        "httponly", "secure", "samesite=strict", "path=/", "max-age=86400",
    }  # fmt: skip
    assert "Set-Cookie" not in client.get("/audit-log", headers=signed_in(auth_origin, "sales")).headers

    cookie = client.cookies[COOKIE]
    content = jwt.decode(cookie, options={"verify_signature": False})
    header, _, signature = cookie.split(".")
    other_content = jwt.encode({**content, "visitor_id": "x"}, COOKIE_SECRET, algorithm="HS256").split(".")[1]
    past = int(datetime.now(UTC).timestamp()) - 1
    bad_cookies = {
        "not a cookie of ours": "abc",
        "other secret": jwt.encode(content, "another secret that is 32+ bytes long", algorithm="HS256"),
        "unsigned": jwt.encode(content, "", algorithm="none"),
        "edited": f"{header}.{other_content}.{signature}",
        "expired": jwt.encode({**content, "expires_at": past}, COOKIE_SECRET, algorithm="HS256"),
    }
    for name, bad_cookie in bad_cookies.items():
        stranger = TestClient(app, base_url="https://testserver", headers={"Cookie": f"{COOKIE}={bad_cookie}"})
        reply = stranger.get("/audit-log", headers=signed_in(auth_origin, "sales"))
        assert (reply.json(), "Set-Cookie" in reply.headers) == ([], True), name
    assert len(audit_log(client, auth_origin)) == 1


def test_visitor_cookie_never_signs_anyone_in(client: TestClient, auth_origin: str) -> None:
    assert status(client, auth_origin, "people", "GET /documents/salary_page") == 200
    assert client.get("/documents/salary_page").status_code == 401
    assert client.get("/audit-log").status_code == 401
    assert status(client, auth_origin, "sales", "GET /documents/salary_page") == 404


def test_app_refuses_to_start_with_a_short_cookie_secret(
    app_database_url: str, auth_origin: str, idle_gateway: Gateway
) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        create_app(app_database_url, auth_origin, "", SIGN_IN_SECRET, idle_gateway)


@pytest.mark.usefixtures("locks")
def test_audit_log_records_every_action_and_field(
    client: TestClient, auth_origin: str, owner: psycopg.Connection
) -> None:
    owner.execute("UPDATE employees SET name = 'Name of ' || id")
    before = datetime.now(UTC)
    for employee, request in (
        ("sales", "GET /documents/quote_email"),
        ("sales", "DELETE /documents/quote_email/access"),
        ("sales", "PUT /documents/quote_email/access"),
        ("finance", "DELETE /documents/quote_email"),
        ("sales", "GET /documents/salary_page"),
        ("sales", "GET /documents/no_such_page"),
    ):
        status(client, auth_origin, employee, request)
    entries = audit_log(client, auth_origin)[::-1]
    times = [datetime.fromisoformat(str(entry.pop("at"))) for entry in entries]
    # The database keeps the time, so its clock may be a little off from ours.
    assert before - timedelta(seconds=5) < times[0] <= times[-1] < datetime.now(UTC) + timedelta(seconds=5)
    request_ids = [str(entry.pop("request_id")) for entry in entries]
    assert len(set(request_ids)) == 6
    assert all(re.fullmatch("[0-9a-f]{32}", request_id) for request_id in request_ids)
    assert entries == [
        {
            "employee_id": employee,
            "employee_name": f"Name of {employee}",
            "action": action,
            "document_ids": [document],
            "outcome": outcome,
        }
        for employee, action, document, outcome in (
            ("sales", "open", "quote_email", "done"),
            ("sales", "remove", "quote_email", "done"),
            ("sales", "restore", "quote_email", "done"),
            ("finance", "delete", "quote_email", "done"),
            ("sales", "open", "salary_page", "not_found"),
            ("sales", "open", "no_such_page", "not_found"),
        )
    ]


def test_audit_log_lists_the_newest_100(client: TestClient, auth_origin: str) -> None:
    for number in range(101):
        status(client, auth_origin, "sales", f"GET /documents/page_{number}")
    entries = audit_log(client, auth_origin)
    assert len(entries) == 100
    assert entries[0]["document_ids"] == ["page_100"]


def test_every_log_line_has_the_request_id_and_nothing_private(
    client: TestClient, auth_origin: str, owner: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    headers = signed_in(auth_origin, "sales")
    with broken_documents(owner):
        replies = [client.get("/documents/handbook", headers=headers) for _ in range(2)]
    assert [reply.status_code for reply in replies] == [500, 500]
    crashes = [record.getMessage() for record in caplog.records if record.levelname == "ERROR"]
    found = [re.match(r"\[([0-9a-f]{32})\] ", line) for line in crashes]
    assert len({match[1] for match in found if match}) == len(crashes) == 2
    assert all(re.match(r"\[([0-9a-f]{32}|-)\] ", record.getMessage()) for record in caplog.records)
    assert "InsufficientPrivilege" in caplog.text
    for private in (headers["Authorization"].split(" ")[1], client.cookies[COOKIE], "testclient"):
        assert private not in caplog.text
