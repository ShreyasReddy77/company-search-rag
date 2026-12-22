"""Splitting documents into passages, and lock 2 on them: the command's functions on a real Postgres."""

import psycopg
import pytest
from conftest import EMPLOYEES, READERS

from company_search.access import identify
from company_search.passages import MAX_PASSAGE_LENGTH, fill_passages, split_document


def test_paragraphs_stay_whole_and_in_order() -> None:
    first, second, third = "a" * 700, "b" * 700, "c" * 700
    assert split_document(f"{first}\n\n{second}\n \n{third}\n") == [f"{first}\n\n{second}", third]


@pytest.mark.parametrize("text", ["word " * 1000, "x" * 4000, "line\n" * 1000])
def test_a_long_paragraph_is_cut_and_nothing_is_lost(text: str) -> None:
    passages = split_document(f"Short start.\n\n{text}")
    assert max(len(passage) for passage in passages) <= MAX_PASSAGE_LENGTH
    assert "".join("".join(passages).split()) == "".join(f"Short start.{text}".split())
    # Never in the middle of a word that fits.
    assert {word for passage in passages[1:] for word in passage.split()} <= {*text.split(), "x" * 1500, "x" * 1000}


def test_each_document_is_split_once(owner: psycopg.Connection) -> None:
    assert fill_passages(owner) == len(READERS)
    assert fill_passages(owner) == 0


@pytest.mark.parametrize("employee", EMPLOYEES)
def test_lock_2_alone_shows_only_passages_of_readable_documents(
    owner: psycopg.Connection, app_database_url: str, employee: str
) -> None:
    fill_passages(owner)
    with psycopg.connect(app_database_url) as connection:
        assert connection.execute("SELECT count(*) FROM passages").fetchone() == (0,)
        identify(connection, f"user-{employee}", "a visitor")
        shown = {document for (document,) in connection.execute("SELECT document_id FROM passages")}
        assert shown == {document for document, readers in READERS.items() if employee in readers}
        deleted = "handbook" if employee != "contractor" else "shared_page"
        connection.execute(
            "INSERT INTO sandbox_changes VALUES ('a visitor', %s, NULL, now() + interval '1 day')", (deleted,)
        )
        left = {document for (document,) in connection.execute("SELECT document_id FROM passages")}
        connection.rollback()
    assert left == shown - {deleted}


def test_the_site_can_not_read_model_calls(app_database_url: str) -> None:
    with psycopg.connect(app_database_url) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT reply FROM model_calls")
