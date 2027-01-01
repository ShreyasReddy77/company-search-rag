"""What was spent goes from one throwaway database to the next, through the command, on a real Postgres with fake models."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from conftest import FakeModels, FakeTime, add_past_call, message_reply, new_database

from company_search import eval_state
from company_search.database import migrate
from company_search.eval_gateway import SPENDING_CAP_RUPEES
from company_search.llm import MAX_NEURONS_A_DAY, ChatModel, Gateway, LimitReachedError, PotEmptyError

HAIKU: ChatModel = "anthropic/claude-haiku-5.5"
Command = Callable[[str, str, Path], None]


def messages(question: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": question}]


@pytest.fixture
def next_database_url() -> Iterator[str]:
    with new_database() as address:
        with psycopg.connect(address) as connection:
            migrate(connection)
        yield address


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch) -> Command:
    """`save` or `load`, with the database that DATABASE_URL names."""

    def run(action: str, database_url: str, file: Path) -> None:
        monkeypatch.setenv("DATABASE_URL", database_url)
        monkeypatch.setattr("sys.argv", ["eval_state", action, str(file)])
        eval_state.main()

    return run


def calls(database_url: str) -> list[tuple[Any, ...]]:
    """Every column but the ID, which each database counts for itself."""
    with psycopg.connect(database_url) as connection:
        return connection.execute(
            "SELECT request_hash, provider, model, started_at, cost, input_tokens, output_tokens, latency_seconds,"
            " finish_reason, reply::text, reply_ends_at FROM model_calls ORDER BY started_at, request_hash"
        ).fetchall()


def test_the_next_database_goes_on_from_what_was_spent(
    command: Command,
    gateway: Gateway,
    models: FakeModels,
    fake_time: FakeTime,
    owner: psycopg.Connection,
    database_url: str,
    next_database_url: str,
    tmp_path: Path,
) -> None:
    paid = gateway.ask(HAIKU, messages("Paid?"))
    add_past_call(owner, "aicredits", SPENDING_CAP_RUPEES - 0.05, fake_time.now)
    add_past_call(owner, "cloudflare", MAX_NEURONS_A_DAY, fake_time.now)
    command("save", database_url, tmp_path / "calls.csv.gz")
    command("load", next_database_url, tmp_path / "calls.csv.gz")
    assert calls(next_database_url) == calls(database_url)

    models.asked.clear()
    login = ("test-account", "cloudflare key", "aicredits key")
    following = Gateway(next_database_url, *login, fake_time.clock, fake_time.sleep, spending_cap=SPENDING_CAP_RUPEES)
    assert following.ask(HAIKU, messages("Paid?")) == paid
    with pytest.raises(PotEmptyError, match="spending cap"):
        following.ask(HAIKU, messages("New?"))
    with pytest.raises(LimitReachedError, match="75%"):
        following.rerank("New?", ["a", "b"], 1)
    assert models.asked == []


def test_the_next_database_answers_with_the_oldest_reply(
    command: Command,
    gateway: Gateway,
    models: FakeModels,
    owner: psycopg.Connection,
    database_url: str,
    next_database_url: str,
    tmp_path: Path,
) -> None:
    """Also when a later one was written down first, as after calls were brought over from another database."""
    for text in ("Later.", "Oldest."):
        models.next.append(message_reply(text))
        gateway.for_one_answer(fresh=True).ask(HAIKU, messages("Paid?"))
    owner.execute(
        "UPDATE model_calls SET started_at = started_at - interval '1 hour' WHERE reply::text LIKE '%Oldest.%'"
    )
    command("save", database_url, tmp_path / "calls.csv.gz")
    command("load", next_database_url, tmp_path / "calls.csv.gz")
    following = Gateway(next_database_url, "", "", "", spending_cap=1)
    assert following.ask(HAIKU, messages("Paid?")).text == "Oldest."


def test_loading_twice_adds_nothing(
    command: Command,
    gateway: Gateway,
    models: FakeModels,
    fake_time: FakeTime,
    owner: psycopg.Connection,
    database_url: str,
    next_database_url: str,
    tmp_path: Path,
) -> None:
    gateway.ask(HAIKU, messages("Paid?"))
    command("save", database_url, tmp_path / "calls.csv.gz")
    command("load", next_database_url, tmp_path / "calls.csv.gz")
    command("load", next_database_url, tmp_path / "calls.csv.gz")
    assert len(calls(next_database_url)) == 1
    # Back to where the first calls came from, as the laptop does after the final run: only what is new there is added.
    with psycopg.connect(next_database_url, autocommit=True) as connection:
        add_past_call(connection, "aicredits", 1, fake_time.now)
    command("save", next_database_url, tmp_path / "later.csv.gz")
    command("load", database_url, tmp_path / "later.csv.gz")
    assert calls(database_url) == calls(next_database_url)
    assert len(calls(database_url)) == 2


def test_saved_calls_are_not_overwritten(command: Command, gateway: Gateway, database_url: str, tmp_path: Path) -> None:
    """After the final run they are the only copy of replies that were paid."""
    file = tmp_path / "calls.csv.gz"
    file.write_bytes(b"paid")
    with pytest.raises(FileExistsError):
        command("save", database_url, file)
    assert file.read_bytes() == b"paid"
