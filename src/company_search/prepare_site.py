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
from company_search.sign_in import ask_neon_auth, cast_password, read_cast

log = logging.getLogger(__name__)

ALREADY_EXISTS = 422
TOO_MANY_REQUESTS = 429


def prepare_site(owner_url: str, app_url: str, auth_base_url: str, sign_in_secret: str) -> None:
    """Newest tables, the limited role's password (taken from `app_url`), and an account for each cast member."""
    app_login = conninfo_to_dict(app_url)
    if app_login.get("user") != "company_search_app" or not app_login.get("password"):
        raise SystemExit("APP_DATABASE_URL must log in as company_search_app, with a password.")
    with psycopg.connect(owner_url, autocommit=True) as connection:
        migrate(connection)
        connection.execute(
            sql.SQL("ALTER ROLE company_search_app PASSWORD {}").format(sql.Literal(app_login["password"]))
        )
        members = read_cast(connection)
        if not members:
            raise SystemExit("The database holds no cast. Run load_dataset first.")
        for member in members:
            _make_account(connection, member.role, member.name, member.email, auth_base_url, sign_in_secret)
    # Its account exists by now, so asking again never makes one: Neon Auth says either "exists" or "closed".
    status, reply = _sign_up(auth_base_url, members[0].email, members[0].name, sign_in_secret)
    if status == ALREADY_EXISTS:
        raise SystemExit("The accounts are ready, but sign-up is still open. Close it in Neon, then run this again.")
    if status == TOO_MANY_REQUESTS:
        raise SystemExit("Neon Auth is limiting requests. Wait a minute, then run this again.")
    log.info("The accounts are ready and sign-up is refused: %s %s", status, reply)


def _make_account(
    connection: psycopg.Connection, role: str, name: str, email: str, auth_base_url: str, sign_in_secret: str
) -> None:
    has_account = connection.execute(
        "SELECT 1 FROM employees WHERE cast_role = %s AND auth_user_id IS NOT NULL", (role,)
    ).fetchone()
    if has_account:
        return
    status, reply = _sign_up(auth_base_url, email, name, sign_in_secret)
    if status != 200:
        # An existing account is never adopted: while sign-up is open, a stranger could have made it.
        raise SystemExit(f"No account made for {email}: {status} {reply}. If it exists, delete it in Neon first.")
    connection.execute(
        "UPDATE employees SET auth_user_id = %s WHERE cast_role = %s", (json.loads(reply)["user"]["id"], role)
    )


def _sign_up(auth_base_url: str, email: str, name: str, sign_in_secret: str) -> tuple[int, str]:
    body = {"email": email, "password": cast_password(sign_in_secret, email), "name": name}
    try:
        with ask_neon_auth(auth_base_url, "/sign-up/email", body) as reply:
            return reply.status, reply.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    prepare_site(
        owner_database_url(),
        setting("APP_DATABASE_URL"),
        setting("NEON_AUTH_BASE_URL"),
        secret_setting("SIGN_IN_SECRET"),
    )


if __name__ == "__main__":
    main()
