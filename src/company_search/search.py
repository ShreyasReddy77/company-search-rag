"""Finds the best passages for a question among the documents one employee may read. Hides the two searches, their merge,
the reranking and reading the best documents whole. The access rule sits inside each query, so nothing else reaches a
model or changes the order."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, replace

from company_search import access
from company_search.llm import VECTOR_SIZE, Gateway

# How many passages each of the two searches gives, how many of them the reranker reads, and how many are the best ones.
FOUND = 100
RERANKED = 50
RETURNED = 10
# The first documents are given whole, up to this many characters together, because the answer is often in another passage
# than the one that was found.
WHOLE_DOCUMENTS = 4
WHOLE_DOCUMENTS_LENGTH = 25_000
# The usual constant of reciprocal rank fusion: how little the first places count more than the next ones.
RANK_CONSTANT = 60
# For each of the two searches. On a database that had just woken, the slower one took 6 seconds.
WARM_UP_SECONDS = 10
# Any fixed number, together with the employee.
WARM_UP_LOCK = 7

# A passage's document and its place in it.
PassageKey = tuple[str, int]


@dataclass(frozen=True)
class Passage:
    document_id: str
    position: int
    title: str
    content: str
    # The place of its document's best passage in the keyword search and in the vector search. None: not found by that one, or not
    # searched. For "Behind the answer" only.
    by_words: int | None = None
    by_meaning: int | None = None


def search(employee: access.SignedInEmployee, gateway: Gateway, question: str) -> list[Passage]:
    """The best documents whole, then the other ones of the `RETURNED` best passages, best first. Fewer, or none, when the
    employee can read too little. Each query is a transaction of its own and gets only the seconds that the answer has left."""
    # Beside the keyword search, because neither needs the other. The connection stays with this thread. In a copy of the
    # request's context, which holds the request ID for the log.
    beside = ThreadPoolExecutor(1, thread_name_prefix="embedding")
    embedding = beside.submit(copy_context().run, gateway.embed_question, question)
    # Not a `with`, which would hold back an error of the keyword search until the embedding is there.
    beside.shutdown(wait=False)
    with employee.transaction(gateway.seconds_left()):
        by_words = keyword_search(employee, question)
    question_vector = embedding.result()
    with employee.transaction(gateway.seconds_left()):
        by_meaning = vector_search(employee, question_vector)
    with employee.transaction(gateway.seconds_left()):
        passages = _read(employee, _merge_by_rank(by_words, by_meaning)[:RERANKED])
        reads_a_note = access.reads_a_note(employee)
    if reads_a_note:
        # Not only when this search finds the note: a follow-up can carry what an earlier answer said of it.
        gateway.end_replies(employee.visitor.expires_at)
    if not passages:
        return []
    texts = [f"{passage.title}\n\n{passage.content}" for passage in passages]
    reranked = gateway.rerank(question, texts, len(texts))
    # The reranker alone would throw out passages that both searches have near the top, so its order and theirs count the same.
    scores = {place: 1 / rank + 1 / (place + 1) for rank, place in enumerate(reranked, start=1)}
    # Of equal scores, the reranker's better one stays first.
    best = sorted(scores, key=lambda place: -scores[place])[:RETURNED]
    with employee.transaction(gateway.seconds_left()):
        given = _with_whole_documents(employee, [passages[place] for place in best])
    place_by_words, place_by_meaning = _best_places(by_words), _best_places(by_meaning)
    return [
        replace(
            passage,
            by_words=place_by_words.get(passage.document_id),
            by_meaning=place_by_meaning.get(passage.document_id),
        )
        for passage in given
    ]


def warm_up(employee: access.SignedInEmployee) -> None:
    """Runs both searches once, without a model, and throws away what they find: a database that was asleep has to read all
    passages this employee may read again, and their first question should not wait for that."""
    with employee.transaction(WARM_UP_SECONDS):
        # One at a time for each employee, so that many sign-ins at once can't hold all connections.
        [(is_only_one,)] = employee.connection.execute(
            "SELECT pg_try_advisory_xact_lock(%s, hashtext(%s))", (WARM_UP_LOCK, employee.employee_id)
        ).fetchall()
        if is_only_one:
            keyword_search(employee, "company")
            vector_search(employee, [1.0] * VECTOR_SIZE)


def keyword_search(employee: access.SignedInEmployee, question: str) -> list[PassageKey]:
    """Passages with the question's words, best first. A word counts more the fewer readable passages have it."""
    # Only readable passages are counted: otherwise the order would tell something about hidden ones.
    # The words are already in Postgres' own form, so they are quoted and cast, not parsed again.
    # `setweight` changes nothing (D is the default) but unpacks each word list once, not again for every word asked.
    # Added up as `numeric`: a sum of floats depends on the order of its parts, which changes when Postgres shares its work, and
    # then two equally good passages change places from one search to the next.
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
        ORDER BY sum((rank * ln(1 + (SELECT count(*) FROM readable)::float / found_in))::numeric) DESC,
            document_id, position
        LIMIT %(limit)s
        """,
        {"question": question, "limit": FOUND, **employee.may_read_values},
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
        {"vector": str(question_vector), "limit": FOUND, **employee.may_read_values},
    ).fetchall()


def _merge_by_rank(*rankings: list[PassageKey]) -> list[PassageKey]:
    """Reciprocal rank fusion: only the places count, because the two searches' scores can't be compared."""
    scores: defaultdict[PassageKey, float] = defaultdict(float)
    for ranking in rankings:
        for place, key in enumerate(ranking, start=1):
            scores[key] += 1 / (RANK_CONSTANT + place)
    return sorted(scores, key=lambda key: (-scores[key], key))


def _best_places(ranking: list[PassageKey]) -> dict[str, int]:
    """For each document, the place of its first passage."""
    places: dict[str, int] = {}
    for place, (document_id, _) in enumerate(ranking, start=1):
        places.setdefault(document_id, place)
    return places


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


def _with_whole_documents(employee: access.SignedInEmployee, best: list[Passage]) -> list[Passage]:
    first = list(dict.fromkeys(passage.document_id for passage in best))[:WHOLE_DOCUMENTS]
    rows = employee.connection.execute(
        f"""
        SELECT passages.document_id, passages.position, documents.title, passages.content
        FROM passages JOIN documents ON documents.id = passages.document_id
        WHERE documents.id = ANY(%(document_ids)s) AND {access.MAY_READ}
        ORDER BY array_position(%(document_ids)s, documents.id), passages.position
        """,
        {"document_ids": first, **employee.may_read_values},
    )
    documents: defaultdict[str, list[Passage]] = defaultdict(list)
    for row in rows:
        passage = Passage(*row)
        documents[passage.document_id].append(passage)
    given: list[Passage] = []
    for document in documents.values():
        if sum(len(passage.content) for passage in [*given, *document]) <= WHOLE_DOCUMENTS_LENGTH:
            given += document
    # Access to one of these first documents may have been removed while the reranker was reading. The other passages are not
    # read again.
    removed = {*first} - documents.keys()
    return given + [passage for passage in best if passage not in given and passage.document_id not in removed]
