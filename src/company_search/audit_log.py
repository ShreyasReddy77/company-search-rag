"""The audit log: one entry for every document opened, removed, restored or deleted, and for every refusal."""

from datetime import datetime
from typing import Literal

from psycopg.rows import class_row
from pydantic import BaseModel

from company_search.access import SignedInEmployee

LISTED_ENTRIES = 100

Action = Literal["open", "remove", "restore", "delete"]


class AuditEntry(BaseModel):
    at: datetime
    request_id: str
    employee_id: str
    action: Action
    document_ids: list[str]
    outcome: Literal["done", "not_found"]


def record(employee: SignedInEmployee, request_id: str, action: Action, document_id: str, *, found: bool) -> None:
    """`found` is false for a hidden document and a missing one alike: lock 2 hides the difference from us too."""
    # shortcut: old entries are never removed, add a clean-up if the table nears the free database's size.
    employee.connection.execute(
        "INSERT INTO audit_log (request_id, employee_id, visitor_id, action, document_ids, outcome)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (
            request_id,
            employee.employee_id,
            employee.visitor.id,
            action,
            [document_id],
            "done" if found else "not_found",
        ),
    )


def newest_entries(employee: SignedInEmployee) -> list[AuditEntry]:
    """What was done in this visitor's sandbox, as any employee, newest first."""
    with employee.connection.cursor(row_factory=class_row(AuditEntry)) as cursor:
        return cursor.execute(
            "SELECT at, request_id, employee_id, action, document_ids, outcome FROM audit_log"
            " WHERE visitor_id = %s ORDER BY id DESC LIMIT %s",
            (employee.visitor.id, LISTED_ENTRIES),
        ).fetchall()
