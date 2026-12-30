"""Saves what an employee asked and was answered, and reads it back, the starter answers too. Hides the three tables, and that an
old answer is only there while the employee may read every document it could come from."""

from typing import Literal

from psycopg.rows import class_row
from pydantic import BaseModel

from company_search import access
from company_search.access import SignedInEmployee
from company_search.answer import FIXED_REPLY, Answer
from company_search.benchmark import Source

# The dataset has no notes, so the benchmark's own list stays without them.
ShownSource = Source | Literal["note"]


class Citation(BaseModel):
    # As it stands in the text, without the brackets.
    name: str
    document_id: str
    title: str
    source: ShownSource


class AnsweredQuestion(BaseModel):
    """What the employee sees. A hidden answer looks exactly like one that was never found."""

    question: str
    outcome: Literal["answered", "not_found"]
    text: str
    citations: list[Citation]


class SavedQuestion(AnsweredQuestion):
    # Never shown: cited or not, all that the answer could come from. Empty for a hidden answer.
    used_document_ids: list[str]


class GivenDocument(Citation):
    """One that the answering model was given, cited or not."""

    # The place of its best passage in the keyword search and in the vector search. None: not found by that one.
    by_words: int | None
    by_meaning: int | None


class HeldBackDocument(BaseModel):
    """One that the same search finds without access rules and this employee may not read. Without its ID, so nothing can be
    opened with it."""

    title: str
    source: Source


class Behind(BaseModel):
    """What the demo-only panel "Behind the answer" shows."""

    given: list[GivenDocument]
    # None when nobody saved it in advance, as for every question of a visitor's own.
    held_back: list[HeldBackDocument] | None


class ShownStarterAnswer(AnsweredQuestion):
    # Whether it is the one that was saved for after a removal.
    after_removal: bool
    behind: Behind


def read_conversation(
    employee: SignedInEmployee, conversation_id: str, question_id: int | None = None
) -> list[SavedQuestion]:
    """Its questions, oldest first, or only the one asked for. Empty when this employee has no such conversation in this sandbox."""
    with employee.connection.cursor(row_factory=class_row(SavedQuestion)) as cursor:
        return cursor.execute(
            f"""
            SELECT
                {_shown_answer()},
                coalesce(used_document_ids, '{{}}') AS used_document_ids
            FROM conversation_questions
            LEFT JOIN conversation_answers
                ON question_id = conversation_questions.id AND {_all_readable("used_document_ids")}
            WHERE conversation_id = %(conversation_id)s
                AND conversation_questions.employee_id = %(employee_id)s
                AND conversation_questions.visitor_id = %(visitor_id)s
                AND conversation_questions.id = coalesce(%(question_id)s, conversation_questions.id)
            ORDER BY conversation_questions.id
            """,
            {
                "conversation_id": conversation_id,
                "question_id": question_id,
                "fixed_reply": FIXED_REPLY,
                **employee.may_read_values,
            },
        ).fetchall()


def read_starter_answer(employee: SignedInEmployee, question_id: str) -> ShownStarterAnswer | None:
    """The answer that was saved in advance for what this employee may read now. None if there is none for that."""
    # At most one row fits: the document that was taken away is one that the first answer used.
    with employee.connection.cursor(row_factory=class_row(ShownStarterAnswer)) as cursor:
        return cursor.execute(
            f"""
            SELECT
                {_shown_answer()},
                removed_document_ids <> '{{}}' AS after_removal,
                json_build_object(
                    'given', {_given_documents("used_document_ids", "by_words", "by_meaning")}, 'held_back', held_back
                ) AS behind
            FROM starter_answers
            WHERE question_id = %(question_id)s AND employee_id = %(employee_id)s
                AND {_all_readable("used_document_ids")}
                AND NOT EXISTS (
                    SELECT 1 FROM documents WHERE documents.id = ANY (removed_document_ids) AND {access.MAY_READ}
                )
            """,
            {"question_id": question_id, "fixed_reply": FIXED_REPLY, **employee.may_read_values},
        ).fetchone()


