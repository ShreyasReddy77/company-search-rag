"""The audit log: one entry for every document that was opened, removed, restored or deleted, also when it was not found, for every
question, also when it got no answer, and for every note that was added. A note that was refused has none."""

from datetime import datetime
from typing import Literal

from psycopg.rows import class_row
from pydantic import BaseModel

from company_search.access import SignedInEmployee

LISTED_ENTRIES = 100

Action = Literal["open", "remove", "restore", "delete", "ask", "add"]
# not_found: a hidden document and a missing one alike, and a question without a readable answer.
# no_answer: a question that was refused, stopped or failed. Someone else's conversation and a missing one alike.
AuditOutcome = Literal["done", "not_found", "no_answer"]


class AuditEntry(BaseModel):
    at: datetime
    request_id: str
    employee_id: str
    employee_name: str
    action: Action
    document_ids: list[str]
    outcome: AuditOutcome


def record(
    employee: SignedInEmployee, request_id: str, action: Action, document_ids: list[str], outcome: AuditOutcome
) -> None:
    """For a question, `document_ids` are those its answer could come from, and none without an answer."""
    # shortcut: old entries are never removed, add a clean-up if the table nears the free database's size.
    employee.connection.execute(
        "INSERT INTO audit_log (request_id, employee_id, visitor_id, action, document_ids, outcome)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (request_id, employee.employee_id, employee.visitor.id, action, document_ids, outcome),
    )


def newest_entries(employee: SignedInEmployee) -> list[AuditEntry]:
    """What was done in this visitor's sandbox, as any employee, newest first."""
    with employee.connection.cursor(row_factory=class_row(AuditEntry)) as cursor:
        return cursor.execute(
            "SELECT at, request_id, employee_id, name AS employee_name, action, document_ids, outcome"
            " FROM audit_log JOIN employees ON employees.id = employee_id"
            " WHERE visitor_id = %s ORDER BY audit_log.id DESC LIMIT %s",
            (employee.visitor.id, LISTED_ENTRIES),
        ).fetchall()
