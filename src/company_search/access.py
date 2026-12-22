"""Decides who may read what, and lets a visitor take that away in their own sandbox. Lock 1 is `MAY_READ`; lock 2 is
Postgres, which needs `identify` in each transaction."""

from dataclasses import dataclass

import psycopg

from company_search.visitor import Visitor

# The one access rule (P1): a condition for any query on `documents`, whether it opens one or searches them all.
# The query must be given `employee_id` and `visitor_id`; without them psycopg refuses to run it.
MAY_READ = """(
    EXISTS (SELECT 1 FROM document_readers WHERE document_id = documents.id AND employee_id = %(employee_id)s)
    AND NOT EXISTS (
        SELECT 1 FROM sandbox_changes
        WHERE document_id = documents.id AND visitor_id = %(visitor_id)s
            AND (employee_id IS NULL OR employee_id = %(employee_id)s)
    )
)"""


@dataclass(frozen=True)
class SignedInEmployee:
    """Who is asking, in whose sandbox, and a transaction in which lock 2 knows both."""

    employee_id: str
    visitor: Visitor
    connection: psycopg.Connection


def identify(connection: psycopg.Connection, user_id: str, visitor_id: str) -> str | None:
    """Tell lock 2 who is asking and in whose sandbox, until this transaction ends. Returns the employee's id, or None
    for an unknown user."""
    row = connection.execute(
        "SELECT id, set_config('app.employee_id', id, true), set_config('app.visitor_id', %s, true)"
        " FROM employees WHERE auth_user_id = %s",
        (visitor_id, user_id),
    ).fetchone()
    return row[0] if row else None


def remove_access(employee: SignedInEmployee, document_id: str) -> bool:
    """Take the document away from this employee. False if they can't read it."""
    return _take_away(employee, document_id, from_employee_id=employee.employee_id)


def delete_document(employee: SignedInEmployee, document_id: str) -> bool:
    """Take the document away from every employee. False if this one can't read it."""
    return _take_away(employee, document_id, from_employee_id=None)


def restore_access(employee: SignedInEmployee, document_id: str) -> bool:
    """Undo `remove_access`, never a deletion. False if the employee can't read the document afterwards."""
    asked = {"document_id": document_id, "employee_id": employee.employee_id, "visitor_id": employee.visitor.id}
    employee.connection.execute(
        "DELETE FROM sandbox_changes WHERE document_id = %(document_id)s AND employee_id = %(employee_id)s"
        " AND visitor_id = %(visitor_id)s",
        asked,
    )
    readable = employee.connection.execute(
        f"SELECT 1 FROM documents WHERE id = %(document_id)s AND {MAY_READ}", asked
    ).fetchone()
    return readable is not None


def _take_away(employee: SignedInEmployee, document_id: str, from_employee_id: str | None) -> bool:
    # Every visitor's ended sandboxes: this is the only place the table grows, so no scheduled job is needed.
    employee.connection.execute("DELETE FROM sandbox_changes WHERE expires_at < now()")
    added = employee.connection.execute(
        f"""
        INSERT INTO sandbox_changes (visitor_id, document_id, employee_id, expires_at)
        SELECT %(visitor_id)s, id, %(from_employee_id)s, %(expires_at)s
        FROM documents WHERE id = %(document_id)s AND {MAY_READ}
        ON CONFLICT DO NOTHING
        """,
        {
            "document_id": document_id,
            "employee_id": employee.employee_id,
            "visitor_id": employee.visitor.id,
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
    ).fetchone()
    if row != (True,):
        raise RuntimeError("Postgres row level security is off for this database user. Connect as company_search_app.")
