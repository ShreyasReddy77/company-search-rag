"""The limits that the page repeats from the server, so that it can warn before a request is refused."""

import json
import re
from pathlib import Path

from company_search import api, audit_log, caps, dataset, visitor_documents

PAGE = Path(__file__).parents[1] / "web" / "app"
# In the page's code each one has a comment above it that names our file.
COPY = re.compile(r"As in \w+\.py\b.*\n(?:export )?const (\w+) = (.*);")


def test_the_page_has_the_same_limits_as_the_server() -> None:
    copied = dict(found for file in PAGE.glob("*.ts*") for found in COPY.findall(file.read_text(encoding="utf-8")))
    # The page only looks for the one character that is needed; a NUL never gets into its box.
    seen = api.SOMETHING_TO_SEE.removeprefix(r"^[^\x00]*").removesuffix(r"[^\x00]*$")
    assert copied == {
        "ANSWERS_A_DAY": str(caps.ANSWERS_PER_VISITOR),
        "LISTED_ENTRIES": str(audit_log.LISTED_ENTRIES),
        "LONGEST_NOTE": str(visitor_documents.MAX_NOTE_LENGTH),
        "LONGEST_QUESTION": str(api.MAX_QUESTION_LENGTH),
        "PLANTED_ID": json.dumps(dataset.PLANTED_ID),
        "SOMETHING_TO_SEE": f"/{seen}/u",
    }
