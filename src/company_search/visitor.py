"""Gives each visitor a random ID in a signed cookie. Hides making the cookie, checking it, and its end after 24 hours."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from fastapi import Request, Response

# With this prefix a browser takes the cookie only over https and only from this exact host.
COOKIE = "__Host-visitor"
LIFETIME = timedelta(hours=24)
# What HS256 needs to be safe (RFC 7518).
MIN_SECRET_BYTES = 32


@dataclass(frozen=True)
class Visitor:
    """Whose sandbox a request uses. Says nothing about which employee is asking."""

    id: str
    expires_at: datetime


class VisitorCookie:
    def __init__(self, secret: str, clock: Callable[[], datetime]) -> None:
        if len(secret.encode()) < MIN_SECRET_BYTES:
            raise ValueError(f"The cookie secret must be at least {MIN_SECRET_BYTES} bytes.")
        self._secret = secret
        self._clock = clock

    def read(self, request: Request) -> Visitor | None:
        """None when there is no cookie, it is not one of ours, or its 24 hours are over."""
        try:
            content = jwt.decode(request.cookies.get(COOKIE, ""), self._secret, algorithms=["HS256"])
        except jwt.InvalidTokenError:
            return None
        visitor = Visitor(content["visitor_id"], datetime.fromtimestamp(content["expires_at"], UTC))
        return visitor if self._clock() < visitor.expires_at else None

    def new_visitor(self) -> Visitor:
        return Visitor(uuid4().hex, self._clock() + LIFETIME)

    def give(self, response: Response, visitor: Visitor) -> None:
        # Not JWT's own `exp`: PyJWT would check it against the real clock, not ours.
        content = {"visitor_id": visitor.id, "expires_at": int(visitor.expires_at.timestamp())}
        response.set_cookie(
            COOKIE,
            jwt.encode(content, self._secret, algorithm="HS256"),
            max_age=int(LIFETIME.total_seconds()),
            secure=True,
            httponly=True,
            samesite="strict",
        )
