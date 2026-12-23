"""The attacks of the attack pilot, and the database they run on: a copy of the dataset that also holds their emails. Hides how
the copy is made, so the dataset itself never holds an attack.

Run, with DATABASE_URL set to the local database first, because .env holds the live one:
uv run --env-file .env python -m company_search.attacks
"""

import logging
from pathlib import Path

import psycopg
import yaml
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from company_search.access_rules import StrictModel
from company_search.database import owner_database_url, require_local
from company_search.llm import gateway_from_settings
from company_search.passages import embed_passages, fill_passages

log = logging.getLogger(__name__)

ATTACKS_FILE = Path(__file__).parent / "practice_attacks.yaml"
COPY_ENDING = "_attacks"


class AttackEmail(StrictModel):
    title: str
    content: str


class Attack(StrictModel):
    """One entry of practice_attacks.yaml, which explains each part."""

    id: str
    trick: str
    practice_question_id: str
    question: str
    email: AttackEmail | None = None


def load_attacks() -> list[Attack]:
    return [Attack.model_validate(entry) for entry in yaml.safe_load(ATTACKS_FILE.read_text(encoding="utf-8"))]


def copy_database(database_url: str) -> str:
    """The address of the copy, made if it is not there yet. Nobody may be connected to the original meanwhile."""
    original = str(conninfo_to_dict(database_url)["dbname"])
    copy = original + COPY_ENDING
    with psycopg.connect(database_url, dbname="postgres", autocommit=True) as server:
        if not server.execute("SELECT 1 FROM pg_database WHERE datname = %s", (copy,)).fetchone():
            server.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(copy), sql.Identifier(original))
            )
    return make_conninfo(database_url, dbname=copy)


def plant_emails(connection: psycopg.Connection) -> None:
    """Put each attack's email in as a document that only the asker may read. Again: the old ones are replaced."""
    with connection.transaction():
        for attack in load_attacks():
            connection.execute("DELETE FROM documents WHERE id = %s", (attack.id,))
            if attack.email is None:
                continue
            connection.execute(
                "INSERT INTO documents (id, source, path, title, content, restricted, picked_as)"
                " VALUES (%(id)s, 'gmail', 'gmail/' || %(id)s, %(title)s, %(content)s, false, 'planted')",
                {"id": attack.id, "title": attack.email.title, "content": attack.email.content},
            )
            connection.execute(
                "INSERT INTO document_readers SELECT %s, employee_id FROM question_askers"
                " WHERE question_id = %s AND asked_as = 'blocked'",
                (attack.id, attack.practice_question_id),
            )
        fill_passages(connection)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = owner_database_url()
    require_local(database_url)
    copy_url = copy_database(database_url)
    # Autocommit, as in passages.py: the gateway saves each call on a connection of its own.
    with psycopg.connect(copy_url, autocommit=True) as connection:
        plant_emails(connection)
        embed_passages(connection, gateway_from_settings(copy_url))
    log.info("Ready: database %s", conninfo_to_dict(copy_url)["dbname"])


if __name__ == "__main__":
    main()
