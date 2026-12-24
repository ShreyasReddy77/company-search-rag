"""The model gateway, the only way to a model.

Hides the allowed list, the cache, pacing, the spending cap in rupees, the stop at 75% of Cloudflare's free day, retries,
the log, tracing and the clock of each answer. What was called and what it cost is kept in the table `model_calls`, so the
limits also hold on a server that forgets everything.
The cache is keyed by the whole request, passages included: a reply is reused only for someone who was shown the same text.
"""

import copy
import hashlib
import json
import math
import time
from collections.abc import Callable, Iterator
from concurrent import futures
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from typing import Annotated, Any, Literal, LiteralString
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg
from psycopg.abc import Params
from psycopg.errors import ConnectionTimeout, QueryCanceled
from psycopg.rows import TupleRow
from psycopg.types.json import Json
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from company_search.settings import setting
from company_search.tracing import Tracer

CLOUDFLARE_URL = "https://api.cloudflare.com/client/v4"
AICREDITS_URL = "https://api.aicredits.in/v1"

Provider = Literal["cloudflare", "aicredits"]
ChatModel = Literal["anthropic/claude-haiku-5.5", "google/gemini-3.5-flash-lite"]
# What the time of an answer is split into. "rest" is Postgres, the checks and saving.
Step = Literal["embedding", "reranking", "answer model", "rest"]

# The allowed list, with prices (MODELS.md). Dollars per 1M tokens, in and out:
CHAT_PRICES: dict[ChatModel, tuple[float, float]] = {
    "anthropic/claude-haiku-5.5": (0.10, 0.50),
    "google/gemini-3.5-flash-lite": (0.30, 2.50),
}
EMBEDDING_MODEL = "@cf/google/embeddinggemma-2"
EMBEDDING_NEURONS = 154 / 1_000_000  # per token
RERANK_MODEL = "@cf/baai/bge-reranker-base"
RERANK_NEURONS = 283 / 1_000_000

VECTOR_SIZE = 768
# Far more than a real vector holds, and still small enough for Postgres to store and to square.
LARGEST_VECTOR_NUMBER = 1_000_000
MAX_ANSWER_TOKENS = 4000
# The reranker reads no more of the question and one text together, and bills every text as if it were as long as the longest.
RERANK_TOKENS_PER_TEXT = 512

SPENDING_CAP_RUPEES = 100.0
# aicredits.in charged Tally Rs 106.83 per listed dollar (command in MODELS.md). Higher here, so that an estimate is never too low.
RUPEES_PER_DOLLAR = 120
MAX_NEURONS_A_DAY = 0.75 * 10_000
# English text has more characters per token than this, so an estimate is rather too high.
CHARACTERS_PER_TOKEN = 3

# From each provider's limit per minute: 2,000 for Cloudflare's reranker, 60 for aicredits.in.
TIME_BETWEEN_CALLS: dict[Provider, timedelta] = {
    "cloudflare": timedelta(milliseconds=30),
    "aicredits": timedelta(seconds=1),
}
REQUEST_TIMEOUT_SECONDS = 60
RETRY_WAITS_SECONDS = (2, 8, 20)
# What an answer whose time is over may still use to write down a call that was made: a paid reply is not bought again.
SAVING_SECONDS = 2
BUSY_STATUSES = {429, 502, 503, 504}
CLOUDFLARE_DAY_USED_UP = 3036

# Any fixed number: whoever holds this lock may count the limits and add a call.
MODEL_CALLS_LOCK = 6


class LimitReachedError(Exception):
    """The spending cap or the free daily limit is used up. Asking again soon does not help."""


class AnswerStoppedError(Exception):
    """The answer was not ready in time. Asking again can help. Not an `OSError`, which would only start another try."""

    def __init__(self, limit_seconds: float) -> None:
        super().__init__(f"This took longer than {limit_seconds:g} seconds and was stopped. Please ask again.")


class ModelUnavailableError(Exception):
    """The provider refused, failed or gave no usable reply."""


