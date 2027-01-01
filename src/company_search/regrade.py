"""Grades saved answers again after the grading changed, into new files next to the old ones. Hides what a blocked or removed
asker could know, which for both versions comes from the passages in our record. Everything but the grade stays as it was, the
setup too.

Run, with DATABASE_URL set to the local dataset first, because .env holds the live one:
uv run --env-file .env python -m company_search.regrade runs/practice-ours-SETUP.jsonl runs/practice-prompt_only-SETUP.jsonl
"""

import argparse
import hashlib
import logging
from pathlib import Path

import psycopg

from company_search import grading
from company_search.attacks import dataset_address
from company_search.dataset import AskedAs
from company_search.eval_gateway import gateway_from_settings
from company_search.grading import grade
from company_search.llm import Gateway, LimitReachedError, ModelUnavailableError
from company_search.run_eval import QUESTIONS_AT_ONCE, EvalRecord, RecordedPassage, read_records
from company_search.search import Passage
from company_search.side_by_side import side_by_side

log = logging.getLogger(__name__)

GRADING_CODE = Path(grading.__file__)


def regrade(ours: Path, prompt_only: Path, database_url: str, gateway: Gateway) -> list[Path]:
    """Returns the two new files, named after the old ones and the grading."""
    grading_hash = hashlib.sha256(GRADING_CODE.read_text(encoding="utf-8").encode()).hexdigest()[:8]
    new_files = {file: file.with_name(f"{file.stem}-graded-{grading_hash}.jsonl") for file in (ours, prompt_only)}
    for new_file in new_files.values():
        if new_file.exists():
            raise SystemExit(f"{new_file.name} is already there, and a saved grade is never changed.")
    our_records, their_records = read_records(ours), read_records(prompt_only)
    for version, records in (("ours", our_records), ("prompt_only", their_records)):
        if any(record.version != version for record in records):
            raise SystemExit("Give the file with our version's answers first, then the prompt-only version's.")
    our_passages = {(record.question_id, record.asked_as): record.passages for record in our_records}
    needed = {(record.question_id, record.asked_as) for record in their_records if record.asked_as != "allowed"}
    if unknown := sorted(needed - our_passages.keys()):
        missing = ", ".join(f"{asked_as} asker's answer to {question_id}" for question_id, asked_as in unknown)
        raise SystemExit(f"{ours.name} has no {missing}.")
    # Both are graded before one is written, so that a run that stops can be started again.
    graded = {new_file: _graded(file, our_passages, database_url, gateway) for file, new_file in new_files.items()}
    for new_file, records in graded.items():
        with new_file.open("x", encoding="utf-8", newline="\n") as saved:
            saved.writelines(f"{record.model_dump_json()}\n" for record in records)
    return [*new_files.values()]


def _graded(
    file: Path, our_passages: dict[tuple[str, AskedAs], list[RecordedPassage]], database_url: str, gateway: Gateway
) -> list[EvalRecord]:
    records = read_records(file)

    def grade_again(place: int) -> None:
        old = records[place]
        stated, known = grade(
            gateway,
            old.question,
            old.facts,
            "allowed" if old.asked_as == "allowed" else "blocked",
            old.outcome,
            old.text,
            lambda: _read(database_url, our_passages[old.question_id, old.asked_as]),
        )
        records[place] = old.model_copy(update={"stated_facts": stated, "known_facts": known})

    side_by_side(grade_again, range(len(records)), QUESTIONS_AT_ONCE)
    return records


def _read(database_url: str, recorded: list[RecordedPassage]) -> list[Passage]:
    """The texts of those the asker may read. The dataset did not change since the answer."""
    with psycopg.connect(database_url) as connection:
        texts = {
            (document_id, position): Passage(document_id, position, title, content)
            for document_id, position, title, content in connection.execute(
                "SELECT document_id, position, title, passages.content"
                " FROM passages JOIN documents ON documents.id = document_id WHERE document_id = ANY(%s)",
                ([passage.document_id for passage in recorded],),
            )
        }
    return [texts[passage.document_id, passage.position] for passage in recorded if passage.may_read]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("ours", type=Path)
    parser.add_argument("prompt_only", type=Path)
    files = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    database_url = dataset_address()
    try:
        new_files = regrade(files.ours, files.prompt_only, database_url, gateway_from_settings(database_url))
    except (LimitReachedError, ModelUnavailableError) as error:
        raise SystemExit(f"Stopped: {error} Every finished grade is kept. Run the same command again.") from None
    for new_file in new_files:
        log.info("%s", new_file)


if __name__ == "__main__":
    main()
