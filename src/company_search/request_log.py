"""Puts the request ID on every log line, ours and the libraries', whichever server runs the app."""

import logging
from contextvars import ContextVar
from typing import Any
from uuid import uuid4

# "-" = logged outside a request.
_request_id: ContextVar[str] = ContextVar("request_id", default="-")


class RequestLogRecord(logging.LogRecord):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Read now: a line may be written out after its request is over.
        self.request_id = _request_id.get()

    def getMessage(self) -> str:
        return f"[{self.request_id}] {super().getMessage()}"


def start_request() -> str:
    """Give the current request a new ID, which its log lines carry from here on."""
    request_id = uuid4().hex
    _request_id.set(request_id)
    return request_id