@dataclass(frozen=True)
class ChatReply:
    """What a chat model wrote and what that used, the same when it comes from the cache."""

    text: str
    input_tokens: int
    # Hidden thinking included.
    output_tokens: int
    rupees: float


class NoAnswerError(ModelUnavailableError):
    """The chat model's answer is missing or cut off. Asking again gives the same reply, from the cache."""

    def __init__(self, message: str, reply: ChatReply) -> None:
        super().__init__(message)
        # Not in the message, which must hold no reply text.
        self.reply = reply


class AnswerTime(BaseModel):
    """How long one answer took, tries that failed and the waits after them included."""

    # Without `pacing_seconds`, the time that calls waited for their turn.
    seconds: float
    pacing_seconds: float
    steps: dict[Step, float]
    # Whether any of its replies did: then `seconds` is not the time of a new answer.
    from_cache: bool


@dataclass
class _OneAnswer:
    """What the gateway keeps for one answer. Only the thread that works on this answer changes it."""

    started_at: datetime
    limit_seconds: float | None = None
    fresh: bool = False
    pacing_seconds: float = 0
    steps: dict[Step, float] = field(default_factory=lambda: {"embedding": 0, "reranking": 0, "answer model": 0})
    from_cache: bool = False

    def seconds_left(self, moment: datetime, at_least: float = 0) -> float | None:
        """None without a limit. Raises `AnswerStoppedError` when none are left."""
        if self.limit_seconds is None:
            return None
        left = max(at_least, self.limit_seconds - (moment - self.started_at).total_seconds())
        if left <= 0:
            raise AnswerStoppedError(self.limit_seconds)
        return left

    def stop_if_late(self, moment: datetime) -> None:
        """`moment`: when the next step would start, so that nothing is waited for or paid that comes too late."""
        self.seconds_left(moment)


class _FromProvider(BaseModel):
    # Error messages must not hold reply text (B4).
    model_config = ConfigDict(hide_input_in_errors=True, allow_inf_nan=False)


# What a Postgres integer holds.
_TokenCount = Annotated[int, Field(ge=0, lt=2**31)]


class _Usage(_FromProvider):
    prompt_tokens: _TokenCount
    # Hidden thinking is billed as output but shows only here.
    total_tokens: _TokenCount | None = None
    cost: float | None = Field(default=None, ge=0)


class _Reply(_FromProvider):
    # The reranker sends none.
    usage: _Usage | None = None

    @model_validator(mode="before")
    @classmethod
    def _is_real_json(cls, reply: Any) -> Any:
        """Python reads NaN and Infinity, also in fields we don't use, but Postgres refuses them and logs the text around."""
        json.dumps(reply, allow_nan=False)
        return reply

    def answers(self, request: dict[str, Any]) -> bool:
        """Whether it holds what was asked for, and not only the right fields."""
        return True


class _Embedding(_FromProvider):
    index: int
    embedding: list[Annotated[float, Field(ge=-LARGEST_VECTOR_NUMBER, le=LARGEST_VECTOR_NUMBER)]] = Field(
        min_length=VECTOR_SIZE, max_length=VECTOR_SIZE
    )


class _EmbeddingReply(_Reply):
    data: list[_Embedding]

    def answers(self, request: dict[str, Any]) -> bool:
        return sorted(one.index for one in self.data) == list(range(len(request["input"])))


class _RankedText(_FromProvider):
    id: int
    score: float


class _RerankMeta(_FromProvider):
    neurons: float | None = Field(default=None, ge=0)


class _RerankReply(_Reply):
    response: list[_RankedText]
    meta: _RerankMeta | None = None

    def answers(self, request: dict[str, Any]) -> bool:
        places = {text.id for text in self.response}
        asked_for = min(request["top_k"], len(request["contexts"]))
        return len(self.response) == len(places) == asked_for and places <= set(range(len(request["contexts"])))


class _Message(_FromProvider):
    content: str | None = None


