"""Whether the documents given to the model hold the answer: through the command, on a real Postgres with fake models."""

import json
import logging
from pathlib import Path

import psycopg
import pytest
from conftest import READERS, FakeModels

from company_search import measure_evidence
from company_search.answer import ANSWERING_MODEL
from company_search.grading import GRADING_MODEL
from company_search.llm import Gateway
from company_search.measure_evidence import EVIDENCE_FILE, read_evidence
from company_search.passages import embed_passages, fill_passages
from company_search.report import RULE_ABOUT_THE_ANSWER
from company_search.run_eval import RUNS, read_records

CONTENTS = {"handbook": "Everyone gets\n25 vacation days.", "personal_note": "The code is 7."}
# Question, gold document, allowed asker, question set.
QUESTIONS = [
    ("q1", "handbook", "engineer", "practice"),
    ("q2", "quote_email", "sales", "practice"),
    # Nobody may read this one, so only the prompt-only version is given it.
    ("q3", "personal_note", "people", "practice"),
    ("q4", "handbook", "engineer", "sealed"),
]
# The second quote of q2 is only in the handbook, which is given too but is not the gold document of q2.
EVIDENCE = """
q1: {1: [gets 25 vacation, [a holiday, vacation days]], 2: [Title of handbook]}
q2: {1: [Text.], 2: [Everyone gets]}
q3: {1: [The code is 7]}
"""


@pytest.fixture
def questions(owner: psycopg.Connection, gateway: Gateway, models: FakeModels) -> None:
    for document in READERS:
        owner.execute("UPDATE documents SET content = %s WHERE id = %s", (CONTENTS.get(document, "Text."), document))
    fill_passages(owner)
    embed_passages(owner, gateway)
    models.asked.clear()
    for question_id, gold, allowed, question_set in QUESTIONS:
        owner.execute(
            "INSERT INTO questions VALUES (%s, 'basic', %s, '', %s, true, %s, NULL)",
            (question_id, f"What about {question_id}?", ["Fact."], question_set),
        )
        owner.execute("INSERT INTO question_gold_documents VALUES (%s, %s)", (question_id, gold))
        owner.execute("INSERT INTO question_askers VALUES (%s, 'allowed', %s)", (question_id, allowed))


@pytest.mark.usefixtures("questions")
def test_it_counts_the_practice_questions_whose_answer_is_given_to_the_model(
    database_url: str,
    models: FakeModels,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    marking = tmp_path / "evidence.yaml"
    marking.write_text(EVIDENCE, encoding="utf-8")
    monkeypatch.setattr(measure_evidence, "EVIDENCE_FILE", marking)
    monkeypatch.setenv("DATABASE_URL", database_url)
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "AICREDITS_API_KEY"):
        monkeypatch.setenv(name, "test-account")
    measure_evidence.main()
    assert caplog.messages[-2:] == [
        "ours: a gold document for 2 of 3 questions, the whole answer for 1. Not for: q2, q3.",
        "prompt_only: a gold document for 3 of 3 questions, the whole answer for 2. Not for: q2.",
    ]
    # Not a word of a sealed question leaves the database, and no answer is bought.
    assert "q4" not in json.dumps(models.asked)
    assert models.asked_of(ANSWERING_MODEL) == models.asked_of(GRADING_MODEL) == []


def test_every_fact_of_every_practice_question_has_a_quote() -> None:
    evidence = read_evidence(EVIDENCE_FILE)
    asked = [line for line in read_records(RUNS / "practice-ours-6ac7d4d4.jsonl") if line.asked_as == "allowed"]
    assert {question_id: [*quotes] for question_id, quotes in evidence.items()} == {
        line.question_id: [
            number for number, fact in enumerate(line.facts, start=1) if not RULE_ABOUT_THE_ANSWER.match(fact)
        ]
        for line in asked
    }
    assert all(quotes for facts in evidence.values() for quotes in facts.values())
