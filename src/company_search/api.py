"""The HTTP API: works out who is asking, then answers only from what they may read."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import class_row
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from company_search.access import MAY_READ, identify_employee, require_lock_2
from company_search.benchmark import Source
from company_search.identity import SignInUnavailableError, TokenRefusedError, TokenVerifier

NOT_STORED = {"Cache-Control": "private, no-store"}


class OpenedDocument(BaseModel):
    """What a reader sees of a document. How it was picked for the dataset stays out."""

    id: str
    source: Source
    title: str
    content: str


@dataclass(frozen=True)
class SignedInEmployee:
    """Who is asking, and a transaction in which lock 2 knows it."""

    employee_id: str
    connection: psycopg.Connection


def create_app(database_url: str, auth_base_url: str) -> FastAPI:
    """`database_url` must log in as the limited role; the app refuses to start otherwise."""
    with psycopg.connect(database_url) as connection:
        require_lock_2(connection)
    tokens = TokenVerifier(auth_base_url)

    def signed_in_employee(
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
        except SignInUnavailableError as error:
            raise HTTPException(503, "Sign-in is unavailable. Try again.") from error
        with psycopg.connect(database_url) as connection:
            employee_id = identify_employee(connection, user_id)
            if employee_id is None:
                raise refused
            yield SignedInEmployee(employee_id, connection)

    app = FastAPI(
        # No automatic docs pages: fewer public endpoints to protect.
        openapi_url=None,
        # A redirect would skip the one error format.
        redirect_slashes=False,
        dependencies=[Depends(_not_stored)],
    )
    app.exception_handler(StarletteHTTPException)(_http_error)
    app.exception_handler(RequestValidationError)(_invalid_request)
    app.exception_handler(Exception)(_unexpected_error)

    @app.get("/documents/{document_id}")
    def open_document(
        document_id: Annotated[str, Path(pattern=r"^\w+$")],
        # "function": the transaction ends before the reply is sent, not after.
        employee: Annotated[SignedInEmployee, Depends(signed_in_employee, scope="function")],
    ) -> OpenedDocument:
        with employee.connection.cursor(row_factory=class_row(OpenedDocument)) as cursor:
            document = cursor.execute(
                f"SELECT id, source, title, content FROM documents WHERE id = %(document_id)s AND {MAY_READ}",
                {"document_id": document_id, "employee_id": employee.employee_id},
            ).fetchone()
        if document is None:
            raise HTTPException(404, "Document not found.")
        return document

    return app


def _not_stored(response: Response) -> None:
    response.headers.update(NOT_STORED)


def _error(status: int, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status, {**(headers or {}), **NOT_STORED})


def _http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
    return _error(error.status_code, error.detail, error.headers)


def _invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    return _error(400, "; ".join(f"{problem['loc'][-1]}: {problem['msg']}" for problem in error.errors()))


def _unexpected_error(_: Request, error: Exception) -> JSONResponse:
    """The server still logs the error itself: Starlette raises it again after this reply."""
    return _error(500, "Something went wrong.")
