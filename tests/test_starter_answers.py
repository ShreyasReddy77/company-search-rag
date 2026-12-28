"""The answers the page opens on: shown without a model and only in the state they belong to, made once, loaded all at once. The API
on a real Postgres with fake models."""

import json
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from typing import Any

import httpx2
import jwt
import psycopg
import pytest
from conftest import (
    COOKIE_SECRET,
    EMPLOYEES,
    READERS,
    SIGN_IN_SECRET,
    FakeModels,
    add_past_call,
    asking,
    message_reply,
    new_visitor,
    signed_in,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from company_search import starter_answers
from company_search.access import SignedInEmployee, remove_access
from company_search.api import create_app
from company_search.conversations import HeldBackDocument
from company_search.llm import POT_RUPEES, RERANK_MODEL, Gateway
from company_search.passages import embed_passages, fill_passages
from company_search.starter_answers import StarterAnswer, load_starter_answers, make_starter_answers, read_file

NO_SAVED_ANSWER = (404, {"error": "There is no saved answer for this now."})
NOT_FOUND = "I couldn't find that in what you can read."
ANSWER = {
    "question": "How many vacation days are there?",
    "outcome": "answered",
    "text": "There are 25 vacation days [D2].",
    "citations": [
        {"name": "D2", "document_id": "handbook", "title": "Title of handbook", "source": "confluence"},
    ],
    "after_removal": False,
    "behind": {
        "given": [
            {
                "name": "D1",
                "document_id": "engineering_page",
                "title": "Title of engineering_page",
                "source": "confluence",
                "by_words": 3,
                "by_meaning": None,
            },
            {
                "name": "D2",
                "document_id": "handbook",
                "title": "Title of handbook",
                "source": "confluence",
                "by_words": None,
                "by_meaning": 1,
            },
        ],
        "held_back": [{"title": "Title of salary_page", "source": "confluence"}],
    },
}
# The engineer may read both used documents, and only the second one is cited.
FIRST = StarterAnswer(
    question_id="vacation",
    employee_id="engineer",
    removed_document_ids=[],
    question="How many vacation days are there?",
    text="There are 25 vacation days [D2].",
    used_document_ids=["engineering_page", "handbook"],
    cited_numbers=[2],
    by_words=[3, None],
    by_meaning=[None, 1],
    held_back=[HeldBackDocument(title="Title of salary_page", source="confluence")],
)
WITHOUT_THE_HANDBOOK = StarterAnswer(
    question_id="vacation",
    employee_id="engineer",
    removed_document_ids=["handbook"],
    question="How many vacation days are there?",
    text=None,
    used_document_ids=["engineering_page"],
    cited_numbers=[],
    by_words=[2],
    by_meaning=[1],
    held_back=[],
)
ONLY_WITHOUT_THE_HANDBOOK = WITHOUT_THE_HANDBOOK.model_copy(update={"question_id": "only_without_the_handbook"})
# Sales may read the one document it used, and still must not see it.
OF_ANOTHER_EMPLOYEE = FIRST.model_copy(
    update={
        "question_id": "only_for_the_engineer",
        "used_document_ids": ["handbook"],
        "cited_numbers": [1],
        "by_words": [1],
        "by_meaning": [1],
    }
)


@pytest.fixture(autouse=True)
def saved(owner: psycopg.Connection, database_url: str, tmp_path: Path) -> None:
    owner.execute("TRUNCATE sandbox_changes, answer_counts, model_calls")
    load_starter_answers(
        database_url,
        written(tmp_path / "saved.json", FIRST, WITHOUT_THE_HANDBOOK, ONLY_WITHOUT_THE_HANDBOOK, OF_ANOTHER_EMPLOYEE),
    )


def written(file: Path, *answers: StarterAnswer) -> Path:
    file.write_text(starter_answers.FILE_OF_ANSWERS.dump_json(list(answers)).decode(), encoding="utf-8")
    return file


def shown(reply: httpx2.Response) -> tuple[int, Any]:
    assert reply.headers["Cache-Control"] == "private, no-store"
    return reply.status_code, reply.json()


def test_a_starter_question_is_answered_without_a_model(
    client: TestClient, auth_origin: str, owner: psycopg.Connection, models: FakeModels
) -> None:
    assert shown(client.get("/starter-answers/vacation", headers=signed_in(auth_origin, "engineer"))) == (200, ANSWER)
    assert models.asked == []
    assert owner.execute(
        "SELECT (SELECT count(*) FROM answer_counts), (SELECT count(*) FROM model_calls)"
    ).fetchone() == (
        0,
        0,
    )


@pytest.mark.usefixtures("locks")
def test_a_starter_answer_is_shown_only_while_every_used_document_is_readable(
    client: TestClient, auth_origin: str
) -> None:
    headers = signed_in(auth_origin, "engineer")

    def now(question_id: str = "vacation", employee: str = "engineer") -> tuple[int, Any]:
        return shown(client.get(f"/starter-answers/{question_id}", headers=signed_in(auth_origin, employee)))

    def change(method: str, document: str) -> None:
        assert client.request(method, f"/documents/{document}/access", headers=headers).status_code == 204

    assert now() == (200, ANSWER)
    assert now("only_without_the_handbook") == NO_SAVED_ANSWER
    change("DELETE", "handbook")
    status, without_it = now()
    assert (status, without_it["text"], without_it["citations"]) == (200, NOT_FOUND, [])
    assert "handbook" not in str(without_it)
    change("PUT", "handbook")
    assert now() == (200, ANSWER)
    # Used and not cited.
    change("DELETE", "engineering_page")
    assert now() == NO_SAVED_ANSWER
    change("DELETE", "handbook")
    assert now() == NO_SAVED_ANSWER
    change("PUT", "handbook")
    assert now("only_for_the_engineer") != NO_SAVED_ANSWER
    assert now("only_for_the_engineer", "sales") == NO_SAVED_ANSWER
    assert now("no_such_question") == NO_SAVED_ANSWER


def test_a_starter_answer_says_whether_it_is_the_one_after_a_removal(client: TestClient, auth_origin: str) -> None:
    headers = signed_in(auth_origin, "engineer")

    def after_removal() -> bool:
        said: bool = client.get("/starter-answers/vacation", headers=headers).json()["after_removal"]
        return said

    said = [after_removal()]
    for method in ("DELETE", "PUT"):
        client.request(method, "/documents/handbook/access", headers=headers)
        said.append(after_removal())
    assert said == [False, True, False]


def test_lock_2_alone_shows_only_the_own_starter_answers_of_this_state(app_database_url: str) -> None:
    """Without any condition in the query."""

    def seen(employee: SignedInEmployee) -> set[tuple[str, bool]]:
        return set(employee.connection.execute("SELECT question_id, text IS NOT NULL FROM starter_answers").fetchall())

    with asking(app_database_url, "sales") as sales:
        assert seen(sales) == set()
    with asking(app_database_url, "engineer") as engineer:
        assert seen(engineer) == {("vacation", True), ("only_for_the_engineer", True)}
        remove_access(engineer, "handbook")
        assert seen(engineer) == {("vacation", False), ("only_without_the_handbook", False)}
        remove_access(engineer, "engineering_page")
        assert seen(engineer) == set()
        engineer.connection.rollback()


@pytest.mark.parametrize("trouble", ["the cap is reached", "the pot is empty", "a model is down"])
def test_starter_answers_work_when_the_cap_is_reached_the_pot_is_empty_or_a_model_is_down(
    app_database_url: str, gateway_database_url: str, auth_origin: str, owner: psycopg.Connection, trouble: str
) -> None:
    # Without the fixture `models` nobody answers at the providers' addresses.
    gateway = Gateway(
        gateway_database_url,
        "test-account",
        "cloudflare key",
        "live key",
        sleep=lambda _: None,
        spending_cap=POT_RUPEES,
    )
    site = create_app(app_database_url, f"{auth_origin}/neondb/auth", COOKIE_SECRET, SIGN_IN_SECRET, gateway)
    now = datetime.now(UTC)
    if trouble == "the cap is reached":
        owner.execute("INSERT INTO answer_counts VALUES (%s, '', 50)", (now.date(),))
    if trouble == "the pot is empty":
        add_past_call(owner, "aicredits", POT_RUPEES, now)
    visitor, headers = new_visitor(site), signed_in(auth_origin, "engineer")
    refused = visitor.post("/ask", json={"question": "How many vacation days are there?"}, headers=headers)
    sentence = {
        "the cap is reached": "Today's 50 answers for all visitors are used up.",
        "the pot is empty": "The money for visitors' own questions is used up.",
        "a model is down": "The AI model is busy or not working.",
    }[trouble]
    assert sentence in refused.json()["error"]
    assert shown(visitor.get("/starter-answers/vacation", headers=headers)) == (200, ANSWER)


@pytest.mark.usefixtures("locks")
@pytest.mark.parametrize("employee", EMPLOYEES)
def test_each_employee_is_told_how_many_documents_they_may_read_now(
    client: TestClient, auth_origin: str, employee: str
) -> None:
    readable = [document for document, readers in READERS.items() if employee in readers]
    headers = signed_in(auth_origin, employee)
    assert shown(client.get("/readable-documents", headers=headers)) == (
        200,
        {"count": len(readable), "taken_away": []},
    )
    client.delete(f"/documents/{readable[0]}/access", headers=headers)
    assert shown(client.get("/readable-documents", headers=headers)) == (
        200,
        {"count": len(readable) - 1, "taken_away": [readable[0]]},
    )


@pytest.mark.usefixtures("locks")
def test_readable_documents_lists_what_this_visitor_took_away(app: FastAPI, auth_origin: str) -> None:
    visitor = new_visitor(app)

    def change(method: str, path: str, employee: str = "sales") -> None:
        reply = visitor.request(method, f"/documents/{path}", headers=signed_in(auth_origin, employee))
        assert reply.status_code == 204

    def taken_away(employee: str = "sales", browser: TestClient = visitor) -> list[str]:
        reply = browser.get("/readable-documents", headers=signed_in(auth_origin, employee))
        taken: list[str] = reply.json()["taken_away"]
        return taken

    change("DELETE", "quote_email/access")
    change("DELETE", "handbook/access")
    assert taken_away() == ["handbook", "quote_email"]
    assert taken_away("finance") == []
    assert taken_away(browser=new_visitor(app)) == []
    change("PUT", "quote_email/access")
    assert taken_away() == ["handbook"]
    # Nobody can give a deleted document back, whether this employee's access went before or not.
    change("DELETE", "quote_email")
    assert taken_away() == ["handbook"]
    change("DELETE", "handbook", "finance")
    assert taken_away() == taken_away("finance") == []


def visitors_of_two_first_requests(app: FastAPI, auth_origin: str) -> set[str]:
    """As a browser sends them: the cast first, then two at the same moment, both with the cookies it has by then."""
    cookies = TestClient(app, base_url="https://testserver").get("/cast").cookies
    ready = Barrier(2)

    def visitor(employee: str) -> str:
        browser = TestClient(app, base_url="https://testserver", cookies=cookies)
        ready.wait()
        reply = browser.get("/readable-documents", headers=signed_in(auth_origin, employee))
        cookie = reply.cookies.get("__Host-visitor") or cookies["__Host-visitor"]
        visitor_id: str = jwt.decode(cookie, COOKIE_SECRET, algorithms=["HS256"])["visitor_id"]
        return visitor_id

    with ThreadPoolExecutor(2) as pool:
        return set(pool.map(visitor, ["engineer", "sales"]))


def test_two_first_requests_after_the_cast_are_one_visitor(app: FastAPI, auth_origin: str) -> None:
    assert len(visitors_of_two_first_requests(app, auth_origin)) == 1


@pytest.fixture
def make(
    owner: psycopg.Connection,
    database_url: str,
    gateway: Gateway,
    models: FakeModels,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[], Path]:
    """Makes the starter answers of the tiny company, to two questions of the page. The model finds the answer in the handbook, if it is given it."""
    page = json.loads(starter_answers.QUESTIONS_FILE.read_text(encoding="utf-8"))
    # In words of their own: a word of the page could be in a title of the tiny company, as "share" is in "shared_page".
    words = [
        "What phone number did the recruiter give for the frontend candidate?",
        "How did we decide to split the GPU commitment?",
    ]
    two_questions = [{**one, "question": question} for one, question in zip(page, words, strict=False)]
    (tmp_path / "questions.json").write_text(json.dumps(two_questions), encoding="utf-8")
    monkeypatch.setattr(starter_answers, "QUESTIONS_FILE", tmp_path / "questions.json")
    fill_passages(owner)
    embed_passages(owner, gateway)
    models.asked.clear()

    def write(asked: dict[str, object]) -> str:
        documents = str(asked["messages"])
        number = documents.partition('title="Title of handbook"')[0].count("<document id=")
        return f"25 days [D{number}]." if "Title of handbook" in documents else "NOT FOUND"

    models.chat = write
    return lambda: make_starter_answers(database_url, gateway, tmp_path / "runs" / "starter.json")


def test_making_starter_answers_asks_once_per_question_employee_and_state(
    make: Callable[[], Path], models: FakeModels, owner: psycopg.Connection
) -> None:
    file = make()
    answers = read_file(file)
    found: dict[str, dict[tuple[str, ...], bool]] = defaultdict(dict)
    for answer in answers:
        found[answer.question_id][answer.employee_id, *answer.removed_document_ids] = answer.text is not None
    first: dict[tuple[str, ...], bool] = {(employee,): employee in READERS["handbook"] for employee in EMPLOYEES}
    # Only who got an answer is asked again, without the document it cites.
    without_it: dict[tuple[str, ...], bool] = {(employee, "handbook"): False for employee in READERS["handbook"]}
    assert list(found.values()) == [{**first, **without_it}] * 2
    assert len(answers) == 2 * len({**first, **without_it})
    for answer in answers:
        readable = {document for document, readers in READERS.items() if answer.employee_id in readers}
        assert set(answer.used_document_ids) == readable - set(answer.removed_document_ids)
        cited = [answer.used_document_ids[number - 1] for number in answer.cited_numbers]
        assert cited == (["handbook"] if answer.text else [])
    # Nothing was really taken away.
    assert owner.execute("SELECT count(*) FROM sandbox_changes").fetchone() == (0,)
    asked = len(models.asked)
    with pytest.raises(SystemExit, match="exists"):
        make()
    assert len(models.asked) == asked


def test_making_starter_answers_saves_what_was_held_back(make: Callable[[], Path], models: FakeModels) -> None:
    """All that the search without access rules finds and the employee may not read, and what was taken away."""
    every_document = {f"Title of {document}" for document in READERS}
    answers = read_file(make())
    for answer in answers:
        held_back = [document.title for document in answer.held_back]
        assert set(held_back) == every_document - {f"Title of {document}" for document in answer.used_document_ids}
        assert len(held_back) == len(set(held_back))
        assert ("Title of handbook" in held_back) == (answer.text is None)
        assert {document.source for document in answer.held_back} == {"confluence"}
    # The search without access rules is the same for every employee, so it is bought once for each question.
    questions = len({answer.question_id for answer in answers})
    reads_everything = [asked for asked in models.asked_of(RERANK_MODEL) if len(asked["contexts"]) == len(READERS)]
    assert len(reads_everything) == questions


def test_a_document_that_was_taken_away_is_held_back_although_the_search_without_rules_misses_it(
    make: Callable[[], Path], owner: psycopg.Connection, gateway: Gateway
) -> None:
    # Nobody may read these, and they are the best twelve for the search without access rules, which gives ten.
    crowd = [f"a_crowd_{number:02}" for number in range(12)]
    for document in crowd:
        owner.execute(
            "INSERT INTO documents VALUES (%s, 'confluence', 'folder/file', %s, 'Text.', false, 'random')",
            (document, f"The recruiter gave a phone number in {document}"),
        )
    try:
        fill_passages(owner)
        embed_passages(owner, gateway)
        after = {answer.employee_id: answer for answer in read_file(make()) if answer.removed_document_ids}["engineer"]
    finally:
        owner.execute("DELETE FROM documents WHERE id = ANY(%s)", (crowd,))
    first, *others = (document.title for document in after.held_back)
    assert first == "Title of handbook"
    assert [title.startswith("The recruiter gave") for title in others] == [True] * 10


def test_making_starter_answers_saves_the_places_in_both_searches(
    make: Callable[[], Path], client: TestClient, auth_origin: str, database_url: str, owner: psycopg.Connection
) -> None:
    # Only the handbook has words of the questions. By meaning all are the same, so the alphabet decides.
    words = starter_answers.QUESTIONS_FILE.read_text(encoding="utf-8")
    owner.execute("UPDATE passages SET words = to_tsvector('english', %s) WHERE document_id = 'handbook'", (words,))
    try:
        file = make()
    finally:
        # The next test fills it again.
        owner.execute("DELETE FROM passages WHERE document_id = 'handbook'")
    load_starter_answers(database_url, file)
    for question in {answer.question_id for answer in read_file(file)}:
        reply = client.get(f"/starter-answers/{question}", headers=signed_in(auth_origin, "engineer")).json()
        given = reply["behind"]["given"]
        assert [document["name"] for document in given] == ["D1", "D2", "D3"]
        assert {document["document_id"]: (document["by_words"], document["by_meaning"]) for document in given} == {
            "engineering_page": (None, 1),
            "handbook": (1, 2),
            "shared_page": (None, 3),
        }


def test_making_starter_answers_ignores_what_was_taken_away_in_this_database_before(
    make: Callable[[], Path], owner: psycopg.Connection
) -> None:
    """Such a line was once left by a script, and Laura Bennett's answer became "I couldn't find that"."""
    owner.execute("INSERT INTO sandbox_changes VALUES ('measure_search', 'handbook', NULL, now() + interval '1 hour')")
    assert any(answer.text for answer in read_file(make()))


def test_an_answer_that_was_cut_off_is_not_saved_as_a_starter_answer(
    make: Callable[[], Path], models: FakeModels, tmp_path: Path
) -> None:
    models.chat = lambda _: message_reply("25 da", "max_tokens")
    with pytest.raises(SystemExit, match="no whole answer"):
        make()
    assert not list(tmp_path.glob("runs/*"))


def test_loading_replaces_the_starter_answers(
    client: TestClient, auth_origin: str, database_url: str, tmp_path: Path
) -> None:
    new = FIRST.model_copy(update={"question_id": "new"})
    unknown = FIRST.model_copy(update={"question_id": "other", "employee_id": "nobody"})

    def statuses() -> list[int]:
        headers = signed_in(auth_origin, "engineer")
        return [client.get(f"/starter-answers/{one}", headers=headers).status_code for one in ("vacation", "new")]

    # All or nothing: the second line can't be saved, so the old answers stay.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        load_starter_answers(database_url, written(tmp_path / "broken.json", new, unknown))
    assert statuses() == [200, 404]
    load_starter_answers(database_url, written(tmp_path / "new.json", new))
    assert statuses() == [404, 200]
    with pytest.raises(SystemExit, match="missing.json"):
        load_starter_answers(database_url, tmp_path / "missing.json")
    assert statuses() == [404, 200]
