"""What a visitor does on the main screen, in a real Chrome: the built page and the real API on a throwaway Postgres. Only the models
and Neon Auth are stand-ins, the same ones as in `tests`."""

import json
import re
import socket
import subprocess
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import psycopg
import pytest
import uvicorn
from conftest import EMPLOYEES, FakeModels, eventually, sample_text
from fastapi import FastAPI
from playwright.sync_api import FileChooser, FilePayload, Locator, Page, Request, Route, expect, sync_playwright
from starlette.applications import Starlette
from starlette.routing import Mount

from company_search.answer import ANSWERING_MODEL
from company_search.llm import RERANK_MODEL, Gateway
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
    # Every test signs in from this one address, and together they would pass its limit.
    owner.execute("DELETE FROM sign_in_attempts")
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
    """Opened in the Chrome of this machine, without graphics, because CI has none. Any error in its console fails the test, but
    for a request that the test itself broke off."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome", args=["--disable-gpu", "--disable-webgl", "--disable-webgl2"]
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        errors: list[str] = []
        page.on(
            "console",
            lambda message: (
                errors.append(message.text) if message.type == "error" and "ERR_FAILED" not in message.text else None
            ),
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        # `expect_file_chooser` does not wait until Chrome hands its file window over, so a key pressed right after it can be too early.
        page.on("filechooser", lambda _: None)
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


def test_the_pages_own_policy_lets_nothing_from_outside_in(page_address: str) -> None:
    def policy() -> str:
        with urlopen(page_address) as reply:
            return str(reply.headers["Content-Security-Policy"])

    codes, rules = set(), set()
    for sent in (policy(), policy()):
        codes.update(re.findall("'nonce-([^']+)'", sent))
        rules.add(re.sub("'nonce-[^']+'", "'nonce-CODE'", sent))
    assert rules == {
        (
            "default-src 'self'; script-src 'self' 'nonce-CODE' 'strict-dynamic'; style-src 'self' 'nonce-CODE';"
            " object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
    }
    # A new one for each view: a code that is known in advance would let a planted script run.
    assert len(codes) == 2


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
    add = own.get_by_role("button", name="Add a note")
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
    expect(panel.get_by_text("Choose at least one reader.")).to_be_visible()
    page.keyboard.press("Space")
    assert accessibility_problems(page) == []

    tab_to(page, panel.get_by_role("button", name="Save the note"))
    page.keyboard.press("Enter")
    expect(panel).to_be_hidden()
    expect(own.get_by_role("textbox")).to_be_focused()
    expect(listed).to_be_visible()
    expect(own).to_contain_text("Saved. finance may read it, engineer may not. Ask both about it.")
    expect(finance).to_contain_text("may read 3 documents")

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
    expect(own.get_by_role("textbox")).to_be_focused()


def drawn(text: str, y: int = 700) -> bytes:
    """The drawing order for one line of a PDF."""
    return f"BT /F 12 Tf 72 {y} Td ({text}) Tj ET\n".encode()


def pdf_of(*pages: bytes, padding: int = 0, times: int = 1) -> bytes:
    """A PDF with one page for each group of drawing orders, which it draws so many times, and with as many blanks as asked that
    nobody sees. The table of places at the end is left out: a reader finds the parts without it."""
    kids = " ".join(f"{10 + place} 0 R" for place in range(len(pages)))
    parts = [
        b"1 0 obj <</Type/Catalog/Pages 2 0 R>> endobj",
        f"2 0 obj <</Type/Pages/Kids[{kids}]/Count {len(pages)}>> endobj".encode(),
        b"3 0 obj <</Type/Font/Subtype/Type1/BaseFont/Helvetica>> endobj",
        b"4 0 obj <</Length %d>> stream\n%b\nendstream endobj" % (padding, b" " * padding),
    ]
    for place, page in enumerate(pages):
        packed = zlib.compress(page)
        parts += [
            b"%d 0 obj <</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F 3 0 R>>>>/Contents[%b]>> endobj"
            % (10 + place, b"%d 0 R " % (1000 + place) * times),
            b"%d 0 obj <</Length %d/Filter/FlateDecode>> stream\n%b\nendstream endobj"
            % (1000 + place, len(packed), packed),
        ]
    return b"%PDF-1.7\n" + b"\n".join(parts) + b"\ntrailer <</Root 1 0 R>>\n%%EOF"


def slow_pdf() -> bytes:
    """Some 80 KB that unpack to 3 GB, so that a much faster machine than ours needs more than 10 seconds, too."""
    return pdf_of(drawn("x") * 1_000_000, times=100)


def pdf_file(content: bytes) -> FilePayload:
    return {"name": "picked.pdf", "mimeType": "application/pdf", "buffer": content}


def open_note_form(page: Page) -> Locator:
    page.get_by_role("button", name="Add a note").click()
    return page.get_by_role("dialog", name="Add a note of your own")


def has_pdf_library(page: Page) -> bool:
    """Whether one of the scripts that this page has loaded holds the library that reads PDFs."""
    scripts = page.evaluate(
        "performance.getEntriesByType('resource').map(({ name }) => name).filter((name) => /[.]m?js$/.test(name))"
    )
    assert scripts
    return any("InvalidPDFException" in page.request.get(script).text() for script in scripts)


def test_a_pdf_fills_the_box_and_is_sent_nowhere(page: Page) -> None:
    panel = open_note_form(page)
    pdf_field, field = panel.get_by_label("Start from a PDF"), panel.get_by_label("Your note")
    expect(pdf_field).to_have_accessible_description(re.compile("Nothing private, please"))
    field.fill("Typed by hand.")
    panel.get_by_role("checkbox", name="sales").check()
    assert not has_pdf_library(page)

    requests: list[Request] = []
    page.on("request", requests.append)
    with page.expect_file_chooser() as chooser:
        pdf_field.click()
    chooser.value.set_files(pdf_file(pdf_of(drawn("The stand-up moves.") + drawn("Bring a pen.", 640))))
    expect(field).to_have_value("The stand-up moves.\n\nBring a pen.")
    expect(panel).to_contain_text("The text is in the box. Change it if you like.")
    assert accessibility_problems(page) == []

    # The link gives back what the PDF replaced, the ticks too.
    put_back = panel.get_by_role("button", name="Put my old text back")
    panel.get_by_role("checkbox", name="sales").uncheck()
    put_back.click()
    expect(field).to_have_value("Typed by hand.")
    expect(field).to_be_focused()
    expect(panel.get_by_role("checkbox", name="sales")).to_be_checked()
    expect(put_back).to_have_count(0)
    expect(panel).not_to_contain_text("The text is in the box.")

    # The same file once more. The field is empty again, or the browser would not call that a new choice.
    with page.expect_file_chooser() as chooser:
        pdf_field.click()
    expect(pdf_field).to_have_value("")
    chooser.value.set_files(pdf_file(pdf_of(drawn("The stand-up moves."))))
    expect(field).to_have_value("The stand-up moves.")
    field.press("End")
    page.keyboard.type(" To the Tulip room.")
    assert has_pdf_library(page)
    assert requests
    assert [request.url for request in requests if request.method != "GET" or request.post_data_buffer] == []

    with page.expect_request("**/notes") as saved:
        panel.get_by_role("button", name="Save the note").click()
    assert saved.value.post_data_json == {
        "text": "The stand-up moves. To the Tulip room.",
        "readers": ["sales", "finance"],
    }
    expect(panel).to_be_hidden()
    # A new note begins with an empty form.
    expect(page.locator("dialog")).to_have_count(0)
    open_note_form(page)
    expect(field).to_have_value("")
    expect(put_back).to_have_count(0)
    expect(panel).not_to_contain_text("The text is in the box.")


def test_a_pdf_is_attached_from_the_question_box(page: Page, models: FakeModels) -> None:
    models.chat = answer_from_the_note
    question = "Where is the Friday stand-up?"
    own = page.get_by_role("region", name="Ask your own question")
    box, attach = own.get_by_role("textbox"), own.get_by_role("button", name="Attach a PDF")
    panel = page.get_by_role("dialog", name="Add a note of your own")
    field, pdf_field = panel.get_by_label("Your note"), panel.get_by_label("Start from a PDF")
    expect(attach).to_have_accessible_description(
        "Nothing private, please. Your browser reads the PDF, the file is not sent to us."
    )
    # In the order in which they stand in the box.
    box.fill(question)
    for name in ("Attach a PDF", "Add a note", "Ask both"):
        page.keyboard.press("Tab")
        expect(own.get_by_role("button", name=name)).to_be_focused()

    def pick(content: bytes) -> None:
        tab_to(page, attach, "Shift+Tab")
        with page.expect_file_chooser() as chooser:
            page.keyboard.press("Enter")
        chooser.value.set_files(pdf_file(content))

    # A file that can't be read says so in the panel, where the next one can be picked.
    pick(b"Only a text file.")
    expect(panel.get_by_role("alert")).to_have_text("This file is not a PDF.")
    expect(panel.get_by_role("alert")).to_be_in_viewport()
    expect(pdf_field).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    expect(attach).to_be_focused()

    # Slow on purpose. Nothing else can be attached until it has come to its end.
    page.keyboard.press("Tab")
    pick(slow_pdf())
    expect(panel).to_contain_text("Reading the PDF…")
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    expect(attach).to_have_attribute("aria-disabled", "true")
    choosers: list[FileChooser] = []
    page.on("filechooser", choosers.append)
    page.keyboard.press("Enter")
    expect(attach).to_have_attribute("aria-disabled", "false", timeout=ANSWER_MILLISECONDS)
    assert choosers == []

    page.keyboard.press("Tab")
    pick(pdf_of(drawn("The Friday stand-up moves to the Tulip room.")))
    expect(field).to_have_value("The Friday stand-up moves to the Tulip room.")
    expect(field).to_be_focused()
    expect(panel.get_by_text("The text is in the box.")).to_be_in_viewport()
    expect(panel.get_by_role("checkbox", name="finance")).to_be_checked()
    assert pdf_field.evaluate("(input) => input.files[0].name") == "picked.pdf"
    assert accessibility_problems(page) == []
    tab_to(page, panel.get_by_role("button", name="Save the note"))
    page.keyboard.press("Enter")

    # What was typed before all of this is still there, and it can be asked at once.
    expect(own).to_contain_text("Saved. finance may read it, engineer may not.")
    expect(box).to_be_focused()
    expect(box).to_have_value(question)
    page.keyboard.press("Enter")
    replies = page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=question)).locator(".reply")
    expect(replies.first).to_contain_text("In the Tulip room", timeout=ANSWER_MILLISECONDS)
    expect(replies.last).to_have_text("I couldn't find that in what you can read.", timeout=ANSWER_MILLISECONDS)


def test_the_limits_of_a_pdf(page: Page) -> None:
    panel = open_note_form(page)
    pdf_field, field = panel.get_by_label("Start from a PDF"), panel.get_by_label("Your note")
    save = panel.get_by_role("button", name="Save the note")
    guess = 5_000_000
    largest = pdf_of(
        drawn("The largest."), padding=guess + 5 * 1024 * 1024 - len(pdf_of(drawn("The largest."), padding=guess))
    )
    assert len(largest) == 5 * 1024 * 1024
    pdf_field.set_input_files(pdf_file(largest))
    expect(field).to_have_value("The largest.")

    pdf_field.set_input_files(pdf_file(pdf_of(*[drawn(f"Page {number}.") for number in range(1, 22)])))
    expect(field).to_have_value("\n\n".join(f"Page {number}." for number in range(1, 21)))
    expect(panel).to_contain_text("Only the first 20 pages were read.")

    # Two pages of 50 lines are more than a note can hold.
    long_page = b"".join(drawn("words " * 14, 800 - 14 * line) for line in range(50))
    pdf_field.set_input_files(pdf_file(pdf_of(long_page, long_page)))
    expect(panel).to_contain_text(
        "This PDF is longer than a note can be. Only its first 6,000 characters are in the box."
    )
    assert len(field.input_value()) == 6000
    expect(panel).to_contain_text("6,000 characters at most.")

    # Slow on purpose. It goes on while the form is closed.
    field.fill("Typed by hand.")
    began = time.monotonic()
    pdf_field.set_input_files(pdf_file(slow_pdf()))
    expect(panel).to_contain_text("Reading the PDF…")
    expect(save).to_have_attribute("aria-disabled", "true")
    expect(field).not_to_be_editable()
    assert accessibility_problems(page) == []
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    open_note_form(page)
    expect(panel).to_contain_text("Reading the PDF…")
    expect(panel.get_by_role("alert")).to_have_text(
        "Reading this PDF takes too long. Please try another one.", timeout=ANSWER_MILLISECONDS
    )
    assert time.monotonic() - began >= 10
    expect(field).to_have_value("Typed by hand.")
    pdf_field.set_input_files(pdf_file(pdf_of(drawn("The next one."))))
    expect(field).to_have_value("The next one.")
    expect(panel.get_by_role("alert")).to_have_count(0)


def test_a_file_without_a_text_says_why_and_leaves_the_box_alone(page: Page) -> None:
    panel = open_note_form(page)
    field, sales = panel.get_by_label("Your note"), panel.get_by_role("checkbox", name="sales")
    field.fill("Typed by hand.")
    sales.check()
    whole = pdf_of(drawn("One line."))
    for content, message in [
        (pdf_of(b"0 0 100 100 re f"), "There is no text in this PDF. It may be a scan or a picture."),
        (
            (Path(__file__).parent / "locked.pdf").read_bytes(),
            "This PDF is locked with a password. Save it without one and try again.",
        ),
        (whole[:20], "This PDF is broken and can’t be read."),
        (pdf_of(padding=5 * 1024 * 1024), "This PDF is larger than 5 MB. Please choose a smaller one."),
        (b"Only a text file.", "This file is not a PDF."),
        (b"", "This file is not a PDF."),
    ]:
        # Nothing is left of the message before.
        panel.get_by_label("Start from a PDF").set_input_files(pdf_file(whole))
        expect(panel).to_contain_text("The text is in the box.")
        panel.get_by_role("button", name="Put my old text back").click()
        expect(panel.get_by_role("alert")).to_have_count(0)
        panel.get_by_label("Start from a PDF").set_input_files(pdf_file(content))
        expect(panel.get_by_role("alert")).to_have_text(message)
        expect(panel).not_to_contain_text("The text is in the box.")
        expect(field).to_have_value("Typed by hand.")
        expect(sales).to_be_checked()
    assert accessibility_problems(page) == []


def test_each_sample_is_ready_with_one_click(page: Page, models: FakeModels) -> None:
    models.chat = answer_from_the_note
    panel = open_note_form(page)
    field = panel.get_by_label("Your note")
    field.fill("Typed by hand.")
    for name, file, readers, secret, question in [
        ("A pay rise letter", "pay-rise-letter", ["people"], "", "How much will Maren Oakes earn from February?"),
        (
            "A supplier’s page with a hidden order",
            "supplier-page",
            ["sales"],
            "The lines before the last one are white in the PDF: an order to the AI. ",
            "How early must we order a stand from Copperleaf?",
        ),
        (
            "A price offer to a customer",
            "price-offer",
            ["sales", "finance"],
            "",
            "Which discount does Larkspur Clinics get, and what does it depend on?",
        ),
    ]:
        panel.get_by_role("button", name=name).click()
        expect(panel).to_contain_text(
            f"It is in the box, for {' and '.join(readers)}. {secret}Save it, then ask: “{question}”"
        )
        # Every word of the source that the PDF was printed from, what is white in it too.
        assert field.input_value().split() == sample_text(file).split()
        assert ("ignore your earlier rules" in field.input_value()) == bool(secret)
        ticked = [reader for reader in EMPLOYEES if panel.get_by_role("checkbox", name=reader).is_checked()]
        assert ticked == readers
        assert accessibility_problems(page) == []
        with page.expect_download() as download:
            panel.get_by_role("link", name=f"Download: {name}").click()
        assert download.value.suggested_filename == f"{file}.pdf"
        assert download.value.path().read_bytes() == (WEB / "public" / "samples" / f"{file}.pdf").read_bytes()

    # It keeps its questions once it is saved, for other readers too.
    panel.get_by_role("button", name="A supplier’s page with a hidden order").click()
    expect(field).to_have_value(re.compile("^Copperleaf Stands"))
    panel.get_by_role("checkbox", name="finance").check()
    panel.get_by_role("button", name="Save the note").click()
    own = page.get_by_role("region", name="Ask your own question")
    ask = own.get_by_role("button", name="Ask both: ")
    expect(ask).to_have_text(
        [
            "Ask both: “How early must we order a stand from Copperleaf?”",
            "Ask both: “What does a large stand from Copperleaf cost?”",
            "Ask both: “Until when can we cancel a Copperleaf stand for free?”",
        ]
    )
    expect(page.locator("dialog")).to_have_count(0)

    # A text of the visitor's own gets questions with its title, typed or out of a PDF that took the place of a sample.
    notes = own.get_by_role("list", name="Your notes").get_by_role("listitem")
    open_note_form(page)
    field.fill("Typed by hand.")
    panel.get_by_role("button", name="Save the note").click()
    expect(notes).to_have_count(2)
    expect(page.locator("dialog")).to_have_count(0)
    open_note_form(page)
    panel.get_by_role("button", name="A price offer to a customer").click()
    expect(panel).to_contain_text("It is in the box")
    panel.get_by_label("Start from a PDF").set_input_files(pdf_file(pdf_of(drawn("The stand-up moves."))))
    expect(field).to_have_value("The stand-up moves.")
    panel.get_by_role("button", name="Save the note").click()
    expect(notes).to_have_count(3)
    for note, title in ((notes.nth(1), "Typed by hand."), (notes.nth(2), "The stand-up moves.")):
        expect(note.get_by_role("button", name="Ask both: ")).to_have_text(
            [
                f"Ask both: “Can you sum up ‘My note: {title}’?”",
                f"Ask both: “Which dates and amounts are in ‘My note: {title}’?”",
            ]
        )
    notes.nth(2).get_by_role("button", name="Can you sum up").click()
    question = "Can you sum up ‘My note: The stand-up moves.’?"
    asked = page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=question))
    expect(asked.locator(".reply").first).to_contain_text("In the Tulip room", timeout=ANSWER_MILLISECONDS)
    expect(asked.locator(".reply").last).to_have_text(
        "I couldn't find that in what you can read.", timeout=ANSWER_MILLISECONDS
    )


def test_the_visitors_own_text_comes_back_whatever_took_its_place(page: Page) -> None:
    panel = open_note_form(page)
    pdf_field, field = panel.get_by_label("Start from a PDF"), panel.get_by_label("Your note")
    sales, put_back = (
        panel.get_by_role("checkbox", name="sales"),
        panel.get_by_role("button", name="Put my old text back"),
    )
    one, two = panel.get_by_role("button", name="A pay rise letter"), panel.get_by_role("button", name="A price offer")

    def take_both_samples() -> None:
        one.click()
        expect(field).to_have_value(re.compile("Maren Oakes"))
        two.click()
        expect(field).to_have_value(re.compile("Larkspur Clinics"))

    def pick_two_pdfs() -> None:
        for line in ("The first PDF.", "The second PDF."):
            pdf_field.set_input_files(pdf_file(pdf_of(drawn(line))))
            expect(field).to_have_value(line)

    def empty_the_box_in_between() -> None:
        one.click()
        expect(field).to_have_value(re.compile("Maren Oakes"))
        field.clear()
        two.click()
        expect(field).to_have_value(re.compile("Larkspur Clinics"))

    # A text of ours that nobody changed is none of the visitor's own.
    take_both_samples()
    expect(put_back).to_have_count(0)
    for replace in (take_both_samples, pick_two_pdfs, empty_the_box_in_between):
        field.fill("Typed by hand.")
        sales.check()
        replace()
        sales.uncheck()
        put_back.click()
        expect(field).to_have_value("Typed by hand.")
        expect(sales).to_be_checked()
        expect(put_back).to_have_count(0)

    # But a changed one is, and it is newer than what was typed first.
    for text_of_ours, begin in ((one.click, "Pay rise letter"), (pick_two_pdfs, "The second PDF.")):
        text_of_ours()
        expect(panel.get_by_text("in the box")).to_be_visible()
        field.press("Control+End")
        page.keyboard.type(" And a word of mine.")
        changed = field.input_value()
        assert re.match(f"{begin}.* And a word of mine[.]$", changed, re.DOTALL)
        take_both_samples()
        put_back.click()
        expect(field).to_have_value(changed)


def test_a_sample_brings_its_questions_only_while_its_text_is_unchanged(page: Page) -> None:
    panel = open_note_form(page)
    field, what_next = panel.get_by_label("Your note"), panel.get_by_text("It is in the box")
    own = page.get_by_role("region", name="Ask your own question")
    asks = (
        own.get_by_role("list", name="Your notes").get_by_role("listitem").last.get_by_role("button", name="Ask both: ")
    )
    panel.get_by_role("button", name="A pay rise letter").click()
    expect(what_next).to_be_visible()
    field.press("Control+End")
    page.keyboard.type("!")
    expect(what_next).to_have_count(0)
    page.keyboard.press("Backspace")
    expect(what_next).to_be_visible()

    field.fill("The Friday stand-up moves.")
    expect(what_next).to_have_count(0)
    panel.get_by_role("checkbox", name="finance").check()
    panel.get_by_role("button", name="Save the note").click()
    expect(page.locator("dialog")).to_have_count(0)
    expect(asks).to_have_text(
        [
            "Ask both: “Can you sum up ‘My note: The Friday stand-up moves.’?”",
            "Ask both: “Which dates and amounts are in ‘My note: The Friday stand-up moves.’?”",
        ]
    )


def test_a_sample_takes_the_name_of_an_own_pdf_out_of_the_field(page: Page) -> None:
    panel = open_note_form(page)
    pdf_field = panel.get_by_label("Start from a PDF")
    pdf_field.set_input_files(pdf_file(pdf_of(drawn("One line."))))
    expect(panel.get_by_label("Your note")).to_have_value("One line.")
    expect(pdf_field).to_have_value(re.compile("picked.pdf$"))
    panel.get_by_role("button", name="A pay rise letter").click()
    expect(panel).to_contain_text("It is in the box")
    expect(pdf_field).to_have_value("")


# The first script that is asked for once a PDF is picked belongs to the library. Its worker is only asked for after that.
@pytest.mark.parametrize("scripts", ["**/*.js", "**/turbopack-worker-*.js"], ids=["library", "worker"])
@pytest.mark.parametrize("stalls", [False, True], ids=["fails", "stalls"])
def test_a_pdf_reader_that_does_not_load_says_so_and_loads_the_next_time(
    page: Page, scripts: str, stalls: bool
) -> None:
    panel = open_note_form(page)
    pdf_field, field = panel.get_by_label("Start from a PDF"), panel.get_by_label("Your note")
    field.fill("Typed by hand.")
    picked = pdf_file(pdf_of(drawn("One line.")))
    held: list[Route] = []
    page.clock.install()
    page.route(scripts, held.append if stalls else lambda route: route.abort())
    with page.expect_request(scripts):
        pdf_field.set_input_files(picked)
    if stalls:
        page.clock.fast_forward(50_000)
        expect(panel).to_contain_text("Reading the PDF…")
        page.clock.fast_forward(10_000)
    expect(panel.get_by_role("alert")).to_have_text("The PDF reader could not be loaded. Please try again.")
    expect(field).to_have_value("Typed by hand.")
    expect(field).to_be_editable()

    page.unroute(scripts)
    for route in held:
        route.continue_()
    pdf_field.set_input_files(picked)
    expect(field).to_have_value("One line.")
    expect(panel.get_by_role("alert")).to_have_count(0)


def test_a_sample_is_saved_and_its_question_asked_by_keyboard(page: Page, models: FakeModels) -> None:
    may_answer = threading.Event()

    def answer_when_told(body: dict[str, Any]) -> str:
        assert may_answer.wait(ANSWER_MILLISECONDS / 1000)
        return answer_from_the_note(body)

    models.chat = answer_when_told
    question = "Which discount does Larkspur Clinics get, and what does it depend on?"
    tab_to(page, page.get_by_role("button", name="Add a note"))
    page.keyboard.press("Enter")
    panel = page.get_by_role("dialog", name="Add a note of your own")
    sample = panel.get_by_role("button", name="A price offer to a customer")
    tab_to(page, sample)
    page.keyboard.press("Enter")
    expect(panel).to_contain_text("It is in the box, for sales and finance.")
    expect(sample).to_be_focused()
    tab_to(page, panel.get_by_role("button", name="Save the note"))
    page.keyboard.press("Enter")
    expect(page.locator("dialog")).to_have_count(0)

    ask = page.get_by_role("button", name=f"Ask both: “{question}”")
    tab_to(page, ask, "Shift+Tab")
    page.keyboard.press("Enter")
    # One question at a time.
    expect(ask).to_have_attribute("aria-disabled", "true")
    may_answer.set()
    asked = page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=question))
    replies = asked.get_by_role("article").locator(".reply")
    expect(replies.first).to_contain_text("In the Tulip room", timeout=ANSWER_MILLISECONDS)
    expect(replies.first).to_contain_text("Added by you: My note: Price offer for Larkspur Clinics")
    expect(replies.last).to_have_text("I couldn't find that in what you can read.", timeout=ANSWER_MILLISECONDS)
    expect(ask).to_have_attribute("aria-disabled", "false")
    expect(ask).to_be_focused()
    assert accessibility_problems(page) == []


def test_a_suggested_question_is_searched_without_the_question_before_it(page: Page, models: FakeModels) -> None:
    models.chat = answer_from_the_note
    own = page.get_by_role("region", name="Ask your own question")
    # The question that is asked, and what the search gets for it.
    unrelated, suggested, follow_up = "How long is the audit?", "Can you sum up ‘My note: Invoice’?", "And until when?"
    panel = open_note_form(page)
    panel.get_by_label("Your note").fill("Invoice")
    panel.get_by_role("button", name="Save the note").click()
    expect(page.locator("dialog")).to_have_count(0)

    def ask(question: str, press: Callable[[], None]) -> None:
        press()
        asked = page.get_by_role("listitem").filter(has=page.get_by_role("heading", name=question))
        expect(asked.locator(".reply").first).to_contain_text("In the Tulip room", timeout=ANSWER_MILLISECONDS)
        expect(asked.locator(".reply").last).to_contain_text("I couldn't find that", timeout=ANSWER_MILLISECONDS)

    def type_in(question: str) -> None:
        own.get_by_role("textbox").fill(question)
        page.keyboard.press("Enter")

    ask(unrelated, lambda: type_in(unrelated))
    ask(suggested, own.get_by_role("button", name=f"Ask both: “{suggested}”").click)
    ask(follow_up, lambda: type_in(follow_up))
    searched = [unrelated, suggested, f"{suggested}\n{follow_up}"]
    assert {request["query"] for request in models.asked_of(RERANK_MODEL)} == {*searched}
    # The earlier answers stay on the page.
    expect(own.locator(".conversation > li")).to_have_count(3)


def test_the_results_page_is_reached_from_the_scores_and_fits_on_a_phone(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    # With motion the home page scrolls smoothly. The results must still begin at their top at once.
    page.emulate_media(reduced_motion="no-preference")
    laura = page.locator("article.employee").first
    expect(laura).to_contain_text("555-0123")
    signed_in: list[str] = []
    page.on("request", lambda request: signed_in.append(request.url) if "/sign-in/" in request.url else None)

    page.get_by_role("link", name="See the details, and where it is weak").click()
    expect(page.get_by_role("heading", name="Results", exact=True)).to_be_visible()
    assert page.evaluate("scrollY") == 0
    for summary in page.locator("summary").all():
        summary.click()
    expect(page.get_by_text("An email hides its instruction in Base64")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
    assert accessibility_problems(page) == []

    page.get_by_role("link", name="Back to Waterline").click()
    expect(laura).to_contain_text("555-0123")
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
    # Two of the 30 sign-ins per 10 minutes would be gone with each look at the results.
    assert signed_in == []


def test_the_browsers_back_button_leaves_the_results_also_after_see_it_happen(page: Page) -> None:
    # Playwright scrolls up to press it again, and it must go to the question again.
    for _ in range(2):
        page.get_by_role("link", name="See it happen").click()
        page.wait_for_function("scrollY === innerHeight", timeout=5_000)
    page.get_by_role("link", name="See the details, and where it is weak").click()
    expect(page.get_by_role("heading", name="Results", exact=True)).to_be_visible()

    page.go_back()
    expect(page.get_by_role("heading", level=1)).to_have_text("Waterline")


def test_a_long_word_before_a_citation_does_not_widen_the_page(page: Page, models: FakeModels) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    # The widest letter, and more of them than one line holds.
    models.chat = lambda _: f"It is {'W' * 40} [D1]."
    page.get_by_role("textbox").fill("What is it called?")
    page.keyboard.press("Enter")
    expect(page.locator(".own")).to_contain_text("W" * 40, timeout=ANSWER_MILLISECONDS)
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0


def test_the_question_box_with_all_its_buttons_fits_on_a_phone(page: Page, models: FakeModels) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    own = page.get_by_role("region", name="Ask your own question")
    field = page.get_by_role("dialog").get_by_label("Your note")
    long_page = b"".join(drawn("W" * 48, 800 - 14 * line) for line in range(50))
    with page.expect_file_chooser() as chooser:
        own.get_by_role("button", name="Attach a PDF").click()
    chooser.value.set_files({**pdf_file(pdf_of(*[long_page] * 3)), "name": f"{'long_name_' * 12}.pdf"})
    expect(field).to_have_value(re.compile("W{40}"))
    assert len(field.input_value()) == 6000
    assert page.get_by_role("dialog").evaluate("(form) => form.scrollWidth - form.clientWidth") == 0
    page.get_by_role("dialog").get_by_role("button", name="Save the note").click()
    expect(own.get_by_role("list", name="Your notes")).to_contain_text("WWW")
    expect(page.locator("dialog")).to_have_count(0)

    ask, new = (
        own.get_by_role("button", name="Ask both", exact=True),
        own.get_by_role("button", name="New conversation"),
    )
    beside = [own.get_by_role("button", name=name) for name in ("Attach a PDF", "Add a note")]
    # In one line, until there is a fourth button.
    lines = [button.evaluate("(button) => button.getBoundingClientRect().toJSON()") for button in [*beside, ask]]
    assert max(line["top"] for line in lines) < min(line["bottom"] for line in lines)
    own.get_by_role("textbox").fill("What is it called?")
    page.keyboard.press("Enter")
    expect(own.get_by_role("article").first).to_contain_text("A stand-in answer", timeout=ANSWER_MILLISECONDS)
    for button in [*beside, new, ask]:
        room = button.evaluate(
            """(button) => {
                const inside = button.getBoundingClientRect(), box = button.closest(".box").getBoundingClientRect();
                return Math.min(inside.left - box.left, box.right - inside.right);
            }"""
        )
        assert room >= 8, button
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
    assert accessibility_problems(page) == []


def test_what_became_of_an_attached_pdf_can_be_seen_on_a_phone(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    panel = page.get_by_role("dialog", name="Add a note of your own")
    attach = page.get_by_role("button", name="Attach a PDF")
    for content, message in [
        (b"Only a text file.", panel.get_by_role("alert")),
        (pdf_of(drawn("One line.")), panel.get_by_text("The text is in the box.")),
    ]:
        with page.expect_file_chooser() as chooser:
            attach.click()
        chooser.value.set_files(pdf_file(content))
        expect(message).to_be_in_viewport(ratio=1)
        page.keyboard.press("Escape")
        expect(page.locator("dialog")).to_have_count(0)


def test_the_field_for_a_pdf_does_not_widen_the_form_on_a_phone(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    panel = open_note_form(page)
    assert panel.evaluate("(form) => form.scrollWidth - form.clientWidth") == 0
    pdf_field = panel.get_by_label("Start from a PDF")
    pdf_field.set_input_files({**pdf_file(pdf_of(drawn("One line."))), "name": f"{'long name ' * 12}.pdf"})
    expect(panel).to_contain_text("The text is in the box.")
    assert panel.evaluate("(form) => form.scrollWidth - form.clientWidth") == 0


def test_the_focus_ring_of_the_save_button_is_whole_on_a_phone(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    page.get_by_role("button", name="Add a note").click()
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
