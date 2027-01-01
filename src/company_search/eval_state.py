"""Carries `model_calls` from one eval database to the next as one file: what was spent, today's neurons and the saved replies.
Hides the file's form. Loading adds only the calls that are not there yet, so the laptop can take over what the final run spent.

Run, with DATABASE_URL set to the local dataset first, because .env holds the live one:
uv run python -m company_search.eval_state save calls.csv.gz
uv run python -m company_search.eval_state load calls.csv.gz
"""

import argparse
import gzip
import logging
import shutil
from pathlib import Path

import psycopg

from company_search.attacks import dataset_address

log = logging.getLogger(__name__)

# All but `id`, which each database counts for itself.
COLUMNS = (
    "request_hash, provider, model, started_at, cost, input_tokens, output_tokens, latency_seconds, finish_reason, reply,"
    " reply_ends_at"
)


def save_calls(database_url: str, file: Path) -> None:
    """Into a new file only: an old one can be the only copy of replies that were paid."""
    with (
        psycopg.connect(database_url) as connection,
        gzip.open(file, "xb") as lines,
        connection.cursor().copy(
            f"COPY (SELECT {COLUMNS} FROM model_calls ORDER BY id) TO STDOUT (FORMAT csv)"
        ) as rows,
    ):
        for part in rows:
            lines.write(part)


def load_calls(database_url: str, file: Path) -> int:
    """Returns how many were added."""
    with psycopg.connect(database_url) as connection, gzip.open(file, "rb") as lines:
        connection.execute("CREATE TEMP TABLE carried (LIKE model_calls) ON COMMIT DROP")
        connection.execute("ALTER TABLE carried ALTER id DROP NOT NULL")
        with connection.cursor().copy(f"COPY carried ({COLUMNS}) FROM STDIN (FORMAT csv)") as rows:
            shutil.copyfileobj(lines, rows)
        return connection.execute(
            f"INSERT INTO model_calls ({COLUMNS}) SELECT {COLUMNS} FROM carried WHERE NOT EXISTS (SELECT 1 FROM model_calls"
            " WHERE (request_hash, provider, started_at) = (carried.request_hash, carried.provider, carried.started_at))"
            # The gateway answers with the oldest saved reply, which it finds by the ID.
            " ORDER BY started_at"
        ).rowcount


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["save", "load"])
    parser.add_argument("file", type=Path)
    asked = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = dataset_address()
    if asked.action == "save":
        save_calls(database_url, asked.file)
    else:
        log.info("%d calls added", load_calls(database_url, asked.file))


if __name__ == "__main__":
    main()