def add_question(
    employee: SignedInEmployee, conversation_id: str, question: str, new_answer: Answer, earlier: list[SavedQuestion]
) -> SavedQuestion:
    """Save a question with its answer, and return it as it may be shown now: access may have been removed since the search.
    `earlier`: what the model was shown of the conversation."""
    # Every visitor's ended conversations and notes: the tables grow only here and with a new note, so no scheduled job is needed.
    employee.connection.execute("SELECT delete_ended_conversations(), delete_ended_notes()")
    [(question_id,)] = employee.connection.execute(
        "INSERT INTO conversation_questions (conversation_id, employee_id, visitor_id, question, expires_at)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (conversation_id, employee.employee_id, employee.visitor.id, question, employee.visitor.expires_at),
    ).fetchall()
    if new_answer.outcome == "answered":
        # The documents that were given come first, so a document's place here is its D number. Then those of the earlier answers,
        # or "say that again" would carry a fact into an answer that no longer knows where it is from.
        used = [passage.document_id for passage in new_answer.passages]
        used += [document_id for one in earlier for document_id in one.used_document_ids]
        used = list(dict.fromkeys(used))
        employee.connection.execute(
            f"""
            INSERT INTO conversation_answers (question_id, text, used_document_ids, cited_numbers)
            SELECT %(question_id)s, %(text)s, %(used)s::text[], %(cited_numbers)s::integer[]
            WHERE {_all_readable("%(used)s::text[]")}
            """,
            {
                "question_id": question_id,
                "text": new_answer.text,
                "used": used,
                "cited_numbers": [used.index(document_id) + 1 for document_id in new_answer.cited_document_ids],
                **employee.may_read_values,
            },
        )
    [saved] = read_conversation(employee, conversation_id, question_id)
    return saved


def given_documents(employee: SignedInEmployee, new_answer: Answer) -> list[GivenDocument]:
    """What the model was given for this answer, also when it found nothing, as it may be shown now."""
    # All passages of a document have the same places.
    given = {passage.document_id: passage for passage in new_answer.passages}
    [(documents,)] = employee.connection.execute(
        f"SELECT {_given_documents('%(ids)s::text[]', '%(by_words)s::integer[]', '%(by_meaning)s::integer[]')}",
        {
            "ids": list(given),
            "by_words": [passage.by_words for passage in given.values()],
            "by_meaning": [passage.by_meaning for passage in given.values()],
            **employee.may_read_values,
        },
    ).fetchall()
    return [GivenDocument.model_validate(document) for document in documents]


def _shown_answer() -> str:
    """The columns of an `AnsweredQuestion`. No text means that nothing was found."""
    return f"""question,
        CASE WHEN text IS NULL THEN 'not_found' ELSE 'answered' END AS outcome,
        coalesce(text, %(fixed_reply)s) AS text,
        ARRAY(
            SELECT json_build_object(
                'name', 'D' || number, 'document_id', documents.id, 'title', title, 'source', source
            )
            FROM unnest(cited_numbers) WITH ORDINALITY AS cited (number, place)
            JOIN documents ON documents.id = used_document_ids[number]
            WHERE {access.MAY_READ}
            ORDER BY place
        ) AS citations"""


def _given_documents(document_ids: str, by_words: str, by_meaning: str) -> str:
    """A list of `GivenDocument`, without those that this employee may not read now. The three lists belong together, place by place."""
    return f"""ARRAY(
            SELECT json_build_object(
                'name', 'D' || place, 'document_id', documents.id, 'title', title, 'source', source,
                'by_words', given.by_words, 'by_meaning', given.by_meaning
            )
            FROM unnest({document_ids}, {by_words}, {by_meaning})
                WITH ORDINALITY AS given (id, by_words, by_meaning, place)
            JOIN documents ON documents.id = given.id
            WHERE {access.MAY_READ}
            ORDER BY place
        )"""


def _all_readable(document_ids: str) -> str:
    """A condition: this employee may read every one of these documents now. One that is gone can't be read."""
    return f"""NOT EXISTS (
        SELECT 1 FROM unnest({document_ids}) AS used (id)
        WHERE NOT EXISTS (SELECT 1 FROM documents WHERE documents.id = used.id AND {access.MAY_READ})
    )"""
