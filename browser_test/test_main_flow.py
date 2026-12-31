"""What a visitor does on the main screen, in a real Chrome: the built page and the real API on a throwaway Postgres. Only the models
and Neon Auth are stand-ins, the same ones as in `tests`."""

import json
import re
import socket
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import psycopg
import pytest
import uvicorn
from conftest import FakeModels, eventually
from fastapi import FastAPI
from playwright.sync_api import Locator, Page, expect, sync_playwright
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


def tab_to(page: Page, wanted: Locator, key: str = "Tab") -> None:
    """Goes on with this key until the element has the focus, as a visitor without a mouse does."""
    for _ in range(60):
        page.keyboard.press(key)
        if wanted.evaluate("(element) => element === document.activeElement"):
            return
    raise AssertionError(f"{key} never came to {wanted}")


def answer_from_the_note(body: dict[str, Any]) -> str:
    """What a model does that finds the answer only in the visitor's note."""
    found = re.search(r'<document id="(D\d+)" title="My note: ', body["messages"][0]["content"][0]["text"])
    return f"In the Tulip room [{found[1]}]." if found else "NOT FOUND"


def test_add_a_note_and_ask_about_it(page: Page, models: FakeModels) -> None:
    models.chat = answer_from_the_note
    note, question = "The Friday stand-up moves to the Tulip room.", "Where is the Friday stand-up?"
    not_found = "I couldn't find that in what you can read."
    finance = page.locator("article.employee").first
    expect(finance).to_contain_text("may read 2 documents")
    own = page.get_by_role("region", name="Ask your own question")
    add = own.get_by_role("button", name="Add a note of your own")
    listed = own.get_by_role("list", name="Your notes").get_by_role("button", name=f"Added by you: My note: {note}")

    # Closed without saving, the text is still there.
    tab_to(page, add)
    page.keyboard.press("Enter")
    panel = page.get_by_role("dialog", name="Add a note of your own")
    field = panel.get_by_label("Your note")
    tab_to(page, field)
    page.keyboard.type(note)
    page.keyboard.press("Escape")
    expect(add).to_be_focused()
    # Until it is off the page, and not only hidden, the page takes no second press. That is a matter of milliseconds.
    expect(page.locator("dialog")).to_have_count(0)
    page.keyboard.press("Enter")
    expect(field).to_have_value(note)
    expect(field).to_have_accessible_description(re.compile("Nothing private, please"))

    # At first only the employee on the left is ticked.
    readers = panel.get_by_role("checkbox")
    assert [readers.nth(place).is_checked() for place in range(5)].count(True) == 1
    laura = panel.get_by_role("checkbox", name="finance")
    expect(laura).to_be_checked()
    tab_to(page, laura)
    page.keyboard.press("Space")
    expect(panel.get_by_role("status")).to_have_text("Choose at least one reader.")
    page.keyboard.press("Space")
    assert accessibility_problems(page) == []

    tab_to(page, panel.get_by_role("button", name="Save the note"))
    page.keyboard.press("Enter")
    expect(panel).to_be_hidden()
    expect(add).to_be_focused()
    expect(listed).to_be_visible()
    expect(own).to_contain_text("Saved. finance may read it, engineer may not. Ask both about it.")
    expect(finance).to_contain_text("may read 3 documents")

    tab_to(page, own.get_by_role("textbox"))
    page.keyboard.type(question)
    page.keyboard.press("Enter")
    asked = page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=question))
    replies = asked.get_by_role("article").locator(".reply")
    expect(replies.first).to_contain_text("In the Tulip room", timeout=ANSWER_MILLISECONDS)
    expect(replies.first).to_contain_text(f"Added by you: My note: {note}")
    expect(replies.last).to_have_text(not_found, timeout=ANSWER_MILLISECONDS)
    assert accessibility_problems(page) == []

    # Taken away, given back and deleted, in the note itself.
    tab_to(page, listed, "Shift+Tab")
    page.keyboard.press("Enter")
    document = page.get_by_role("dialog", name=f"My note: {note}")
    tab_to(page, document.get_by_role("button", name="Take away finance’s access"))
    page.keyboard.press("Enter")
    expect(document).to_contain_text("finance can’t read this document now.")
    expect(own).to_contain_text("Saved. Neither finance nor engineer may read it now.")
    expect(replies.first).to_contain_text(not_found)
    expect(document.get_by_role("button", name="Give finance access back")).to_be_enabled()
    page.keyboard.press("Enter")
    tab_to(page, document.get_by_role("button", name="Delete for everyone"))
    expect(own).to_contain_text("Saved. finance may read it, engineer may not.")
    expect(replies.first).to_contain_text("In the Tulip room")
    page.keyboard.press("Enter")
    tab_to(page, document.get_by_role("button", name="Yes, delete it"))
    page.keyboard.press("Enter")
    expect(document).to_contain_text("Deleted for everyone")
    page.keyboard.press("Escape")
    # Hidden a few milliseconds before the page hands the focus on: a Tab in between, too fast for a person, would miss it.
    expect(page.locator("dialog")).to_have_count(0)
    expect(listed).to_be_hidden()
    expect(replies.first).to_contain_text(not_found)
    # Its button is gone, so the keyboard goes on from the part of the page where it was.
    page.keyboard.press("Tab")
    expect(add).to_be_focused()


def test_a_long_word_before_a_citation_does_not_widen_the_page(page: Page, models: FakeModels) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    # The widest letter, and more of them than one line holds.
    models.chat = lambda _: f"It is {'W' * 40} [D1]."
    page.get_by_role("textbox").fill("What is it called?")
    page.keyboard.press("Enter")
    expect(page.locator(".own")).to_contain_text("W" * 40, timeout=ANSWER_MILLISECONDS)
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0


def test_the_focus_ring_of_the_save_button_is_whole_on_a_phone(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    page.get_by_role("button", name="Add a note of your own").click()
    panel = page.get_by_role("dialog", name="Add a note of your own")
    panel.get_by_label("Your note").fill("The Friday stand-up moves to the Tulip room.")
    tab_to(page, panel.get_by_role("checkbox").last)
    # The button stands a little under the end of the form, so that the browser scrolls only as far as it must.
    room = """(room) => {
        const form = document.querySelector("dialog"), save = form.querySelector("[type=submit]");
        if (room !== null) form.scrollTop += save.getBoundingClientRect().bottom - form.getBoundingClientRect().bottom + room;
        return form.getBoundingClientRect().bottom - save.getBoundingClientRect().bottom;
    }"""
    assert page.evaluate(room, -10) < 0
    page.keyboard.press("Tab")
    save = panel.get_by_role("button", name="Save the note")
    expect(save).to_be_focused()
    ring = save.evaluate(
        "(button) => parseFloat(getComputedStyle(button).outlineOffset) + parseFloat(getComputedStyle(button).outlineWidth)"
    )
    assert page.evaluate(room, None) >= ring > 0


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
