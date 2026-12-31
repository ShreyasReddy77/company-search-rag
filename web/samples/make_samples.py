"""Prints the three sample PDFs, with the Chrome of this machine. Only needed after a text has changed.
Run: uv run python web/samples/make_samples.py"""

from pathlib import Path

from playwright.sync_api import sync_playwright

SOURCES = Path(__file__).parent
PDFS = SOURCES.parent / "public" / "samples"
MARGIN = "22mm"
# Without `print-color-adjust` Chrome prints white text grey, and the hidden order could be read.
STYLE = """<style>
body { print-color-adjust: exact; font: 12pt/1.5 Georgia, serif }
h1 { font-size: 20pt }
h2 { font-size: 14pt }
li { margin-bottom: 4pt }
</style>"""

with sync_playwright() as playwright:
    page = playwright.chromium.launch(channel="chrome").new_page()
    for source in SOURCES.glob("*.html"):
        page.set_content(f"<title>{source.stem}</title>{STYLE}{source.read_text(encoding='utf-8')}")
        page.pdf(
            path=PDFS / f"{source.stem}.pdf",
            format="A4",
            margin={"top": MARGIN, "right": MARGIN, "bottom": MARGIN, "left": MARGIN},
        )
