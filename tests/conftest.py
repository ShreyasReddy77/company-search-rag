import os
from collections.abc import Iterator
from uuid import uuid4

import psycopg
import pytest

# The throwaway Postgres from README.md; CI sets its own.
SERVER_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:54329")


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A new, empty database on the test server, dropped afterwards."""
    name = f"test_{uuid4().hex}"
    with psycopg.connect(f"{SERVER_URL}/postgres", autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        yield f"{SERVER_URL}/{name}"
        server.execute(f"DROP DATABASE {name} WITH (FORCE)")
