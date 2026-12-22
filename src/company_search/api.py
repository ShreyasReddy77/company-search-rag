"""The HTTP API: works out who is asking, then answers only from what they may read."""

import logging
from collections.abc import Awaitable, Callable, Iterator, Mapping
from datetime import UTC, datetime
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import class_row
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from company_search import access, audit_log
from company_search.access import SignedInEmployee, identify, require_lock_2
from company_search.audit_log import Action, AuditEntry
from company_search.benchmark import Source
from company_search.identity import SignInUnavailableError, TokenRefusedError, TokenVerifier
from company_search.request_log import RequestLogRecord, start_request
from company_search.sign_in import CastMember, MemberRole, SignIn, TooManyAttemptsError, WrongPasswordError
from company_search.visitor import VisitorCookie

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

MAX_LOGIN_LENGTH = 200
# Neon Auth's limit was over after 9 seconds when we tried it (docs/RESEARCH.md).
SIGN_IN_RETRY_SECONDS = 10

DocumentId = Annotated[str, Path(pattern=r"^\w+$", max_length=MAX_DOCUMENT_ID_LENGTH)]


class OpenedDocument(BaseModel):
    """What a reader sees of a document. How it was picked for the dataset stays out."""

    id: str
    source: Source
    title: str
    content: str


class Login(BaseModel):
    email: str = Field(max_length=MAX_LOGIN_LENGTH)
    password: str = Field(max_length=MAX_LOGIN_LENGTH)


class SignedIn(BaseModel):
    token: str


def _real_clock() -> datetime:
    return datetime.now(UTC)


def create_app(
    database_url: str,
    auth_base_url: str,
    cookie_secret: str,
    sign_in_secret: str,
    clock: Callable[[], datetime] = _real_clock,
) -> FastAPI:
    """`database_url` must log in as the limited role; the app refuses to start otherwise."""
    with psycopg.connect(database_url) as connection:
        require_lock_2(connection)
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
        with psycopg.connect(database_url) as connection:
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
                429, "Too many sign-ins. Try again later.", {"Retry-After": str(error.retry_after_seconds)}
            ) from error

    @app.get("/cast")
    def list_cast() -> list[CastMember]:
        return sign_in.cast()

    @app.post("/sign-in", dependencies=[Depends(count_attempt)])
    def sign_in_with_password(login: Login) -> SignedIn:
        try:
            return SignedIn(token=sign_in.with_password(login.email, login.password))
        except WrongPasswordError as error:
            raise HTTPException(401, "Wrong email or password.") from error

    @app.post("/sign-in/{role}", dependencies=[Depends(count_attempt)])
    def sign_in_with_one_click(role: MemberRole) -> SignedIn:
        return SignedIn(token=sign_in.with_one_click(role))

    def finish(request: Request, employee: SignedInEmployee, action: Action, document_id: str, *, found: bool) -> None:
        """Save the change with its audit entry, then refuse what was not found."""
        audit_log.record(employee, request.state.request_id, action, document_id, found=found)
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

    @app.get("/audit-log")
    def list_audit_log(employee: Employee) -> list[AuditEntry]:
        return audit_log.newest_entries(employee)

    return app


def _not_stored(response: Response) -> None:
    response.headers.update(NOT_STORED)


def _error(status: int, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status, {**(headers or {}), **NOT_STORED})


def _http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
    return _error(error.status_code, error.detail, error.headers)


def _sign_in_unavailable(_: Request, __: SignInUnavailableError) -> JSONResponse:
    return _error(503, "Sign-in is unavailable. Try again.", {"Retry-After": str(SIGN_IN_RETRY_SECONDS)})


def _invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    return _error(400, "; ".join(f"{problem['loc'][-1]}: {problem['msg']}" for problem in error.errors()))
