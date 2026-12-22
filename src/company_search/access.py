"""Decides who may read what. Lock 1 is `may_read`; lock 2 is Postgres, which needs `set_employee` in each transaction."""

import psycopg
from psycopg import sql


def may_read(employee_id: str) -> sql.Composed:
    """The one access rule (P1): a condition for any query on `documents`, whether it opens one or searches them all."""
    return sql.SQL(
        "EXISTS (SELECT 1 FROM document_readers WHERE document_id = documents.id AND employee_id = {})"
    ).format(employee_id)


def set_employee(connection: psycopg.Connection, user_id: str) -> str | None:
    """Tell lock 2 who is asking, until this transaction ends. Returns the employee's id, or None for an unknown user."""
    row = connection.execute(
        "SELECT id, set_config('app.employee_id', id, true) FROM employees WHERE auth_user_id = %s", (user_id,)
    ).fetchone()
    return row[0] if row else None


def require_lock_2(connection: psycopg.Connection) -> None:
    """Refuse a role that skips row level security, such as the owner: lock 2 would be off without any sign."""
    row = connection.execute(
        "SELECT row_security_active('documents') AND row_security_active('document_readers')"
    ).fetchone()
    if row != (True,):
        raise RuntimeError("Postgres row level security is off for this database user. Connect as company_search_app.")
