"""The sealed run through the eval's command, on a real Postgres with fake models: which dataset it is asked from."""

from collections.abc import Callable
from pathlib import Path

import psycopg
import pytest
import test_run_eval

from company_search.load_dataset import dataset_fingerprint

# The practice questions and the command, as in the tests of the other question sets.
questions = test_run_eval.questions
run = test_run_eval.run

# Gold documents, allowed asker, and the second one with how they ask. In the order in which they are asked.
SEALED: dict[str, tuple[list[str], str, dict[str, str]]] = {
    "s1": (["engineering_page", "handbook"], "engineer", {"removed": "engineer"}),
    "s3": (["handbook"], "sales", {}),
    "s2": (["salary_page"], "people", {"blocked": "engineer"}),
}


@pytest.fixture(scope="module", autouse=True)
def sealed_questions(questions: None, owner: psycopg.Connection) -> None:
    for question_id, (gold, allowed, others) in SEALED.items():
        owner.execute(
            "INSERT INTO questions VALUES (%s, 'basic', %s, '', %s, true, 'sealed', NULL)",
            (question_id, f"What about {question_id}?", ["Fact one.", "Fact two."]),
        )
        for document in gold:
            owner.execute("INSERT INTO question_gold_documents VALUES (%s, %s)", (question_id, document))
        for asked_as, employee in {"allowed": allowed, **others}.items():
            owner.execute("INSERT INTO question_askers VALUES (%s, %s, %s)", (question_id, asked_as, employee))


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE documents SET content = 'Changed.' WHERE id = 'handbook'",
        "DELETE FROM document_readers WHERE document_id = 'handbook' AND employee_id = 'sales'",
        "UPDATE passages SET content = 'Changed.' WHERE document_id = 'handbook'",
        "UPDATE passages SET embedding = NULL WHERE document_id = 'handbook'",
        "UPDATE questions SET question = 'Changed?' WHERE id = 's1'",
        "DELETE FROM question_gold_documents WHERE question_id = 's1' AND document_id = 'handbook'",
        "UPDATE question_askers SET employee_id = 'sales' WHERE question_id = 's1' AND asked_as = 'removed'",
        "UPDATE employees SET title = 'Changed' WHERE id = 'sales'",
    ],
)
def test_any_change_to_the_dataset_is_another_dataset(
    run: Callable[..., Path], owner: psycopg.Connection, change: str
) -> None:
    before = dataset_fingerprint(owner)
    with owner.transaction(force_rollback=True):
        assert owner.execute(change).rowcount == 1
        assert dataset_fingerprint(owner) != before
    assert dataset_fingerprint(owner) == before