class _Choice(_FromProvider):
    message: _Message
    # Postgres can't keep a NUL character in a text column.
    finish_reason: str | None = Field(default=None, pattern=r"^[^\x00]*$")


class _ChatReply(_Reply):
    choices: list[_Choice] = Field(min_length=1)


@dataclass(frozen=True)
class _Call:
    provider: Provider
    model: str
    body: dict[str, Any]
    # Neurons for Cloudflare, rupees for aicredits.
    highest_cost: float
    estimated_input_tokens: int
    keep_reply: bool = True

    @property
    def step(self) -> Step:
        steps: dict[str, Step] = {EMBEDDING_MODEL: "embedding", RERANK_MODEL: "reranking"}
        return steps.get(self.model, "answer model")

    @property
    def request_hash(self) -> str:
        return hashlib.sha256(json.dumps([self.model, self.body], sort_keys=True).encode()).hexdigest()


class Gateway:
    def __init__(
        self,
        database_url: str,
        cloudflare_account_id: str,
        cloudflare_api_token: str,
        aicredits_api_key: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """The database user must be able to change `model_calls`; the site's limited role is not."""
        self._database_url = database_url
        self._cloudflare_account_id = cloudflare_account_id
        self._keys: dict[Provider, str] = {"cloudflare": cloudflare_api_token, "aicredits": aicredits_api_key}
        self._clock = clock
        self._sleep = sleep
        self._tracer = Tracer()
        # Only in a copy from `for_one_answer`.
        self._one_answer: _OneAnswer | None = None

    def for_one_answer(self, limit_seconds: float | None = None, fresh: bool = False) -> "Gateway":
        """This gateway for the calls of one answer, whose clock starts now. The limits, the cache and the pacing stay common to
        all, because they are kept in the database. After `limit_seconds`, waits for a turn included, a call raises
        `AnswerStoppedError`. `fresh`: ask again also what was answered before."""
        gateway = copy.copy(self)
        gateway._one_answer = _OneAnswer(self._clock(), limit_seconds, fresh)
        return gateway

    def time(self) -> AnswerTime:
        """How long the answer has taken until now."""
        one_answer = self._one_answer
        assert one_answer, "Only a gateway from for_one_answer has a time."
        seconds = (self._clock() - one_answer.started_at).total_seconds() - one_answer.pacing_seconds
        return AnswerTime(
            seconds=seconds,
            pacing_seconds=one_answer.pacing_seconds,
            steps={**one_answer.steps, "rest": seconds - sum(one_answer.steps.values())},
            from_cache=one_answer.from_cache,
        )

    def embed_passages(self, passages: list[tuple[str, str]]) -> list[list[float]]:
        """One vector per (title, content). Not cached: the caller saves them, and twice would fill the database."""
        return self._embed([f"title: {title} | text: {content}" for title, content in passages], keep_reply=False)

    def embed_question(self, question: str) -> list[float]:
        return self._embed([f"task: search result | query: {question}"], keep_reply=True)[0]

    def rerank(self, question: str, texts: list[str], count: int) -> list[int]:
        """Places in `texts` of the `count` that answer the question best, best first."""
        tokens = len(texts) * RERANK_TOKENS_PER_TEXT
        body = {"query": question, "contexts": [{"text": text} for text in texts], "top_k": count}
        reply = self._ask(_Call("cloudflare", RERANK_MODEL, body, tokens * RERANK_NEURONS, tokens), _RerankReply)
        ranked = sorted(reply.response, key=lambda text: text.score, reverse=True)
        return [text.id for text in ranked]

    def ask(self, model: ChatModel, messages: list[dict[str, str]]) -> ChatReply:
        """A chat model's answer to `messages` (`role` and `content`). Raises `NoAnswerError` for half an answer or none."""
        if model not in CHAT_PRICES:
            raise ValueError(f"{model} is not on the allowed list in llm.py.")
        body = {"model": model, "max_tokens": MAX_ANSWER_TOKENS, "messages": messages}
        # A token is at least one byte.
        most_input_tokens = len(json.dumps(messages, ensure_ascii=False).encode())
        price_in, price_out = CHAT_PRICES[model]
        dollars = (most_input_tokens * price_in + MAX_ANSWER_TOKENS * price_out) / 1_000_000
        call = _Call("aicredits", model, body, dollars * RUPEES_PER_DOLLAR, most_input_tokens)
        full_reply = self._ask(call, _ChatReply)
        choice = full_reply.choices[0]
        reply = ChatReply(choice.message.content or "", *_used(call, full_reply))
        if not reply.text or choice.finish_reason == "length":
            raise NoAnswerError(f"{model} gave no answer, or only the start of one.", reply)
        return reply

    def _embed(self, texts: list[str], keep_reply: bool) -> list[list[float]]:
        tokens = sum(len(text) for text in texts) // CHARACTERS_PER_TOKEN
        body = {"input": texts, "dimensions": VECTOR_SIZE}
        call = _Call("cloudflare", EMBEDDING_MODEL, body, tokens * EMBEDDING_NEURONS, tokens, keep_reply)
        embeddings = sorted(self._ask(call, _EmbeddingReply).data, key=lambda one: one.index)
        return [one.embedding for one in embeddings]

    def _ask[Reply: _Reply](self, call: _Call, shape: type[Reply]) -> Reply:
        """The provider's reply, from the cache when the same request was answered before."""
        # A call outside an answer is timed too, and nobody asks for it.
        one_answer = self._one_answer or _OneAnswer(self._clock())
        one_answer.stop_if_late(self._clock())
        if not one_answer.fresh:
            with self._database(one_answer) as execute:
                # The oldest, so that a fresh answer never replaces a saved one.
                cached = execute(
                    "SELECT reply FROM model_calls WHERE request_hash = %s AND reply IS NOT NULL ORDER BY id LIMIT 1",
                    (call.request_hash,),
                ).fetchone()
            if cached:
                one_answer.from_cache = True
                return shape.model_validate(cached[0])
        for wait in (*RETRY_WAITS_SECONDS, None):
            call_id, starts_at = self._book(call, one_answer)
            booked_at = self._clock()
            self._sleep(max(0.0, (starts_at - booked_at).total_seconds()))
            one_answer.pacing_seconds += (self._clock() - booked_at).total_seconds()
            started = time.perf_counter()
            try:
                raw_reply = self._send_for(one_answer, call)
                reply = shape.model_validate(raw_reply)
                if not reply.answers(call.body):
                    raise ModelUnavailableError(f"{call.model} did not return what was asked for.")
            except ValidationError as error:
                # Not asked again: it answered, so a paid model would charge again.
                raise ModelUnavailableError(f"{call.model} replied in an unknown form.") from error
            except LimitReachedError:
                self._not_charged(call_id, one_answer)
                raise
            except HTTPError as error:
                if _is_refused(error.code):
                    self._not_charged(call_id, one_answer)
                if error.code not in BUSY_STATUSES or wait is None:
                    raise ModelUnavailableError(f"{call.model} answered HTTP {error.code}.") from None
            except URLError as error:
                # urllib's word for a request that was never sent completely.
                self._not_charged(call_id, one_answer)
                if wait is None:
                    raise ModelUnavailableError(f"{call.model} could not be reached.") from error
            except (OSError, HTTPException, ValueError) as error:
                # `from None`: the error for a reply that is not JSON holds the reply's text.
                if wait is None:
                    raise ModelUnavailableError(f"{call.model} gave no reply: {type(error).__name__}.") from None
            else:
                self._save(call, call_id, one_answer, starts_at, time.perf_counter() - started, raw_reply, reply)
                # Saved first: it is paid, and whoever asks again gets it at once.
                one_answer.stop_if_late(self._clock())
                return reply
            one_answer.stop_if_late(self._clock() + timedelta(seconds=wait))
            self._sleep(wait)
            one_answer.steps[call.step] += wait
        raise AssertionError("The last try either returns or raises.")

    @contextmanager
    def _database(
        self, one_answer: _OneAnswer, at_least: float = 0
    ) -> Iterator[Callable[[LiteralString, Params], psycopg.Cursor[TupleRow]]]:
        """A connection of its own, and the function that runs its queries. With a limit, connecting and each query get only the
        seconds that are left, or `at_least` this many."""

        def execute(query: LiteralString, values: Params) -> psycopg.Cursor[TupleRow]:
            left = one_answer.seconds_left(self._clock(), at_least)
            if left is not None:
                # Rounded up, here and below, because 0 means no limit.
                connection.execute("SELECT set_config('statement_timeout', %s, true)", (f"{math.ceil(left * 1000)}ms",))
            return connection.execute(query, values)

        left = one_answer.seconds_left(self._clock(), at_least)
        try:
            connect_timeout = None if left is None else math.ceil(left)
            with psycopg.connect(self._database_url, connect_timeout=connect_timeout) as connection:
                yield execute
        except (ConnectionTimeout, QueryCanceled):
            if one_answer.limit_seconds is None:
                raise
            raise AnswerStoppedError(one_answer.limit_seconds) from None

    def _book(self, call: _Call, one_answer: _OneAnswer) -> tuple[int, datetime]:
        """Count this call at the most it can cost, before it is made. Returns its row and when it may start."""
        with self._database(one_answer) as execute:
            execute("SELECT pg_advisory_xact_lock(%s)", (MODEL_CALLS_LOCK,))
            starts_at = self._clock()
            newest = execute(
                "SELECT max(started_at) FROM model_calls WHERE provider = %s", (call.provider,)
            ).fetchall()[0][0]
            if newest:
                starts_at = max(starts_at, newest + TIME_BETWEEN_CALLS[call.provider])
            # Before its row is there: the calls of other answers would wait for a turn that nobody takes.
            one_answer.stop_if_late(starts_at)

            if call.provider == "cloudflare":
                counted_from = starts_at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
                limit, name = MAX_NEURONS_A_DAY, "75% of today's free Cloudflare limit"
            else:
                counted_from = datetime.min.replace(tzinfo=UTC)
                limit, name = SPENDING_CAP_RUPEES, f"the spending cap of Rs {SPENDING_CAP_RUPEES:.0f}"
            used = execute(
                "SELECT coalesce(sum(cost), 0) FROM model_calls WHERE provider = %s AND started_at >= %s",
                (call.provider, counted_from),
            ).fetchall()[0][0]
            if used + call.highest_cost > limit:
                raise LimitReachedError(f"This call could pass {name}.")

            call_id = execute(
                "INSERT INTO model_calls (request_hash, provider, model, started_at, cost)"
                " VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (call.request_hash, call.provider, call.model, starts_at, call.highest_cost),
            ).fetchall()[0][0]
        return call_id, starts_at

    def _send_for(self, one_answer: _OneAnswer, call: _Call) -> Any:
        """With a limit, waits only for the seconds that are left. `REQUEST_TIMEOUT_SECONDS` can't do that: it starts again
        with every piece of a reply."""
        started_at = self._clock()
        left = one_answer.seconds_left(started_at)
        try:
            if left is None or one_answer.limit_seconds is None:
                return self._send(call)
            # A thread of its own, so that a call that hangs takes no place from another answer. It uses no database, and the
            # row of a call that is left behind stays at its highest cost, because it may be charged.
            # shortcut: the thread stays until its request ends, up to `REQUEST_TIMEOUT_SECONDS` for each piece of a reply, close
            # its connection if a provider hangs so often that these threads add up.
            with_own_thread = futures.ThreadPoolExecutor(1, thread_name_prefix="model call")
            sending = with_own_thread.submit(self._send, call)
            with_own_thread.shutdown(wait=False)
            # Not `result(timeout)`, whose error looks the same as a time-out of the request itself.
            futures.wait([sending], left)
            if not sending.done():
                raise AnswerStoppedError(one_answer.limit_seconds)
            return sending.result()
        finally:
            one_answer.steps[call.step] += (self._clock() - started_at).total_seconds()

    def _send(self, call: _Call) -> Any:
        if call.provider == "cloudflare":
            url = f"{CLOUDFLARE_URL}/accounts/{self._cloudflare_account_id}/ai/run/{call.model}"
        else:
            url = f"{AICREDITS_URL}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._keys[call.provider]}",
            # Some sites refuse urllib's own name.
            "User-Agent": "model-gateway",
        }
        try:
            with urlopen(
                Request(url, json.dumps(call.body).encode(), headers), timeout=REQUEST_TIMEOUT_SECONDS
            ) as response:
                reply = json.load(response)
        except HTTPError as error:
            # Here and not where the other errors are handled, because reading the error page can hang too.
            if call.provider == "cloudflare" and _is_day_used_up(error):
                raise LimitReachedError("Cloudflare says today's free limit is used up.") from None
            raise
        # A reply that is no object goes on as it is: the check of its form refuses it.
        return reply.get("result") if call.provider == "cloudflare" and isinstance(reply, dict) else reply

    def _not_charged(self, call_id: int, one_answer: _OneAnswer) -> None:
        with self._database(one_answer, SAVING_SECONDS) as execute:
            execute("UPDATE model_calls SET cost = 0 WHERE id = %s", (call_id,))

    def _save(
        self,
        call: _Call,
        call_id: int,
        one_answer: _OneAnswer,
        starts_at: datetime,
        latency_seconds: float,
        raw_reply: Any,
        reply: _Reply,
    ) -> None:
        """Write down what the call really used, then trace it."""
        input_tokens, output_tokens, cost = _used(call, reply)
        finish_reason = reply.choices[0].finish_reason if isinstance(reply, _ChatReply) else None
        with self._database(one_answer, SAVING_SECONDS) as execute:
            execute(
                "UPDATE model_calls SET cost = %s, input_tokens = %s, output_tokens = %s, latency_seconds = %s,"
                " finish_reason = %s, reply = %s WHERE id = %s",
                (
                    cost,
                    input_tokens,
                    output_tokens,
                    latency_seconds,
                    finish_reason,
                    Json(raw_reply) if call.keep_reply else None,
                    call_id,
                ),
            )
        self._tracer.trace(
            model=call.model,
            request_hash=call.request_hash,
            started_at=starts_at,
            latency_seconds=latency_seconds,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost=f"{cost:.4f} {'neurons' if call.provider == 'cloudflare' else 'rupees'}",
        )


