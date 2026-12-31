"""Decides who may read what, and lets a visitor take that away in their own sandbox. Lock 1 is `MAY_READ`; lock 2 is
Postgres, which needs `identify` or `SignedInEmployee.transaction` in each transaction."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg

from company_search.database import limit_queries
from company_search.visitor import Visitor

# The one access rule (P1): a condition for any query on `documents`, whether it opens one or searches them all.
# The query must be given `SignedInEmployee.may_read_values`; without them psycopg refuses to run it.
MAY_READ = """(
    EXISTS (SELECT 1 FROM document_readers WHERE document_id = documents.id AND employee_id = %(employee_id)s)
    AND (documents.visitor_id IS NULL OR documents.visitor_id = %(visitor_id)s AND documents.expires_at > now())
    AND NOT EXISTS (
        SELECT 1 FROM sandbox_changes
        WHERE document_id = documents.id AND visitor_id = %(visitor_id)s
            AND (employee_id IS NULL OR employee_id = %(employee_id)s)
    )
)"""

# The cookie ends by our clock and the clean-up runs by the database's. Cleaning up early would give access back.
CLEAN_UP_DELAY = timedelta(minutes=5)


@dataclass(frozen=True)
class SignedInEmployee:
    """Who is asking, in whose sandbox, and a connection. Lock 2 knows both until the transaction that is open now ends."""

    employee_id: str
    visitor: Visitor
    connection: psycopg.Connection

    @property
    def may_read_values(self) -> dict[str, str]:
        return {"employee_id": self.employee_id, "visitor_id": self.visitor.id}

    @contextmanager
    def transaction(self, seconds: float | None = None) -> Iterator[None]:
        """A short transaction in which lock 2 knows who is asking, so that none stays open while a model is called. Each query
        in it is stopped after `seconds`. Inside an open transaction, as in the eval, it is only a part of that one."""
        with self.connection.transaction():
            self.connection.execute(
                "SELECT set_config('app.employee_id', %(employee_id)s, true),"
                " set_config('app.visitor_id', %(visitor_id)s, true)",
                self.may_read_values,
            )
            if seconds is not None:
                limit_queries(self.connection, seconds)
            yield


def identify(connection: psycopg.Connection, user_id: str, visitor_id: str) -> str | None:
    """Tell lock 2 who is asking and in whose sandbox, until this transaction ends. Returns the employee's id, or None
    for an unknown user."""
    row = connection.execute(
        "SELECT id, set_config('app.employee_id', id, true), set_config('app.visitor_id', %s, true)"
        " FROM employees WHERE auth_user_id = %s",
        (visitor_id, user_id),
    ).fetchone()
    return row[0] if row else None


@contextmanager
def asking_as(connection: psycopg.Connection, employee_id: str) -> Iterator[SignedInEmployee]:
    """For the eval alone, never for a request: set by hand what a sign-in would set, because most employees in the directory have
    none. In a new sandbox each time, where nothing was taken away yet."""
    visitor = Visitor(id=uuid4().hex, expires_at=datetime.now(UTC) + timedelta(hours=1))
    connection.execute("SET LOCAL ROLE company_search_app")
    connection.execute(
        "SELECT set_config('app.employee_id', %s, true), set_config('app.visitor_id', %s, true)",
        (employee_id, visitor.id),
    )
    yield SignedInEmployee(employee_id, visitor, connection)
    connection.execute("RESET ROLE")


def remove_access(employee: SignedInEmployee, document_id: str) -> bool:
    """Take the document away from this employee. False if they can't read it."""
    return _take_away(employee, document_id, from_employee_id=employee.employee_id)


def delete_document(employee: SignedInEmployee, document_id: str) -> bool:
    """Take the document away from every employee. False if this one can't read it."""
    return _take_away(employee, document_id, from_employee_id=None)


def restore_access(employee: SignedInEmployee, document_id: str) -> bool:
    """Undo `remove_access`, never a deletion. False if the employee can't read the document afterwards."""
    asked = {"document_id": document_id, **employee.may_read_values}
    employee.connection.execute(
        "DELETE FROM sandbox_changes WHERE document_id = %(document_id)s AND employee_id = %(employee_id)s"
        " AND visitor_id = %(visitor_id)s",
        asked,
    )
    readable = employee.connection.execute(
        f"SELECT 1 FROM documents WHERE id = %(document_id)s AND {MAY_READ}", asked
    ).fetchone()
    return readable is not None


def taken_away(employee: SignedInEmployee) -> list[str]:
    """The documents whose access `restore_access` can give back to this employee: without those deleted for everyone."""
    rows = employee.connection.execute(
        """
        SELECT document_id FROM sandbox_changes AS removal
        WHERE visitor_id = %(visitor_id)s AND employee_id = %(employee_id)s AND NOT EXISTS (
            SELECT 1 FROM sandbox_changes
            WHERE visitor_id = removal.visitor_id AND document_id = removal.document_id AND employee_id IS NULL
        )
        ORDER BY document_id
        """,
        employee.may_read_values,
    )
    return [document_id for (document_id,) in rows]


def reads_a_note(employee: SignedInEmployee) -> bool:
    """Whether this employee may read any note of this visitor now, so that what a model is sent for them can hold text of it."""
    [(reads,)] = employee.connection.execute(
        f"SELECT EXISTS (SELECT 1 FROM documents WHERE visitor_id = %(visitor_id)s AND {MAY_READ})",
        employee.may_read_values,
    ).fetchall()
    return bool(reads)


def _take_away(employee: SignedInEmployee, document_id: str, from_employee_id: str | None) -> bool:
    # Every visitor's ended sandboxes: this is the only place the table grows, so no scheduled job is needed.
    employee.connection.execute("DELETE FROM sandbox_changes WHERE expires_at < now() - %s", (CLEAN_UP_DELAY,))
    # shortcut: no limit on changes per visitor, add one if this table nears the free database's size.
    added = employee.connection.execute(
        f"""
        INSERT INTO sandbox_changes (visitor_id, document_id, employee_id, expires_at)
        SELECT %(visitor_id)s, id, %(from_employee_id)s, %(expires_at)s
        FROM documents WHERE id = %(document_id)s AND {MAY_READ}
        ON CONFLICT DO NOTHING
        """,
        {
            "document_id": document_id,
            **employee.may_read_values,
            "from_employee_id": from_employee_id,
            "expires_at": employee.visitor.expires_at,
        },
    )
    return added.rowcount == 1


def require_lock_2(connection: psycopg.Connection) -> None:
    """Refuse a role that skips row level security, such as the owner: lock 2 would be off without any sign."""
    row = connection.execute(
        "SELECT row_security_active('documents') AND row_security_active('document_readers')"
        " AND row_security_active('sandbox_changes') AND row_security_active('audit_log')"
        " AND row_security_active('passages') AND row_security_active('conversation_questions')"
        " AND row_security_active('conversation_answers') AND row_security_active('starter_answers')"
    ).fetchone()
    if row != (True,):
        raise RuntimeError("Postgres row level security is off for this database user. Connect as company_search_app.")
