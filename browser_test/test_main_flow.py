"""What a visitor does on the main screen, in a real Chrome: the built page and the real API on a throwaway Postgres. Only the models
and Neon Auth are stand-ins, the same ones as in `tests`."""

import json
import socket
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from urllib.request import urlopen

import psycopg
import pytest
import uvicorn
from conftest import FakeModels, eventually
from fastapi import FastAPI
from playwright.sync_api import Page, expect, sync_playwright
from starlette.applications import Starlette
from starlette.routing import Mount

from company_search.answer import ANSWERING_MODEL
from company_search.llm import Gateway
from company_search.passages import embed_passages, fill_passages
from company_search.starter_answers import FILE_OF_ANSWERS, QUESTIONS_FILE, StarterAnswer, load_starter_answers

# The tiny company of `tests`, and the app that its five employees can sign in to. Run without `tests`: pytest would
# load their conftest twice.
pytest_plugins = ["conftest", "test_sign_in"]

WEB = Path(__file__).parents[1] / "web"
FIRST_QUESTION = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))[0]
# For what a model answers: the page itself waits that long.
ANSWER_MILLISECONDS = 20_000


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return int(server.getsockname()[1])


def is_up(address: str) -> bool:
    try:
        with urlopen(address):
            return True
    except OSError:
        return False


def starter_answer(employee: str, removed: list[str], text: str | None, used: list[str]) -> StarterAnswer:
    """Cites the first document it used, if it says anything."""
    return StarterAnswer(
        question_id=FIRST_QUESTION["id"],
        employee_id=employee,
        removed_document_ids=removed,
        question=FIRST_QUESTION["question"],
        text=text,
        used_document_ids=used,
        cited_numbers=[1] if text else [],
        by_words=[1] * len(used),
        by_meaning=[None] * len(used),
        held_back=[],
    )


@pytest.fixture
def api_address(
    prepared_app: FastAPI,
    owner: psycopg.Connection,
    database_url: str,
    idle_gateway: Gateway,
    models: FakeModels,
    tmp_path: Path,
) -> Iterator[str]:
    """The API with the saved answers that the page opens on. Laura's part is played by `finance`, Connor's by `engineer`."""
    models.chat = lambda _: "A stand-in answer [D1]."
    fill_passages(owner)
    embed_passages(owner, idle_gateway)
    file = tmp_path / "starter.json"
    file.write_bytes(
        FILE_OF_ANSWERS.dump_json(
            [
                starter_answer("finance", [], "It is 555-0123 [D1].", ["quote_email", "handbook"]),
                starter_answer("finance", ["quote_email"], None, ["handbook"]),
                starter_answer("engineer", [], None, ["handbook"]),
            ]
        )
    )
    load_starter_answers(database_url, file)
    port = free_port()
    # As in main.py.
    site = Starlette(routes=[Mount("/api", prepared_app)])
    server = uvicorn.Server(uvicorn.Config(site, port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert eventually(lambda: server.started)
    # The page's own host name: with another one Chrome would not send the visitor's cookie back.
    yield f"http://localhost:{port}"
    server.should_exit = True
    thread.join()


@pytest.fixture
def page_address() -> Iterator[str]:
    """The page as `npm run build` made it."""
    port = free_port()
    with subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start", "-p", str(port)], cwd=WEB) as next_js:
        address = f"http://localhost:{port}"
        try:
            assert eventually(lambda: is_up(address)), "Is the page built? cd web; npm run build"
            yield address
        finally:
            next_js.kill()


@pytest.fixture
def page(page_address: str, api_address: str) -> Iterator[Page]:
    """Opened in the Chrome of this machine, without graphics, because CI has none. Any error in its console fails the test."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome", args=["--disable-gpu", "--disable-webgl", "--disable-webgl2"]
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        errors: list[str] = []
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        # As in vercel.json: /api goes to Python.
        page.route("**/api/**", lambda route: route.continue_(url=route.request.url.replace(page_address, api_address)))
        # Not as a tag in the page, which its content security policy refuses.
        page.add_init_script(path=WEB / "node_modules/axe-core/axe.min.js")
        page.goto(page_address)
        yield page
        browser.close()
        assert errors == []


def accessibility_problems(page: Page) -> list[str]:
    """What axe is sure of: the rule and the element."""
    found = page.evaluate("axe.run()")
    # Otherwise an axe that looked at nothing would pass.
    assert found["passes"]
    return [f"{rule['id']}: {node['html']}" for rule in found["violations"] for node in rule["nodes"]]


def test_open_take_away_access_ask_twice(page: Page, models: FakeModels) -> None:
    laura = page.locator("article.employee").first
    expect(laura).to_contain_text("555-0123")

    # With the mouse: the big button stands right under this link.
    laura.get_by_role("button", name="Confluence: Title of quote_email").click()
    document = page.get_by_role("dialog", name="Title of quote_email")
    document.get_by_role("button", name="Delete for everyone").hover()
    assert accessibility_problems(page) == []
    document.get_by_role("button", name="Close").click()
    expect(document).to_be_hidden()

    behind = page.get_by_role("button", name="Behind the answer (demo only)")
    behind.click()
    panel = page.get_by_role("dialog", name="Behind the answer")
    expect(panel).to_contain_text("Title of quote_email cited")
    assert accessibility_problems(page) == []
    panel.get_by_role("button", name="Close").click()
    expect(panel).to_be_hidden()
    expect(behind).to_be_focused()

    page.get_by_role("button", name="Take away finance’s access").click()
    expect(laura).to_contain_text("I couldn't find that")
    expect(laura).not_to_contain_text("555-0123")
    give_back = page.get_by_role("button", name="Give finance access back")
    expect(give_back).to_be_focused()

    give_back.click()
    expect(laura).to_contain_text("555-0123")
    # All of that came from saved answers.
    assert models.asked_of(ANSWERING_MODEL) == []

    for question in ("How many vacation days are there?", "And who said so?"):
        page.get_by_role("textbox").fill(question)
        page.keyboard.press("Enter")
        asked = page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=question))
        expect(asked.get_by_role("article")).to_contain_text(["A stand-in answer"] * 2, timeout=ANSWER_MILLISECONDS)

    assert accessibility_problems(page) == []


def test_keyboard_focus_stays_above_the_big_button(page: Page) -> None:
    # So small that the answers go under the button, as a long one does on a big screen.
    page.set_viewport_size({"width": 360, "height": 480})
    employees = page.locator("article.employee")
    expect(employees.first).to_contain_text("555-0123")
    stops = employees.locator("select, button")
    assert stops.count() == 4
    stops.first.focus()
    for place in range(stops.count()):
        expect(stops.nth(place)).to_be_focused()
        covered = page.evaluate(
            """() => {
                const { left, top, bottom, width } = document.activeElement.getBoundingClientRect();
                const seen = [top + 1, bottom - 1].map((y) => document.elementFromPoint(left + width / 2, y));
                return seen.filter((one) => !document.activeElement.contains(one)).map((one) => one?.outerHTML ?? "off the screen");
            }"""
        )
        assert covered == [], stops.nth(place).inner_text()
        page.keyboard.press("Tab")
