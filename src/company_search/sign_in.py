"""Signs a visitor in as a cast member and returns a Neon Auth token. Hides the cast's passwords, Neon Auth's own limit
(by reusing each member's current token), and how many attempts one IP address has made."""

import hashlib
import hmac
import json
import logging
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.client import HTTPException, HTTPResponse
from typing import Literal, cast, get_args
from urllib.request import Request, urlopen

import jwt
import psycopg
from pydantic import BaseModel

from company_search.access_rules import CastRole
from company_search.database import connect
from company_search.identity import SignInUnavailableError, origin_of

log = logging.getLogger(__name__)

MemberRole = Literal[CastRole, "contractor"]

MAX_ATTEMPTS_PER_IP = 30
ATTEMPT_WINDOW = timedelta(minutes=10)
# A token lives 15 minutes. One with less left than this is replaced, so nobody is handed one that is about to end.
MIN_TIME_LEFT = timedelta(minutes=5)
NEON_AUTH_TIMEOUT_SECONDS = 5
# For each connection. The free database wakes up in about 2 seconds.
CONNECT_SECONDS = 5
# Longer than the two Neon Auth calls of the request we wait for.
LOCK_TIMEOUT = "12s"


class WrongPasswordError(Exception):
    """No cast member has this email and password. Never says which of the two was wrong."""


class TooManyAttemptsError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__()
        self.retry_after_seconds = retry_after_seconds


class CastMember(BaseModel):
    role: MemberRole
    name: str
    title: str
    sign_in_address: str


def read_cast(connection: psycopg.Connection) -> list[CastMember]:
    rows = connection.execute("SELECT cast_role, name, title, email FROM employees WHERE cast_role IS NOT NULL")
    members = [
        # `.example` can never be registered. Whoever owns the directory's `.com` could ask Neon for a password reset.
        CastMember(role=role, name=name, title=title, sign_in_address=re.sub(r"\.com$", ".example", email))
        for role, name, title, email in rows
    ]
    return sorted(members, key=lambda member: get_args(MemberRole).index(member.role))


def cast_password(secret: str, email: str) -> str:
    """Worked out from the secret, so the site and the script that makes the accounts always agree."""
    return _keyed_hash(secret, f"password:{email}")


def ask_neon_auth(auth_base_url: str, path: str, body: dict[str, str]) -> HTTPResponse:
    """Raises urllib's `HTTPError` when Neon Auth refuses."""
    # Neon Auth refuses a sign-in without an Origin, and accepts its own.
    headers = {"Content-Type": "application/json", "Origin": origin_of(auth_base_url)}
    request = Request(f"{auth_base_url}{path}", json.dumps(body).encode(), headers)
    return cast(HTTPResponse, urlopen(request, timeout=NEON_AUTH_TIMEOUT_SECONDS))


class SignIn:
    def __init__(self, database_url: str, auth_base_url: str, secret: str, clock: Callable[[], datetime]) -> None:
        self._database_url = database_url
        self._auth_base_url = auth_base_url
        self._secret = secret
        self._clock = clock

    def cast(self) -> list[CastMember]:
        with connect(self._database_url, CONNECT_SECONDS) as connection:
            return read_cast(connection)

    def count_attempt(self, ip_address: str) -> None:
        """Raises `TooManyAttemptsError` once this address has used up its attempts."""
        with connect(self._database_url, CONNECT_SECONDS) as connection:
            # Each statement is its own transaction, so two requests never wait for each other in a circle.
            connection.autocommit = True
            connection.execute(
                "DELETE FROM sign_in_attempts WHERE ip_hash IN"
                " (SELECT ip_hash FROM sign_in_attempts WHERE window_ends_at <= now() FOR UPDATE SKIP LOCKED)"
            )
            row = connection.execute(
                "INSERT INTO sign_in_attempts AS saved VALUES (%s, 1, now() + %s)"
                " ON CONFLICT (ip_hash) DO UPDATE SET attempts = saved.attempts + 1"
                " RETURNING attempts, extract(epoch FROM window_ends_at - now())",
                (_keyed_hash(self._secret, f"ip:{ip_address}"), ATTEMPT_WINDOW),
            ).fetchone()
        assert row is not None
        attempts, seconds_left = row
        if attempts > MAX_ATTEMPTS_PER_IP:
            raise TooManyAttemptsError(max(1, math.ceil(seconds_left)))

    def with_one_click(self, role: MemberRole) -> str:
        email = next(member.sign_in_address for member in self.cast() if member.role == role)
        return self.with_password(email, cast_password(self._secret, email))

    def with_password(self, email: str, password: str) -> str:
        """Returns the token. Wrong guesses are refused here, so they never use up Neon Auth's limit."""
        role = next((member.role for member in self.cast() if member.sign_in_address == email), None)
        expected = cast_password(self._secret, email)
        if not hmac.compare_digest(password.encode(), expected.encode()) or role is None:
            raise WrongPasswordError
        try:
            with connect(self._database_url, CONNECT_SECONDS) as connection:
                return self._current_token(connection, role, email, password)
        except psycopg.errors.LockNotAvailable as error:
            raise SignInUnavailableError from error

    def _current_token(self, connection: psycopg.Connection, role: MemberRole, email: str, password: str) -> str:
        select = "SELECT token, expires_at FROM current_tokens WHERE cast_role = %s"
        now = self._clock()
        token, expires_at = connection.execute(select, (role,)).fetchall()[0]
        if expires_at - now >= MIN_TIME_LEFT:
            return str(token)

        # One request at a time asks Neon Auth. The others take the old token while it works, otherwise they wait.
        # shortcut: with Neon Auth down and no working token, waiting requests ask it one after another (about 22 s at
        # worst, each holding a connection), save the time of the last failure when that happens on the live site.
        connection.execute("SELECT set_config('lock_timeout', %s, true)", (LOCK_TIMEOUT,))
        lock = "FOR UPDATE SKIP LOCKED" if expires_at > now else "FOR UPDATE"
        locked = connection.execute(f"{select} {lock}", (role,)).fetchone()
        if locked is None:
            return str(token)
        token, expires_at = locked
        if expires_at - now >= MIN_TIME_LEFT:
            return str(token)
        try:
            new_token, new_expires_at = self._new_token(email, password)
        except SignInUnavailableError:
            if expires_at > self._clock():
                return str(token)
            raise
        connection.execute(
            "UPDATE current_tokens SET token = %s, expires_at = %s WHERE cast_role = %s",
            (new_token, new_expires_at, role),
        )
        return new_token

    def _new_token(self, email: str, password: str) -> tuple[str, datetime]:
        try:
            with ask_neon_auth(self._auth_base_url, "/sign-in/email", {"email": email, "password": password}) as reply:
                cookies = [cookie.split(";")[0] for cookie in reply.headers.get_all("Set-Cookie", [])]
            request = Request(f"{self._auth_base_url}/token", headers={"Cookie": "; ".join(cookies)})
            with urlopen(request, timeout=NEON_AUTH_TIMEOUT_SECONDS) as reply:
                token = json.load(reply)["token"]
            # Unchecked on purpose: it came straight from Neon Auth, and every request that uses it checks it.
            expires_at = jwt.decode(token, options={"verify_signature": False})["exp"]
        except (OSError, HTTPException, ValueError, KeyError, TypeError, jwt.InvalidTokenError) as error:
            # A 401 here means the accounts were made with another secret.
            log.warning("Neon Auth gave no token: %r", error)
            raise SignInUnavailableError from error
        return token, datetime.fromtimestamp(expires_at, UTC)


def _keyed_hash(secret: str, text: str) -> str:
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()
