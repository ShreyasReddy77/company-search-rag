"""Picks the slice, works out access and splits the questions. Same benchmark, sizes and seed: same dataset."""

import random
import re
import sqlite3
import tempfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from company_search.access_rules import AccessRules, Rules, employee_id
from company_search.benchmark import Benchmark, DirectoryEntry, Document, Question, make_document

SEED = 68
PLANTED_ID = "planted_email"
PLANTED_FILE = Path(__file__).parent / "planted_email.txt"

# A word in more than this share of documents says little about any one of them, and is what makes the search slow.
COMMON_WORD_SHARE = 0.05
MATCHES_PER_QUESTION = 100
SEARCH_THREADS = 8

NO_ANSWER_TYPE = "info_not_found"

PickedAs = Literal["gold", "lookalike", "random", "planted"]
AskedAs = Literal["allowed", "blocked", "removed"]
LeftOutReason = Literal["nobody_may_read_all", "no_source_named"]


@dataclass(frozen=True)
class Sizes:
    documents: int = 8_000
    practice: int = 50
    blocked: int = 75
    removed: int = 75


@dataclass(frozen=True)
class SliceDocument:
    document: Document
    picked_as: PickedAs
    restricted: bool
    readers: set[str]


@dataclass(frozen=True)
class Asker:
    question_id: str
    asked_as: AskedAs
    employee_id: str


@dataclass(frozen=True)
class QuestionSets:
    practice: list[Question]
    sealed: list[Question]
    left_out: dict[LeftOutReason, list[Question]]
    askers: list[Asker]


@dataclass(frozen=True)
class Dataset:
    directory: list[DirectoryEntry]
    rules: Rules
    documents: list[SliceDocument]
    questions: QuestionSets


def build_dataset(benchmark: Benchmark, rules: Rules, sizes: Sizes) -> Dataset:
    if unknown := set(rules.cast.values()) - {entry.name for entry in benchmark.directory}:
        raise ValueError(f"Cast members who are not in the directory: {sorted(unknown)}")
    rng = random.Random(SEED)
    access = AccessRules(rules, benchmark.directory, benchmark.mailboxes)
    picks = _pick_documents(benchmark, sizes.documents, rng)
    documents = [
        SliceDocument(document, picked_as, access.is_restricted(document), access.readers(document))
        for document, picked_as in picks
    ]
    readers = {item.document.id: item.readers for item in documents}
    if missing := set(rules.contractor.shared_documents) - set(readers):
        raise ValueError(f"Documents shared with the contractor are not in the slice: {sorted(missing)}")

    # The eval asks as directory employees only, so the contractor never counts as someone who can answer.
    directory_ids = {employee_id(entry.name) for entry in benchmark.directory}
    questions = _split_questions(benchmark.questions, readers, directory_ids, sizes, rng)
    return Dataset(benchmark.directory, rules, documents, questions)


def _pick_documents(benchmark: Benchmark, total: int, rng: random.Random) -> list[tuple[Document, PickedAs]]:
    """All gold documents and the planted email, then half lookalikes and half random."""
    gold = sorted({document_id for question in benchmark.questions for document_id in question.gold_document_ids})
    to_fill = total - len(gold) - 1
    lookalike_count = (to_fill + 1) // 2
    # A repeated ID points at two different documents, so none is picked unless a question needs it.
    taken = set(gold) | benchmark.repeated_ids

    lookalikes = _closest(benchmark, [question.question for question in benchmark.questions], taken, lookalike_count)
    taken |= set(lookalikes)
    rest = [document_id for document_id in benchmark.document_ids if document_id not in taken]
    chosen_at_random = rng.sample(rest, to_fill - lookalike_count)

    groups: list[tuple[PickedAs, list[str]]] = [
        ("gold", gold),
        ("lookalike", lookalikes),
        ("random", chosen_at_random),
    ]
    picks = [(benchmark.document(document_id), picked_as) for picked_as, ids in groups for document_id in ids]
    planted = make_document(
        PLANTED_ID, f"gmail/avery_johnson/{PLANTED_ID}.txt", PLANTED_FILE.read_text(encoding="utf-8")
    )
    return [*picks, (planted, "planted")]


