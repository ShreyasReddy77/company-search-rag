"""Reads the EnterpriseRAG-Bench files and hides their quirks: folder paths, repeated IDs, escaped line breaks."""

import json
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Literal, get_args

import yaml
from pydantic import AfterValidator, BaseModel, Field

Source = Literal["confluence", "fireflies", "github", "gmail", "google_drive", "hubspot", "jira", "linear", "slack"]

DOCUMENTS_ZIP = "all_documents.zip"
QUESTIONS_FILE = "questions.jsonl"
DIRECTORY_FILE = "employee_directory.yaml"

DOCUMENT_ID = re.compile(r"dsid_[0-9a-f]{32}")


class DirectoryEntry(BaseModel):
    """One person in the benchmark's employee directory."""

    name: str
    title: str
    email: str
    manager: str | None = None
    team: str


class Question(BaseModel):
    """One benchmark question with the documents needed to answer it."""

    id: str = Field(alias="question_id")
    question_type: str
    question: str
    # qst_0413 lists one ID twice, because two documents share it.
    gold_document_ids: Annotated[list[str], AfterValidator(lambda ids: list(dict.fromkeys(ids)))] = Field(
        alias="expected_doc_ids"
    )
    gold_answer: str
    answer_facts: list[str]


class Document(BaseModel):
    """One item from the company's tools. `path` is its place in the benchmark, folders included."""

    id: str
    source: Source
    path: str
    title: str
    content: str

    @property
    def folder(self) -> str:
        return self.path.rpartition("/")[0]


def make_document(document_id: str, path: str, text: str) -> Document:
    source = path.partition("/")[0]
    if source not in get_args(Source):
        raise ValueError(f"Unknown source: {path}")
    if source == "gmail":
        # Some emails hold a literal backslash-n instead of line breaks, which hides their From and To lines.
        text = text.replace("\\n", "\n")
    if source == "slack":
        # A Slack file starts with its channel name, so its only title is in the file name, after a timestamp.
        title = re.sub(r"^\d+-", "", path.rpartition("__")[2].removesuffix(".txt")).replace("-", " ")
    else:
        title = text.partition("\n")[0].lstrip("# ").strip()
    return Document.model_validate(
        {"id": document_id, "source": source, "path": path, "title": title, "content": text.replace("\x00", "")}
    )


class Benchmark:
    """The benchmark's documents, questions and employee directory, read from one folder."""

    def __init__(self, folder: Path) -> None:
        self._zip = zipfile.ZipFile(folder / DOCUMENTS_ZIP)
        # Sorted, so that a repeated ID always resolves to the same copy: the last, because qst_0413's answer is there.
        paths = sorted(name for name in self._zip.namelist() if name.endswith(".txt"))
        ids = [self._id_in(path) for path in paths]
        self._paths = dict(zip(ids, paths, strict=True))
        self.repeated_ids = {document_id for document_id, count in Counter(ids).items() if count > 1}

        lines = (folder / QUESTIONS_FILE).read_text(encoding="utf-8").splitlines()
        self.questions = [Question.model_validate(json.loads(line)) for line in lines if line]

        teams = yaml.safe_load((folder / DIRECTORY_FILE).read_text(encoding="utf-8"))["departments"]
        self.directory = [
            DirectoryEntry.model_validate({**entry, "team": team})
            for team, entries in teams.items()
            for entry in entries
        ]

    @staticmethod
    def _id_in(path: str) -> str:
        found = DOCUMENT_ID.search(path)
        if found is None:
            raise ValueError(f"No document ID in the file name: {path}")
        return found[0]

    @property
    def document_ids(self) -> list[str]:
        return list(self._paths)

    @property
    def mailboxes(self) -> set[str]:
        """Folder names under gmail/, one per mailbox owner, such as `avery_johnson`."""
        return {
            path.split("/")[1] for path in self._paths.values() if path.startswith("gmail/") and path.count("/") > 1
        }

    def document(self, document_id: str) -> Document:
        path = self._paths[document_id]
        return make_document(document_id, path, self._zip.read(path).decode("utf-8"))

    def texts(self) -> Iterator[tuple[str, str]]:
        """Every document's ID and raw text, without holding them all in memory."""
        for document_id, path in self._paths.items():
            yield document_id, self._zip.read(path).decode("utf-8")
