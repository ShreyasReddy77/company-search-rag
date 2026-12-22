"""Finds the best passages for a question among the documents one employee may read. Hides the two searches, the merge and
the reranking. The access rule sits inside each query, so nothing else reaches a model or changes the order."""

from collections import defaultdict
from dataclasses import dataclass

from company_search import access
from company_search.llm import Gateway

RERANKED = 50
RETURNED = 10
# The usual constant of reciprocal rank fusion: how little the first places count more than the next ones.
RANK_CONSTANT = 60

# A passage's document and its place in it.
PassageKey = tuple[str, int]


@dataclass(frozen=True)
class Passage:
    document_id: str
    position: int
    title: str
    content: str


def search(employee: access.SignedInEmployee, gateway: Gateway, question: str) -> list[Passage]:
    """The `RETURNED` best passages, best first. Fewer, or none, when the employee can read too little."""
    by_words = keyword_search(employee, question)
    by_meaning = vector_search(employee, gateway.embed_question(question))
    passages = _read(employee, _merge_by_rank(by_words, by_meaning)[:RERANKED])
    if not passages:
        return []
    texts = [f"{passage.title}\n\n{passage.content}" for passage in passages]
    return [passages[place] for place in gateway.rerank(question, texts, RETURNED)]


def keyword_search(employee: access.SignedInEmployee, question: str) -> list[PassageKey]:
    """Passages with the question's words, best first. A word counts more the fewer readable passages have it."""
    # Only readable passages are counted: otherwise the order would tell something about hidden ones.
    # The words are already in Postgres' own form, so they are quoted and cast, not parsed again.
    # `setweight` changes nothing (D is the default) but unpacks each word list once, not again for every word asked.
    # No index on `words`: Postgres can't use one behind row level security.
    return employee.connection.execute(
        f"""
        WITH readable AS MATERIALIZED (
            SELECT passages.document_id, passages.position, setweight(passages.words, 'D') AS words
            FROM passages JOIN documents ON documents.id = passages.document_id
            WHERE {access.MAY_READ}
        ), asked AS MATERIALIZED (
            SELECT lexeme, ('''' || replace(replace(lexeme, '\\', '\\\\'), '''', '''''') || '''')::tsquery AS word
            FROM unnest(to_tsvector('english', %(question)s))
        ), matches AS (
            SELECT document_id, position, ts_rank(words, word) AS rank, count(*) OVER (PARTITION BY lexeme) AS found_in
            FROM readable JOIN asked ON words @@ word
        )
        SELECT document_id, position FROM matches
        GROUP BY document_id, position
        ORDER BY sum(rank * ln(1 + (SELECT count(*) FROM readable)::float / found_in)) DESC, document_id, position
        LIMIT %(limit)s
        """,
        {"question": question, "limit": RERANKED, **employee.may_read_values},
    ).fetchall()


def vector_search(employee: access.SignedInEmployee, question_vector: list[float]) -> list[PassageKey]:
    """Passages closest in meaning, best first. Compares every readable one, so it needs no index."""
    return employee.connection.execute(
        f"""
        SELECT passages.document_id, passages.position
        FROM passages JOIN documents ON documents.id = passages.document_id
        WHERE passages.embedding IS NOT NULL AND {access.MAY_READ}
        ORDER BY passages.embedding <=> %(vector)s::vector, passages.document_id, passages.position
        LIMIT %(limit)s
        """,
        {"vector": str(question_vector), "limit": RERANKED, **employee.may_read_values},
    ).fetchall()


def _merge_by_rank(*rankings: list[PassageKey]) -> list[PassageKey]:
    """Reciprocal rank fusion: only the places count, because the two searches' scores can't be compared."""
    scores: defaultdict[PassageKey, float] = defaultdict(float)
    for ranking in rankings:
        for place, key in enumerate(ranking, start=1):
            scores[key] += 1 / (RANK_CONSTANT + place)
    return sorted(scores, key=lambda key: (-scores[key], key))


def _read(employee: access.SignedInEmployee, keys: list[PassageKey]) -> list[Passage]:
    rows = employee.connection.execute(
        f"""
        SELECT passages.document_id, passages.position, documents.title, passages.content
        FROM unnest(%(document_ids)s::text[], %(positions)s::int[]) WITH ORDINALITY AS found (id, position, place)
        JOIN passages ON passages.document_id = found.id AND passages.position = found.position
        JOIN documents ON documents.id = passages.document_id
        WHERE {access.MAY_READ}
        ORDER BY found.place
        """,
        {
            "document_ids": [document_id for document_id, _ in keys],
            "positions": [position for _, position in keys],
            **employee.may_read_values,
        },
    )
    return [Passage(*row) for row in rows]
