"""Splits documents into passages, the pieces that search ranks and the model reads.

Run: uv run python -m company_search.passages
"""

import logging
import re

import psycopg

from company_search.database import migrate, owner_database_url

log = logging.getLogger(__name__)

MAX_PASSAGE_LENGTH = 1500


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


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with psycopg.connect(owner_database_url()) as connection:
        migrate(connection)
        log.info("Passages added: %d", fill_passages(connection))


if __name__ == "__main__":
    main()
