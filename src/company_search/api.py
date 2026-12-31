"""The HTTP API: works out who is asking, then answers only from what they may read."""

import logging
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import IsolationLevel
from psycopg.errors import QueryCanceled
from psycopg.rows import class_row
from pydantic import BaseModel, Field, StringConstraints
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

from company_search import access, audit_log
from company_search.access import SignedInEmployee, identify, require_lock_2
from company_search.answer import ANSWER_LIMIT_SECONDS, Earlier, answer, require_money
from company_search.audit_log import Action, AuditEntry, AuditOutcome
from company_search.caps import CapReachedError, count_answer, seconds_until_tomorrow
from company_search.conversations import (
    AnsweredQuestion,
    Behind,
    ShownSource,
    ShownStarterAnswer,
    add_question,
    given_documents,
    read_conversation,
    read_starter_answer,
)
from company_search.database import START_SECONDS, connect, limit_queries
from company_search.identity import SignInUnavailableError, TokenRefusedError, TokenVerifier
from company_search.llm import (
    SAVING_SECONDS,
    AnswerStoppedError,
    Gateway,
    LimitReachedError,
    ModelUnavailableError,
    MoneyHeldError,
    PotEmptyError,
)
from company_search.request_log import RequestLogRecord, start_request
from company_search.search import WARM_UP_SECONDS, warm_up
from company_search.sign_in import CastMember, MemberRole, SignIn, TooManyAttemptsError, WrongPasswordError
from company_search.visitor import Visitor, VisitorCookie
from company_search.visitor_documents import MAX_NOTE_LENGTH, AddedNote, add_note

log = logging.getLogger(__name__)

NOT_STORED = {"Cache-Control": "private, no-store"}
# The API serves only JSON, so a browser that shows a reply as a page may load nothing and run nothing.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000",
    "X-Content-Type-Options": "nosniff",
}
# The longest in the dataset is 37 (`SELECT max(length(id)) FROM documents`). A refused ID is saved in the audit log, so it can't be any length.
MAX_DOCUMENT_ID_LENGTH = 100

CONVERSATION_NOT_FOUND = "Conversation not found."

MAX_LOGIN_LENGTH = 200
# Neon Auth's limit was over after 9 seconds when we tried it (docs/RESEARCH.md).
SIGN_IN_RETRY_SECONDS = 10

# The longest practice question has 412.
MAX_QUESTION_LENGTH = 500
# About when a busy model or database is worth another try.
RETRY_SECONDS = 10
# For connecting (3 of them at most for one address), and for each query of the transaction that finds out who asks. The free
# database wakes up in about 2 seconds.
LOOK_UP_SECONDS = 5

# How Postgres starts the code of an error when the connection breaks, and when it stops a query or itself. Without any code
# there is no connection at all.
DATABASE_GONE = ("08", "57")

DocumentId = Annotated[str, Path(pattern=r"^\w+$", max_length=MAX_DOCUMENT_ID_LENGTH)]
# The benchmark writes both in the same way.
StarterQuestionId = DocumentId
# `uuid4().hex`
CONVERSATION_ID = r"^[0-9a-f]{32}$"
# Postgres can't keep a NUL.
NO_NUL = r"^[^\x00]*$"
# And more than spaces, control characters and what no font shows, such as a zero-width space. As in own-note.tsx.
SOMETHING_TO_SEE = r"^[^\x00]*[^\s\p{Cc}\p{DI}][^\x00]*$"


class OpenedDocument(BaseModel):
    """What a reader sees of a document. How it was picked for the dataset stays out."""

    id: str
    source: ShownSource
    title: str
    content: str


class ReadableDocuments(BaseModel):
    count: int
    # The IDs of those that this visitor took away from this employee and can give back.
    taken_away: list[str]


class Login(BaseModel):
    email: str = Field(max_length=MAX_LOGIN_LENGTH)
    password: str = Field(max_length=MAX_LOGIN_LENGTH)


class SignedIn(BaseModel):
    token: str


class Question(BaseModel):
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH, pattern=NO_NUL),
    ]
    # None starts a conversation.
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID)
    # Saved in its conversation, but searched and answered without what was asked there before.
    stands_alone: bool = False


class Note(BaseModel):
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NOTE_LENGTH, pattern=SOMETHING_TO_SEE),
    ]
    readers: set[MemberRole] = Field(min_length=1)


class AskReply(AnsweredQuestion):
    conversation_id: str
    behind: Behind


class Conversation(BaseModel):
    conversation_id: str
    questions: Sequence[AnsweredQuestion]


def _real_clock() -> datetime:
    return datetime.now(UTC)