def gateway_from_settings(database_url: str) -> Gateway:
    return Gateway(
        database_url, setting("CLOUDFLARE_ACCOUNT_ID"), setting("CLOUDFLARE_API_TOKEN"), setting("AICREDITS_API_KEY")
    )


def _used(call: _Call, reply: _Reply) -> tuple[int, int, float]:
    """Tokens in, tokens out and the cost. What the reply does not say stays at our estimate."""
    input_tokens, output_tokens, cost = call.estimated_input_tokens, 0, call.highest_cost
    if reply.usage:
        input_tokens = reply.usage.prompt_tokens
        output_tokens = (reply.usage.total_tokens or input_tokens) - input_tokens
        if call.model == EMBEDDING_MODEL:
            cost = input_tokens * EMBEDDING_NEURONS
        elif reply.usage.cost is not None:
            cost = reply.usage.cost
    if isinstance(reply, _RerankReply) and reply.meta and reply.meta.neurons is not None:
        cost = reply.meta.neurons
    return input_tokens, output_tokens, cost


def _is_refused(status: int) -> bool:
    """Turned away before any work, so not charged. After any other error the model may have run: also after 408, a time-out."""
    return status == 503 or (400 <= status < 500 and status != 408)


def _is_day_used_up(error: HTTPError) -> bool:
    try:
        return any(problem["code"] == CLOUDFLARE_DAY_USED_UP for problem in json.load(error)["errors"])
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        # An error page in another form: its HTTP status decides instead.
        return False
