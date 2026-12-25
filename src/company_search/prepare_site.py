"""Prepares the live database and Neon Auth, from the laptop, as the database's owner. Safe to run again.

Run: uv run --env-file .env python -m company_search.prepare_site
"""

import json
import logging
from urllib.error import HTTPError

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from company_search.database import migrate, owner_database_url
from company_search.settings import secret_setting, setting
from company_search.sign_in import CastMember, ask_neon_auth, cast_password, read_cast

log = logging.getLogger(__name__)

ALREADY_EXISTS = 422
TOO_MANY_REQUESTS = 429
# Better Auth's own code, seen on the real project. A different reply stops the script and is shown.
SIGN_UP_CLOSED = "EMAIL_PASSWORD_SIGN_UP_DISABLED"


def prepare_site(owner_url: str, app_url: str, gateway_url: str, auth_base_url: str, sign_in_secret: str) -> None:
    """Newest tables, the passwords of the two limited roles (taken from their addresses), and an account for each cast
    member."""
    passwords = {
        "company_search_app": _password("APP_DATABASE_URL", app_url, "company_search_app"),
        "company_search_gateway": _password("GATEWAY_DATABASE_URL", gateway_url, "company_search_gateway"),
    }
    with psycopg.connect(owner_url, autocommit=True) as connection:
        migrate(connection)
        for role, password in passwords.items():
            connection.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
        members = read_cast(connection)
        if not members:
            raise SystemExit("The database holds no cast. Run load_dataset first.")
        for member in members:
            _make_account(connection, member, auth_base_url, sign_in_secret)
    # Its account exists by now, so asking again makes none: Neon Auth says either "exists" or "closed".
    status, reply = _sign_up(auth_base_url, members[0], sign_in_secret)
    if status == ALREADY_EXISTS:
        raise SystemExit("The accounts are ready, but sign-up is still open. Close it in Neon, then run this again.")
    if status == 200:
        # Never show this reply: it holds a session.
        raise SystemExit(
            f"Can't tell whether sign-up is closed: it answered 200, so {members[0].sign_in_address} was gone from Neon."
            " Make the accounts again (SETUP.md, step 3)."
        )
    if status != 400 or SIGN_UP_CLOSED not in reply:
        raise SystemExit(f"Can't tell whether sign-up is closed. Neon Auth replied: {status} {reply}")
    log.info("The accounts are ready and sign-up is closed.")


def _password(name: str, url: str, role: str) -> str:
    login = conninfo_to_dict(url)
    if login.get("user") != role or not login.get("password"):
        raise SystemExit(f"{name} must log in as {role}, with a password.")
    return str(login["password"])


def _make_account(connection: psycopg.Connection, member: CastMember, auth_base_url: str, sign_in_secret: str) -> None:
    has_account = connection.execute(
        "SELECT 1 FROM employees WHERE cast_role = %s AND auth_user_id IS NOT NULL", (member.role,)
    ).fetchone()
    if has_account:
        return
    status, reply = _sign_up(auth_base_url, member, sign_in_secret)
    if status != 200:
        # An existing account is never adopted: while sign-up is open, a stranger could have made it.
        raise SystemExit(
            f"No account made for {member.sign_in_address}: {status} {reply}. If it exists, delete it in Neon first."
        )
    with connection.transaction():
        connection.execute(
            "UPDATE employees SET auth_user_id = %s WHERE cast_role = %s",
            (json.loads(reply)["user"]["id"], member.role),
        )
        # A token of the account this one replaces would be refused everywhere.
        connection.execute(
            "UPDATE current_tokens SET token = DEFAULT, expires_at = DEFAULT WHERE cast_role = %s", (member.role,)
        )


def _sign_up(auth_base_url: str, member: CastMember, sign_in_secret: str) -> tuple[int, str]:
    email = member.sign_in_address
    body = {"email": email, "password": cast_password(sign_in_secret, email), "name": member.name}
    try:
        with ask_neon_auth(auth_base_url, "/sign-up/email", body) as reply:
            return reply.status, reply.read().decode()
    except HTTPError as error:
        if error.code == TOO_MANY_REQUESTS:
            raise SystemExit("Neon Auth is limiting requests. Wait a minute, then run this again.") from error
        return error.code, error.read().decode()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    prepare_site(
        owner_database_url(),
        setting("APP_DATABASE_URL"),
        setting("GATEWAY_DATABASE_URL"),
        setting("NEON_AUTH_BASE_URL"),
        secret_setting("SIGN_IN_SECRET"),
    )


if __name__ == "__main__":
    main()