def create_app(
    database_url: str,
    auth_base_url: str,
    cookie_secret: str,
    sign_in_secret: str,
    gateway: Gateway,
    clock: Callable[[], datetime] = _real_clock,
) -> FastAPI:
    """`database_url` must log in as the limited role, and `gateway` as its own; the app refuses to start otherwise."""
    with connect(database_url, START_SECONDS) as connection:
        require_lock_2(connection)
    gateway.require_limited_role()
    tokens = TokenVerifier(auth_base_url)
    cookie = VisitorCookie(cookie_secret, clock)
    sign_in = SignIn(database_url, auth_base_url, sign_in_secret, clock)
    logging.setLogRecordFactory(RequestLogRecord)

    def signed_in_employee(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    ) -> Iterator[SignedInEmployee]:
        # Every refusal is the same, unknown users included, so nobody learns which accounts exist.
        refused = HTTPException(401, "Sign in again.", {"WWW-Authenticate": "Bearer"})
        if credentials is None:
            raise refused
        try:
            user_id = tokens.user_id(credentials.credentials)
        except TokenRefusedError as error:
            raise refused from error
        with connect(database_url, LOOK_UP_SECONDS) as connection:
            limit_queries(connection, LOOK_UP_SECONDS)
            employee_id = identify(connection, user_id, request.state.visitor.id)
            if employee_id is None:
                raise refused
            yield SignedInEmployee(employee_id, request.state.visitor, connection)

    # "function": the transaction ends before the reply is sent, not after.
    Employee = Annotated[SignedInEmployee, Depends(signed_in_employee, scope="function")]

    app = FastAPI(
        # No automatic docs pages: fewer public endpoints to protect.
        openapi_url=None,
        # A redirect would skip the one error format.
        redirect_slashes=False,
        dependencies=[Depends(_not_stored)],
    )
    app.exception_handler(StarletteHTTPException)(_http_error)
    app.exception_handler(RequestValidationError)(_invalid_request)
    app.exception_handler(SignInUnavailableError)(_sign_in_unavailable)
    app.exception_handler(psycopg.OperationalError)(
        lambda request, error: _http_error(request, _database_failed(error))
    )

    @app.middleware("http")
    async def with_request_id_and_visitor(
        request: Request, answer: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = start_request()
        returning_visitor = cookie.read(request)
        request.state.visitor = returning_visitor or cookie.new_visitor()
        try:
            response = await answer(request)
        except Exception:
            # Caught here, not in an exception handler: the server would log it again, outside our reply and its cookie.
            log.exception("The request failed.")
            response = _error(500, "Something went wrong.")
        response.headers.update(SECURITY_HEADERS)
        # Runs after the reply is sent, but the request ends only after it, which is what Vercel waits for.
        response.background = BackgroundTask(gateway.finish_traces)
        if returning_visitor is None:
            cookie.give(response, request.state.visitor)
        return response

    def count_attempt(request: Request) -> None:
        # Vercel overwrites this header, so a visitor can't choose it. Without Vercel in front it proves nothing.
        ip_address = request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")
        try:
            sign_in.count_attempt(ip_address)
        except TooManyAttemptsError as error:
            raise HTTPException(
                429,
                # The page signs in by itself, so its visitor may never have done so.
                "Too many requests from your network. Try again in 10 minutes.",
                {"Retry-After": str(error.retry_after_seconds)},
            ) from error

    def warm_up_search(token: str, visitor: Visitor) -> None:
        """Runs after the sign-in's reply is sent."""
        try:
            with connect(database_url, WARM_UP_SECONDS) as connection:
                limit_queries(connection, WARM_UP_SECONDS)
                if employee_id := identify(connection, tokens.user_id(token), visitor.id):
                    warm_up(SignedInEmployee(employee_id, visitor, connection))
        except Exception:
            # Every error: the visitor is signed in, and only their first question is slower.
            log.warning("The warm-up failed.", exc_info=True)

    @app.get("/cast")
    def list_cast() -> list[CastMember]:
        return sign_in.cast()

    @app.post("/sign-in", dependencies=[Depends(count_attempt)])
    def sign_in_with_password(login: Login, request: Request, after_reply: BackgroundTasks) -> SignedIn:
        try:
            token = sign_in.with_password(login.email, login.password)
        except WrongPasswordError as error:
            raise HTTPException(401, "Wrong email or password.") from error
        after_reply.add_task(warm_up_search, token, request.state.visitor)
        return SignedIn(token=token)

    @app.post("/sign-in/{role}", dependencies=[Depends(count_attempt)])
    def sign_in_with_one_click(role: MemberRole, request: Request, after_reply: BackgroundTasks) -> SignedIn:
        token = sign_in.with_one_click(role)
        after_reply.add_task(warm_up_search, token, request.state.visitor)
        return SignedIn(token=token)

    def finish(request: Request, employee: SignedInEmployee, action: Action, document_id: str, *, found: bool) -> None:
        """Save the change with its audit entry, then refuse what was not found."""
        outcome: AuditOutcome = "done" if found else "not_found"
        audit_log.record(employee, request.state.request_id, action, [document_id], outcome)
        # Now, because the refusal below undoes whatever is not saved yet.
        employee.connection.commit()
        if not found:
            raise HTTPException(404, "Document not found.")

    @app.get("/documents/{document_id}")
    def open_document(request: Request, document_id: DocumentId, employee: Employee) -> OpenedDocument | None:
        with employee.connection.cursor(row_factory=class_row(OpenedDocument)) as cursor:
            document = cursor.execute(
                f"SELECT id, source, title, content FROM documents WHERE id = %(document_id)s AND {access.MAY_READ}",
                {"document_id": document_id, **employee.may_read_values},
            ).fetchone()
        finish(request, employee, "open", document_id, found=document is not None)
        # Never None here: `finish` has refused it.
        return document

    @app.delete("/documents/{document_id}", status_code=204)
    def delete_document(request: Request, document_id: DocumentId, employee: Employee) -> None:
        finish(request, employee, "delete", document_id, found=access.delete_document(employee, document_id))

    @app.delete("/documents/{document_id}/access", status_code=204)
    def remove_access(request: Request, document_id: DocumentId, employee: Employee) -> None:
        finish(request, employee, "remove", document_id, found=access.remove_access(employee, document_id))

    @app.put("/documents/{document_id}/access", status_code=204)
    def restore_access(request: Request, document_id: DocumentId, employee: Employee) -> None:
        finish(request, employee, "restore", document_id, found=access.restore_access(employee, document_id))

    @app.post("/ask")
    def ask(request: Request, asked: Question, employee: Employee) -> AskReply:
        request_id = request.state.request_id
        conversation_id = asked.conversation_id or uuid4().hex
        # Its clock starts here, and each step below gets only the seconds that are left.
        in_time = gateway.for_one_answer(ANSWER_LIMIT_SECONDS)
        # From here on every look at the database is a transaction of its own: none may be open while a model is called.
        employee.connection.commit()
        try:
            with employee.transaction(in_time.seconds_left()):
                earlier = read_conversation(employee, conversation_id)
            if asked.stands_alone or earlier:
                # For everyone: a suggested question holds the note's title, and what comes after it can repeat that or an
                # earlier answer from the note, also when this employee may not read the note, or not any more.
                in_time.end_replies(employee.visitor.expires_at)
            if asked.conversation_id and not earlier:
                raise HTTPException(404, CONVERSATION_NOT_FOUND)
            followed = [] if asked.stands_alone else earlier
            shown = [Earlier(one.question, one.text if one.outcome == "answered" else None) for one in followed]
            require_money(in_time, asked.question, shown)
            with employee.transaction(in_time.seconds_left()):
                count_answer(employee.connection, employee.visitor.id, clock())
            with _steady_reads(employee.connection):
                new_answer = answer(employee, in_time, asked.question, shown)
            if new_answer.outcome == "no_answer":
                # No `Retry-After`: the saved reply would come again.
                raise HTTPException(503, "The AI model gave no whole answer. Please ask in other words.")
            with employee.transaction(in_time.seconds_left(SAVING_SECONDS)):
                saved = add_question(employee, conversation_id, asked.question, new_answer, followed)
                outcome: AuditOutcome = "done" if saved.outcome == "answered" else "not_found"
                audit_log.record(employee, request_id, "ask", saved.used_document_ids, outcome)
                behind = Behind(given=given_documents(employee, new_answer), held_back=None)
            return AskReply(conversation_id=conversation_id, behind=behind, **dict(saved))
        except HTTPException as error:
            refusal = error
        except CapReachedError as error:
            refusal = HTTPException(429, str(error), _until_tomorrow(clock()))
        except (AnswerStoppedError, QueryCanceled, LimitReachedError, ModelUnavailableError) as error:
            # Its message never holds a question or a reply.
            log.warning("No answer: %s", error)
            refusal = _no_answer(error, clock())
        except psycopg.OperationalError as error:
            refusal = _database_failed(error)
        # After the transaction that was refused, which takes back what it had counted.
        # shortcut: no entry when this connection is broken or after an error that is not caught above, write it over a
        # connection of its own if the audit log must have every question.
        with employee.transaction(in_time.seconds_left(SAVING_SECONDS)):
            audit_log.record(employee, request_id, "ask", [], "no_answer")
        raise refusal

    @app.post("/notes", status_code=201)
    def add_own_note(request: Request, note: Note, employee: Employee) -> AddedNote:
        in_time = gateway.for_one_answer(ANSWER_LIMIT_SECONDS)
        # As for a question: no transaction may be open while the model is called.
        employee.connection.commit()
        try:
            return add_note(employee, in_time, request.state.request_id, note.text, sorted(note.readers), clock())
        except CapReachedError as error:
            raise HTTPException(429, str(error), _until_tomorrow(clock())) from error
        except LimitReachedError as error:
            log.warning("No note: %s", error)
            raise _no_answer(error, clock()) from error
        except (AnswerStoppedError, QueryCanceled, ModelUnavailableError) as error:
            # Its message never holds the note.
            log.warning("No note: %s", error)
            raise HTTPException(
                503, "The note could not be saved. Please try again.", {"Retry-After": str(RETRY_SECONDS)}
            ) from error

    @app.get("/conversations/{conversation_id}")
    def show_conversation(
        conversation_id: Annotated[str, Path(pattern=CONVERSATION_ID)], employee: Employee
    ) -> Conversation:
        questions = read_conversation(employee, conversation_id)
        if not questions:
            raise HTTPException(404, CONVERSATION_NOT_FOUND)
        return Conversation(conversation_id=conversation_id, questions=questions)

    @app.get("/starter-answers/{question_id}")
    def show_starter_answer(question_id: StarterQuestionId, employee: Employee) -> ShownStarterAnswer:
        """No audit entry: nobody asked, and each view of the page would add two."""
        saved = read_starter_answer(employee, question_id)
        if saved is None:
            raise HTTPException(404, "There is no saved answer for this now.")
        return saved

    @app.get("/readable-documents")
    def count_readable_documents(employee: Employee) -> ReadableDocuments:
        [(count,)] = employee.connection.execute(
            f"SELECT count(*) FROM documents WHERE {access.MAY_READ}", employee.may_read_values
        ).fetchall()
        return ReadableDocuments(count=count, taken_away=access.taken_away(employee))

    @app.get("/audit-log")
    def list_audit_log(employee: Employee) -> list[AuditEntry]:
        return audit_log.newest_entries(employee)

    return app


@contextmanager
def _steady_reads(connection: psycopg.Connection) -> Iterator[None]:
    """Each transaction in it sees the database as it was at its start. Otherwise a note could be taken away after the search has
    read its text for a model and before `reads_a_note` looks, and the saved reply would never end. For reading only: here Postgres
    refuses to count what another request has just counted."""
    connection.isolation_level = IsolationLevel.REPEATABLE_READ
    yield
    # Not after an error: the connection may be broken, and what is left to write then, one entry in the audit log, waits for nobody.
    connection.isolation_level = None


def _not_stored(response: Response) -> None:
    response.headers.update(NOT_STORED)


def _error(status: int, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status, {**(headers or {}), **NOT_STORED})


def _http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
    return _error(error.status_code, error.detail, error.headers)


def _until_tomorrow(now: datetime) -> dict[str, str]:
    return {"Retry-After": str(seconds_until_tomorrow(now))}


def _no_answer(
    error: AnswerStoppedError | QueryCanceled | LimitReachedError | ModelUnavailableError, now: datetime
) -> HTTPException:
    """With `Retry-After` the same question can be asked again, without it that does not help."""
    match error:
        case AnswerStoppedError() | QueryCanceled():
            return HTTPException(
                503, str(AnswerStoppedError(ANSWER_LIMIT_SECONDS)), {"Retry-After": str(RETRY_SECONDS)}
            )
        case PotEmptyError():
            return HTTPException(
                503, "The money for visitors' own questions is used up. No new questions can be answered."
            )
        case ModelUnavailableError() | MoneyHeldError():
            return HTTPException(
                503,
                "The AI model is busy or not working. Please ask again.",
                {"Retry-After": str(RETRY_SECONDS)},
            )
        case LimitReachedError():
            return HTTPException(503, "Search is used up for today. Please come back tomorrow.", _until_tomorrow(now))


def _sign_in_unavailable(_: Request, __: SignInUnavailableError) -> JSONResponse:
    return _error(503, "Sign-in is unavailable. Try again.", {"Retry-After": str(SIGN_IN_RETRY_SECONDS)})


def _database_failed(error: psycopg.OperationalError) -> HTTPException:
    """For a database that can't be reached, breaks off or is too slow. Raises any other error again: psycopg gives this type to
    a deadlock too, which would be our own mistake."""
    if error.sqlstate and error.sqlstate[:2] not in DATABASE_GONE:
        raise error
    log.warning("The database failed.", exc_info=error)
    return HTTPException(503, "The database is busy or not working.", {"Retry-After": str(RETRY_SECONDS)})


def _invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    # The name of the field. After it can come a place in a list, which alone tells nobody what was wrong.
    return _error(
        400,
        "; ".join(
            f"{[part for part in problem['loc'] if isinstance(part, str)][-1]}: {problem['msg']}"
            for problem in error.errors()
        ),
    )
