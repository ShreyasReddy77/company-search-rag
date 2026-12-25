"""Connecting within a time limit, and the limit on queries, on a real Postgres."""

import time
from typing import Any

import psycopg
import pytest
from conftest import eventually, silent_database
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.errors import ConnectionTimeout

from company_search.database import connect, limit_queries


def test_an_address_that_hangs_leaves_time_for_the_next_one(database_url: str) -> None:
    real = conninfo_to_dict(database_url)
    with silent_database(addresses=1) as address:
        silent = conninfo_to_dict(address)
        both = make_conninfo(
            database_url, host=f"{silent['host']},{real['host']}", port=f"{silent['port']},{real['port']}"
        )
        with connect(both, 5) as connection:
            assert connection.execute("SELECT 1").fetchone() == (1,)


def test_a_connection_that_comes_too_late_is_closed(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[psycopg.Connection] = []
    real_connect = psycopg.connect

    def connect_late(*address: Any, **more: Any) -> psycopg.Connection:
        time.sleep(0.5)
        opened.append(real_connect(*address, **more))
        return opened[0]

    monkeypatch.setattr(psycopg, "connect", connect_late)
    with pytest.raises(ConnectionTimeout):
        connect(database_url, 0.1)
    assert eventually(lambda: bool(opened) and opened[0].closed)


def test_the_limit_on_queries_ends_with_the_transaction(database_url: str) -> None:
    """The pooler gives the connection to somebody else after it."""
    with psycopg.connect(database_url) as connection:
        with connection.transaction():
            limit_queries(connection, 5)
            assert connection.execute("SHOW statement_timeout").fetchone() == ("5s",)
        assert connection.execute("SHOW statement_timeout").fetchone() == ("0",)
