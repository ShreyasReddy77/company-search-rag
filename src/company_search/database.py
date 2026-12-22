"""Brings a Postgres database up to the newest structure in `migrations/`.

Run: uv run python -m company_search.database
"""

import os
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).parent / "migrations"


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
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is not set.")
    return database_url


def main() -> None:
    with psycopg.connect(owner_database_url()) as connection:
        migrate(connection)


if __name__ == "__main__":
    main()
