"""Brings a Postgres database up to the newest structure in `migrations/`.

Run: uv run python -m company_search.database
"""

import math
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import ConnectionTimeout

from company_search.settings import setting

MIGRATIONS = Path(__file__).parent / "migrations"
# When the site starts, for each of its two logins. Longer than for a request, because the first one may have to wake the database.
START_SECONDS = 10
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def connect(database_url: str, seconds: float) -> psycopg.Connection:
    """`psycopg.connect`, but looking up the name and trying all of its addresses gets so many seconds together. psycopg gives
    them to each address, and never fewer than 2. Raises `ConnectionTimeout`."""

    def try_addresses() -> psycopg.Connection:
        # Half for one address, so that the next one has a chance when the first hangs.
        return psycopg.connect(database_url, connect_timeout=math.ceil(seconds / 2))

    def close(late: Future[psycopg.Connection]) -> None:
        if not late.exception():
            late.result().close()

    own_thread = ThreadPoolExecutor(1, thread_name_prefix="connecting")
    connecting = own_thread.submit(try_addresses)
    own_thread.shutdown(wait=False)
    try:
        return connecting.result(seconds)
    except TimeoutError:
        # The thread goes on until psycopg gives up.
        connecting.add_done_callback(close)
        raise ConnectionTimeout(f"No connection within {seconds:g} seconds.") from None


def limit_queries(connection: psycopg.Connection, seconds: float) -> None:
    """From now until this transaction ends, Postgres stops each query after so many seconds with `QueryCanceled`."""
    # shortcut: Postgres itself counts them, so a server that no longer answers at all is waited for until the connection
    # breaks, turn on TCP keepalives if requests on the live site ever hang.
    # Rounded up, because 0 means no limit.
    connection.execute("SELECT set_config('statement_timeout', %s, true)", (f"{math.ceil(seconds * 1000)}ms",))


def migrate(connection: psycopg.Connection) -> None:
    """Apply every migration not yet applied, in file order, all or none."""
    with connection.transaction():
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        applied = {name for (name,) in connection.execute("SELECT name FROM schema_migrations")}
        for file in sorted(MIGRATIONS.glob("*.sql")):
            if file.name not in applied:
                connection.execute(file.read_text(encoding="utf-8"))
                connection.execute("INSERT INTO schema_migrations VALUES (%s)", (file.name,))


def owner_database_url() -> str:
    """The address that owns the tables: for migrations and loading, never for the site."""
    return setting("DATABASE_URL")


def require_local(database_url: str) -> None:
    """The eval adds an employee who may read everything, and must never do that on the live database."""
    address = conninfo_to_dict(database_url)
    if address.get("host") not in LOCAL_HOSTS or address.get("hostaddr", "127.0.0.1") not in LOCAL_HOSTS:
        raise SystemExit("The eval only runs on a database on this machine. Set DATABASE_URL to the local one.")


def main() -> None:
    with psycopg.connect(owner_database_url()) as connection:
        migrate(connection)


if __name__ == "__main__":
    main()