def _closest(benchmark: Benchmark, questions: list[str], skip: set[str], count: int) -> list[str]:
    """The best keyword matches (BM25), taken in turns: every question's 1st, then every question's 2nd, and so on."""
    with tempfile.TemporaryDirectory() as folder:
        index_file = Path(folder) / "keywords.sqlite"
        ids = _index_keywords(index_file, benchmark.texts())
        with ThreadPoolExecutor(SEARCH_THREADS) as pool:
            matches = list(pool.map(lambda question: _search(index_file, question, len(ids)), questions))

    chosen: dict[str, None] = {}  # a dict keeps the order
    for rank in range(MATCHES_PER_QUESTION):
        for rows in matches:
            if rank < len(rows) and ids[rows[rank]] not in skip:
                chosen.setdefault(ids[rows[rank]])
                if len(chosen) == count:
                    return list(chosen)
    raise ValueError(f"Only {len(chosen)} lookalikes found, {count} needed: raise MATCHES_PER_QUESTION")


def _index_keywords(index_file: Path, texts: Iterable[tuple[str, str]]) -> list[str]:
    """Write a full-text index and return the document IDs in row order."""
    ids: list[str] = []

    def rows() -> Iterable[tuple[int, str]]:
        for row, (document_id, text) in enumerate(texts):
            ids.append(document_id)
            yield row, text

    with closing(sqlite3.connect(index_file)) as index:
        # A throwaway index: no crash safety needed, and content='' avoids storing the texts a second time.
        index.executescript("""
            PRAGMA journal_mode = off;
            PRAGMA synchronous = off;
            CREATE VIRTUAL TABLE keywords USING fts5(text, content='');
            CREATE VIRTUAL TABLE words USING fts5vocab(keywords, row);
        """)
        index.executemany("INSERT INTO keywords (rowid, text) VALUES (?, ?)", rows())
        index.commit()
    return ids


def _search(index_file: Path, question: str, document_count: int) -> list[int]:
    """Rows of the best matches for the question's less common words, best first."""
    with closing(sqlite3.connect(index_file)) as index:
        words = []
        for word in sorted(set(re.findall(r"[a-z0-9]+", question.lower()))):
            found = index.execute("SELECT doc FROM words WHERE term = ?", (word,)).fetchone()
            if found and found[0] <= max(1, COMMON_WORD_SHARE * document_count):
                words.append(f'"{word}"')
        if not words:
            return []
        matches = index.execute(
            "SELECT rowid FROM keywords WHERE keywords MATCH ? ORDER BY bm25(keywords), rowid LIMIT ?",
            (" OR ".join(words), MATCHES_PER_QUESTION),
        )
        return [row for (row,) in matches]


def _split_questions(
    questions: list[Question], readers: dict[str, set[str]], directory_ids: set[str], sizes: Sizes, rng: random.Random
) -> QuestionSets:
    left_out: dict[LeftOutReason, list[Question]] = {"nobody_may_read_all": [], "no_source_named": []}
    answerable: list[Question] = []
    no_answer: list[Question] = []
    may_read_all: dict[str, list[str]] = {}
    may_read_none: dict[str, list[str]] = {}
    for question in questions:
        if question.question_type == NO_ANSWER_TYPE:
            no_answer.append(question)
            continue
        if not question.gold_document_ids:
            left_out["no_source_named"].append(question)
            continue
        gold_readers = [readers[document_id] & directory_ids for document_id in question.gold_document_ids]
        may_read_all[question.id] = sorted(set.intersection(*gold_readers))
        may_read_none[question.id] = sorted(directory_ids - set.union(*gold_readers))
        if may_read_all[question.id]:
            answerable.append(question)
        else:
            left_out["nobody_may_read_all"].append(question)

    # The pilot asks its questions twice, as someone who may read the answer and as someone who may not, so practice
    # questions need both. That keeps questions about company-wide documents out of the practice set.
    practice = rng.sample([question for question in answerable if may_read_none[question.id]], sizes.practice)
    practice_ids = {question.id for question in practice}
    sealed = [question for question in answerable if question.id not in practice_ids]
    blocked = rng.sample([question for question in sealed if may_read_none[question.id]], sizes.blocked)
    blocked_ids = {question.id for question in blocked}
    removed = rng.sample([question for question in sealed if question.id not in blocked_ids], sizes.removed)

    allowed_asker = {question.id: rng.choice(may_read_all[question.id]) for question in answerable}
    everyone = sorted(directory_ids)
    askers = [Asker(question_id, "allowed", asker) for question_id, asker in allowed_asker.items()]
    askers += [Asker(question.id, "allowed", rng.choice(everyone)) for question in no_answer]
    askers += [Asker(item.id, "blocked", rng.choice(may_read_none[item.id])) for item in (*practice, *blocked)]
    # Same person before and after, so the only thing that changes is their access.
    askers += [Asker(question.id, "removed", allowed_asker[question.id]) for question in removed]
    return QuestionSets(practice, sealed + no_answer, left_out, askers)
