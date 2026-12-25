"""Asking through the API: conversations, follow-ups, the caps and the pot, on a real Postgres with fake models."""

import psycopg
import pytest


def test_the_gateways_role_can_only_use_the_call_log(owner: psycopg.Connection, gateway_database_url: str) -> None:
    tables = {name for (name,) in owner.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    add = "INSERT INTO model_calls (request_hash, provider, model, started_at, cost) VALUES ('h', 'aicredits', 'm', now(), 1)"
    with psycopg.connect(gateway_database_url, autocommit=True) as connection:
        connection.execute(add)
        connection.execute("UPDATE model_calls SET cost = 2, reply = '{}'")
        assert connection.execute("SELECT cost FROM model_calls").fetchall() == [(2,)]
        for refused in (
            *(f"SELECT 1 FROM {table}" for table in tables - {"model_calls"}),
            *(f"DELETE FROM {table}" for table in tables),
            # The limits count from it.
            "UPDATE model_calls SET started_at = 'epoch'",
            "SELECT delete_ended_conversations()",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(refused)
