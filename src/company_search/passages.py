"""Splits documents into passages, the pieces that search ranks and the model reads.

Run: uv run python -m company_search.passages
With --embed it also asks the embedding model for each passage's vector, which uses Cloudflare's free daily limit.
"""

import argparse
import logging
import re
from threading import Lock

import psycopg

from company_search.database import migrate, owner_database_url
from company_search.eval_gateway import gateway_from_settings
from company_search.llm import Gateway
from company_search.side_by_side import side_by_side

log = logging.getLogger(__name__)

MAX_PASSAGE_LENGTH = 1500
# Cloudflare does not say how many texts one call may hold, or how many calls may run at once. These work (MODELS.md).
PASSAGES_PER_CALL = 100
CALLS_AT_ONCE = 10


def split_document(content: str) -> list[str]:
    """Pieces of at most `MAX_PASSAGE_LENGTH` characters: whole paragraphs together, a longer one cut at a space."""
    passages: list[str] = []
    for paragraph in re.split(r"\n\s*\n", content.strip()):
        if passages and len(passages[-1]) + len(paragraph) + 2 <= MAX_PASSAGE_LENGTH:
            passages[-1] += f"\n\n{paragraph}"
            continue
        while len(paragraph) > MAX_PASSAGE_LENGTH:
            last_space = max(paragraph.rfind(space, 0, MAX_PASSAGE_LENGTH + 1) for space in " \n")
            cut = last_space if last_space > 0 else MAX_PASSAGE_LENGTH
            passages.append(paragraph[:cut])
            paragraph = paragraph[cut:].lstrip()
        passages.append(paragraph)
    return passages


def fill_passages(connection: psycopg.Connection) -> int:
    """Split every document that has no passages yet, all or none. Returns how many passages were added."""
    with connection.transaction(), connection.cursor() as cursor:
        documents = cursor.execute(
            "SELECT id, title, content FROM documents WHERE id NOT IN (SELECT document_id FROM passages) ORDER BY id"
        ).fetchall()
        rows = [
            (document_id, position, passage, f"{title}\n\n{passage}")
            for document_id, title, content in documents
            for position, passage in enumerate(split_document(content))
        ]
        cursor.executemany(
            "INSERT INTO passages (document_id, position, content, words)"
            " VALUES (%s, %s, %s, to_tsvector('english', %s))",
            rows,
        )
    return len(rows)


def embed_passages(connection: psycopg.Connection, gateway: Gateway) -> int:
    """Fill the empty vectors, saving after every call, so a stopped run carries on. Returns how many were filled."""
    empty = connection.execute(
        "SELECT document_id, position, title, passages.content"
        " FROM passages JOIN documents ON documents.id = document_id"
        " WHERE embedding IS NULL ORDER BY document_id, position"
    ).fetchall()
    # One connection can't hold two transactions at once.
    saving = Lock()
    filled = 0

    def fill(rows: list[tuple[str, int, str, str]]) -> None:
        nonlocal filled
        vectors = gateway.embed_passages([(title, content) for _, _, title, content in rows])
        with saving:
            with connection.transaction(), connection.cursor() as cursor:
                cursor.executemany(
                    "UPDATE passages SET embedding = %s::vector WHERE document_id = %s AND position = %s",
                    [
                        (str(vector), document_id, position)
                        for vector, (document_id, position, _, _) in zip(vectors, rows, strict=True)
                    ],
                )
            filled += len(rows)
            log.info("Vectors filled: %d of %d", filled, len(empty))

    calls = [empty[start : start + PASSAGES_PER_CALL] for start in range(0, len(empty), PASSAGES_PER_CALL)]
    side_by_side(fill, calls, CALLS_AT_ONCE)
    return len(empty)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embed", action="store_true", help="also fill the empty vectors, with real model calls")
    embed = parser.parse_args().embed
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Autocommit, so that each call's vectors are saved before the next call.
    with psycopg.connect(owner_database_url(), autocommit=True) as connection:
        migrate(connection)
        log.info("Passages added: %d", fill_passages(connection))
        if embed:
            embed_passages(connection, gateway_from_settings(owner_database_url()))


if __name__ == "__main__":
    main()
