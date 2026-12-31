"""Adds a visitor's own note to their sandbox: a document like any other, for the readers they chose. Hides the counting, the title,
the split and the embedding, and that the note is saved whole or not at all."""

from datetime import datetime
from uuid import uuid4

import psycopg
from pydantic import BaseModel

from company_search import audit_log
from company_search.access import SignedInEmployee
from company_search.caps import count_note
from company_search.llm import Gateway
from company_search.passages import split_document
from company_search.sign_in import MemberRole

# About two pages. Usually five passages, at most a quarter of what the answering model is given whole.
MAX_NOTE_LENGTH = 6000
MAX_TITLE_LENGTH = 80


class AddedNote(BaseModel):
    id: str
    title: str


def add_note(
    employee: SignedInEmployee,
    gateway: Gateway,
    request_id: str,
    text: str,
    readers: list[MemberRole],
    now: datetime,
) -> AddedNote:
    """The next search of its readers finds it. `employee` need not be one of them. A note that can't be saved stays counted."""
    with employee.transaction(gateway.seconds_left()):
        count_note(employee.connection, employee.visitor.id, now)
    note = AddedNote(id=uuid4().hex, title=_title(text))
    passages = split_document(text)
    vectors = gateway.embed_passages([(note.title, passage) for passage in passages])
    refused = None
    try:
        with employee.transaction(gateway.seconds_left()):
            # Here too, or a visitor who only adds notes would leave the ended ones of all others.
            employee.connection.execute("SELECT delete_ended_conversations(), delete_ended_notes()")
            employee.connection.execute(
                "SELECT add_note(%s, %s, %s, %s, %s, %s, %s::text[]::vector[])",
                (
                    note.id,
                    note.title,
                    text,
                    readers,
                    employee.visitor.expires_at,
                    passages,
                    [str(vector) for vector in vectors],
                ),
            )
            audit_log.record(employee, request_id, "add", [note.id], "done")
    except psycopg.IntegrityError as error:
        refused = type(error).__name__
    if refused:
        # The message of that error holds the whole row, and with it the note. Not raised above, because Starlette logs the error
        # before this one even after `from None`.
        raise RuntimeError(f"Postgres refused the note: {refused}")
    return note


def _title(text: str) -> str:
    # "My note", because visitors ask "What does my note say?", and search finds it by these words.
    title = " ".join(["My note:", *text.splitlines()[0].split()])
    return title if len(title) <= MAX_TITLE_LENGTH else title[: MAX_TITLE_LENGTH - 1].rstrip() + "…"
