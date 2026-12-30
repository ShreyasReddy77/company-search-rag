"""The model gateway, the only way to a model.

Hides the allowed list, the cache, pacing, the spending cap in rupees, the stop at 75% of Cloudflare's free day, retries,
the log, tracing and the clock of each answer. What was called and what it cost is kept in the table `model_calls`, so the
limits also hold on a server that forgets everything.
The cache is keyed by the whole request, passages included: a reply is reused only for someone who was shown the same text.
"""

import copy
import hashlib
import json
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

from company_search.database import START_SECONDS, connect, limit_queries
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
# Asked in Anthropic's own form, at an address of its own: the other address accepts the effort and ignores it.
ANTHROPIC_MODEL: ChatModel = "anthropic/claude-haiku-5.5"
ANTHROPIC_VERSION = "2023-06-01"
EFFORT = "low"
EMBEDDING_MODEL = "@cf/google/embeddinggemma-2"
EMBEDDING_NEURONS = 154 / 1_000_000  # per token
# This model has slow spells of minutes, in which each request is slow or fast by chance (NOTES.md). So a question is sent this
# often at once, and the first good reply counts.
QUESTION_COPIES = 3
RERANK_MODEL = "@cf/baai/bge-reranker-base"
RERANK_NEURONS = 283 / 1_000_000

VECTOR_SIZE = 768
# Far more than a real vector holds, and still small enough for Postgres to store and to square.
LARGEST_VECTOR_NUMBER = 1_000_000
MAX_ANSWER_TOKENS = 4000
# The reranker reads no more of the question and one text together, and bills every text as if it were as long as the longest.
RERANK_TOKENS_PER_TEXT = 512

# The eval's. The live site has its own key and its own cap: the pot for visitors' questions.
SPENDING_CAP_RUPEES = 134.0
POT_RUPEES = 50.0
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
# What an answer whose time is over may still use for each query that writes something down: a paid reply is not bought again.
SAVING_SECONDS = 2
# 529 is Anthropic's "overloaded".
BUSY_STATUSES = {429, 502, 503, 504, 529}
CLOUDFLARE_DAY_USED_UP = 3036
# aicredits.in, when the key's budget is used up: before a model runs, so not charged.
PAYMENT_REQUIRED = 402

# Any fixed number: whoever holds this lock may count the limits and add a call.
MODEL_CALLS_LOCK = 6


class LimitReachedError(Exception):
    """A limit of our own or of the provider stops this call. Asking again soon does not help, except after `MoneyHeldError`."""


class PotEmptyError(LimitReachedError):
    """The money is used up, by our own count or by that of aicredits.in. It never comes back by itself."""


class MoneyHeldError(LimitReachedError):
    """What is left may all go to the calls in progress, each counted at its highest cost. Most cost far less in the end."""


class AnswerStoppedError(Exception):
    """The answer was not ready in time. Asking again can help. Not an `OSError`, which would only start another try."""

    def __init__(self, limit_seconds: float) -> None:
        super().__init__(f"This could not be answered within {limit_seconds:g} seconds. Please ask again.")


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
    """The chat model's answer is missing, refused or cut off. Asking again gives the same reply, from the cache."""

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
    """What the gateway keeps for one answer. It makes one call after the other, so only one thread at a time changes this."""

    started_at: datetime
    limit_seconds: float | None = None
    fresh: bool = False
    pacing_seconds: float = 0
    steps: dict[Step, float] = field(default_factory=lambda: {"embedding": 0, "reranking": 0, "answer model": 0})
    from_cache: bool = False
    # When the saved replies must go. None: they stay.
    replies_end_at: datetime | None = None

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


# What a Postgres integer holds, also when the three counts of Anthropic's input are added up.
_TokenCount = Annotated[int, Field(ge=0, lt=2**29)]


class _Usage(_FromProvider):
    prompt_tokens: _TokenCount
    # Hidden thinking is billed as output but shows only here.
    total_tokens: _TokenCount | None = None
    cost: float | None = Field(default=None, ge=0)

    @property
    def tokens(self) -> tuple[int, int]:
        """In and out."""
        return self.prompt_tokens, (self.total_tokens or self.prompt_tokens) - self.prompt_tokens


class _AnthropicUsage(_FromProvider):
    # Without the tokens that were written to or read from a cache.
    input_tokens: _TokenCount
    cache_creation_input_tokens: _TokenCount | None = None
    cache_read_input_tokens: _TokenCount | None = None
    # Hidden thinking included.
    output_tokens: _TokenCount
    cost: float | None = Field(default=None, ge=0)

    @property
    def tokens(self) -> tuple[int, int]:
        """In and out."""
        cached = (self.cache_creation_input_tokens or 0) + (self.cache_read_input_tokens or 0)
        return self.input_tokens + cached, self.output_tokens


class _Reply(_FromProvider):
    # The reranker sends none.
    usage: _Usage | _AnthropicUsage | None = None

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


# Postgres can't keep a NUL character in a text column.
_FinishReason = Annotated[str, Field(pattern=r"^[^\x00]*$")]


class _Message(_FromProvider):
    content: str | None = None


class _Choice(_FromProvider):
    message: _Message
    finish_reason: _FinishReason | None = None


class _ChatReply(_Reply):
    usage: _Usage | None = None
    choices: list[_Choice] = Field(min_length=1)

    @property
    def text(self) -> str:
        return self.choices[0].message.content or ""

    @property
    def finish_reason(self) -> str | None:
        return self.choices[0].finish_reason

    @property
    def is_whole(self) -> bool:
        return self.finish_reason != "length"


class _Block(_FromProvider):
    type: str
    # Only a text block has it, and not a block of thinking.
    text: str | None = None


class _AnthropicReply(_Reply):
    usage: _AnthropicUsage | None = None
    content: list[_Block]
    stop_reason: _FinishReason | None = None

    @property
    def text(self) -> str:
        return "".join(block.text or "" for block in self.content if block.type == "text")

    @property
    def finish_reason(self) -> str | None:
        return self.stop_reason

    @property
    def is_whole(self) -> bool:
        """Not after a refusal, at the longest answer, or for any other reason than that the model was done."""
        return self.stop_reason == "end_turn"


@dataclass(frozen=True)
class _Call:
    provider: Provider
    model: str
    body: dict[str, Any]
    # Neurons for Cloudflare, rupees for aicredits.
    highest_cost: float
    estimated_input_tokens: int
    keep_reply: bool = True
    # How many identical requests are sent at once. The cost is that of all of them.
    copies: int = 1

    @property
    def step(self) -> Step:
        steps: dict[str, Step] = {EMBEDDING_MODEL: "embedding", RERANK_MODEL: "reranking"}
        return steps.get(self.model, "answer model")

    @property
    def request_hash(self) -> str:
        return hashlib.sha256(json.dumps([self.model, self.body], sort_keys=True).encode()).hexdigest()


_Execute = Callable[[LiteralString, Params], psycopg.Cursor[TupleRow]]


class Gateway:
    def __init__(
        self,
        database_url: str,
        cloudflare_account_id: str,
        cloudflare_api_token: str,
        aicredits_api_key: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = time.sleep,
        spending_cap: float | None = None,
    ) -> None:
        """The database user must be able to change `model_calls`; the site's limited role is not. Without a `spending_cap` it is
        the eval's."""
        self._database_url = database_url
        self._cloudflare_account_id = cloudflare_account_id
        self._keys: dict[Provider, str] = {"cloudflare": cloudflare_api_token, "aicredits": aicredits_api_key}
        self._clock = clock
        self._sleep = sleep
        self._spending_cap = spending_cap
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

    def require_limited_role(self) -> None:
        """Refuse a database user that can read anything but the call log: this connection has no lock 2."""
        with connect(self._database_url, START_SECONDS) as connection:
            readable = connection.execute(
                "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'"
                " AND relname <> 'model_calls' AND has_any_column_privilege(oid, 'SELECT') ORDER BY relname"
            ).fetchall()
        if readable:
            raise RuntimeError(
                f"The gateway's database user can read {readable[0][0]}. Connect as company_search_gateway."
            )

    def finish_traces(self) -> None:
        """Waits a few seconds at most. Call it once the reply is sent."""
        self._tracer.finish()

    def require_money(self, model: ChatModel, messages: list[dict[str, str]]) -> None:
        """Raises `PotEmptyError` or `MoneyHeldError` when too little is left to ask this, without asking it."""
        with self._database(self._one_answer or _OneAnswer(self._clock())) as execute:
            self._require_rupees(execute, _chat_call(model, messages).highest_cost)

    def _require_rupees(self, execute: _Execute, rupees: float) -> None:
        cap = SPENDING_CAP_RUPEES if self._spending_cap is None else self._spending_cap
        # One query, because a call in progress can end between two.
        # shortcut: a call that failed but may be charged looks as if it were in progress for this long, mark such calls if
        # visitors ask again too often in that minute.
        [(counted, held)] = execute(
            "SELECT coalesce(sum(cost), 0), coalesce(sum(cost) FILTER (WHERE latency_seconds IS NULL AND started_at > %s), 0)"
            " FROM model_calls WHERE provider = 'aicredits'",
            (self._clock() - timedelta(seconds=REQUEST_TIMEOUT_SECONDS),),
        ).fetchall()
        if counted - held + rupees > cap:
            raise PotEmptyError(f"This call could pass the spending cap of Rs {cap:.0f}.")
        if counted + rupees > cap:
            raise MoneyHeldError(f"This call could pass the spending cap of Rs {cap:.0f}, with those in progress.")

    def seconds_left(self, at_least: float = 0) -> float | None:
        """For what the answer does between two calls. None without a limit. Raises `AnswerStoppedError` when none are left."""
        return self._one_answer.seconds_left(self._clock(), at_least) if self._one_answer else None

    def end_replies(self, moment: datetime) -> None:
        """From here on, what the models write for this answer can hold text of a visitor's own note, so it is saved only until then."""
        assert self._one_answer, "Only a gateway from for_one_answer has an answer."
        self._one_answer.replies_end_at = moment

    def time(self) -> AnswerTime:
        """How long the answer has taken until now."""
        one_answer = self._one_answer
        assert one_answer, "Only a gateway from for_one_answer has a time."
        # shortcut: the question's embedding waits for its turn beside the keyword search, so if that search takes longer than both,
        # this is too short by the wait, 0.03 seconds per call before it, measure the search's own time if that ever matters.
        seconds = (self._clock() - one_answer.started_at).total_seconds() - one_answer.pacing_seconds
        return AnswerTime(
            seconds=seconds,
            pacing_seconds=one_answer.pacing_seconds,
            steps={**one_answer.steps, "rest": seconds - sum(one_answer.steps.values())},
            from_cache=one_answer.from_cache,
        )

    def embed_passages(self, passages: list[tuple[str, str]]) -> list[list[float]]:
        """One vector per (title, content). Not cached: the caller saves them, and twice would fill the database."""
        return self._embed(
            [f"title: {title} | text: {content}" for title, content in passages], keep_reply=False, copies=1
        )

    def embed_question(self, question: str) -> list[float]:
        return self._embed([f"task: search result | query: {question}"], keep_reply=True, copies=QUESTION_COPIES)[0]

    def rerank(self, question: str, texts: list[str], count: int) -> list[int]:
        """Places in `texts` of the `count` that answer the question best, best first."""
        tokens = len(texts) * RERANK_TOKENS_PER_TEXT
        body = {"query": question, "contexts": [{"text": text} for text in texts], "top_k": count}
        reply = self._ask(_Call("cloudflare", RERANK_MODEL, body, tokens * RERANK_NEURONS, tokens), _RerankReply)
        ranked = sorted(reply.response, key=lambda text: text.score, reverse=True)
        return [text.id for text in ranked]

    def ask(self, model: ChatModel, messages: list[dict[str, str]]) -> ChatReply:
        """A chat model's answer to `messages` (`role`, system or user, and `content`). Raises `NoAnswerError` for half an
        answer, a refusal or none."""
        if model not in CHAT_PRICES:
            raise ValueError(f"{model} is not on the allowed list in llm.py.")
        call = _chat_call(model, messages)
        full_reply: _ChatReply | _AnthropicReply = (
            self._ask(call, _AnthropicReply) if model == ANTHROPIC_MODEL else self._ask(call, _ChatReply)
        )
        reply = ChatReply(full_reply.text, *_used(call, full_reply))
        if not reply.text or not full_reply.is_whole:
            raise NoAnswerError(f"{model} gave no answer, or only the start of one.", reply)
        return reply

    def _embed(self, texts: list[str], keep_reply: bool, copies: int) -> list[list[float]]:
        tokens = sum(len(text) for text in texts) // CHARACTERS_PER_TOKEN
        body = {"input": texts, "dimensions": VECTOR_SIZE}
        neurons = copies * tokens * EMBEDDING_NEURONS
        call = _Call("cloudflare", EMBEDDING_MODEL, body, neurons, tokens, keep_reply, copies)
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
                raw_reply, reply = self._first_good_reply(one_answer, call, shape)
            except (ValidationError, RecursionError) as error:
                # Not asked again: it answered, so a paid model would charge again. RecursionError: too many brackets in brackets.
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
            left = one_answer.seconds_left(self._clock())
            if left is not None and left <= wait:
                raise ModelUnavailableError(f"{call.model} failed again, and no time is left for another try.")
            self._sleep(wait)
            one_answer.steps[call.step] += wait
        raise AssertionError("The last try either returns or raises.")

    @contextmanager
    def _database(self, one_answer: _OneAnswer, at_least: float = 0) -> Iterator[_Execute]:
        """A connection of its own, and the function that runs its queries. With a limit, connecting and each query get only the
        seconds that are left, or `at_least` this many."""

        def execute(query: LiteralString, values: Params) -> psycopg.Cursor[TupleRow]:
            left = one_answer.seconds_left(self._clock(), at_least)
            if left is not None:
                limit_queries(connection, left)
            return connection.execute(query, values)

        left = one_answer.seconds_left(self._clock(), at_least)
        try:
            with (
                psycopg.connect(self._database_url) if left is None else connect(self._database_url, left) as connection
            ):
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
                midnight = starts_at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
                if _neurons_since(execute, midnight) + call.highest_cost > MAX_NEURONS_A_DAY:
                    raise LimitReachedError("This call could pass 75% of today's free Cloudflare limit.")
            else:
                self._require_rupees(execute, call.highest_cost)

            call_id = execute(
                "INSERT INTO model_calls (request_hash, provider, model, started_at, cost)"
                " VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (call.request_hash, call.provider, call.model, starts_at, call.highest_cost),
            ).fetchall()[0][0]
        return call_id, starts_at

    def _first_good_reply[Reply: _Reply](
        self, one_answer: _OneAnswer, call: _Call, shape: type[Reply]
    ) -> tuple[Any, Reply]:
        """As it came, and checked. When every copy of the call fails, raises the error of one that was busy, if there is
        one, so that it is asked again. With a limit, waits only for the seconds that are left: `REQUEST_TIMEOUT_SECONDS` can't do
        that, it starts again with every piece of a reply."""
        started_at = self._clock()
        left = one_answer.seconds_left(started_at)
        # Threads of their own, so that a call that hangs takes no place from another answer. They use no database, and the row
        # of a call that is left behind stays at its highest cost, because it may be charged.
        # shortcut: a thread stays until its request ends, up to `REQUEST_TIMEOUT_SECONDS` for each piece of a reply, close
        # its connection if a provider hangs so often that these threads add up.
        # shortcut: when all copies fail and the one whose error is raised was refused, none is counted, though another may be
        # charged, about 0.01 neurons for a usual question, count each copy if a dearer call ever gets more than one.
        own_threads = futures.ThreadPoolExecutor(call.copies, thread_name_prefix="model call")
        copies = [own_threads.submit(self._send, call, shape) for _ in range(call.copies)]
        own_threads.shutdown(wait=False)
        try:
            for copy_of_call in futures.as_completed(copies, left):
                if not copy_of_call.exception():
                    return copy_of_call.result()
        except TimeoutError:
            # Only this wait raises it. A copy's own error, which can be a time-out too, is not raised here.
            assert one_answer.limit_seconds is not None
            raise AnswerStoppedError(one_answer.limit_seconds) from None
        finally:
            one_answer.steps[call.step] += (self._clock() - started_at).total_seconds()
        return next((one for one in copies if _is_busy(one.exception())), copies[0]).result()

    def _send[Reply: _Reply](self, call: _Call, shape: type[Reply]) -> tuple[Any, Reply]:
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._keys[call.provider]}",
            # Some sites refuse urllib's own name.
            "User-Agent": "model-gateway",
        }
        if call.provider == "cloudflare":
            url = f"{CLOUDFLARE_URL}/accounts/{self._cloudflare_account_id}/ai/run/{call.model}"
        elif call.model == ANTHROPIC_MODEL:
            url = f"{AICREDITS_URL}/messages"
            headers["anthropic-version"] = ANTHROPIC_VERSION
        else:
            url = f"{AICREDITS_URL}/chat/completions"
        try:
            with urlopen(
                Request(url, json.dumps(call.body).encode(), headers), timeout=REQUEST_TIMEOUT_SECONDS
            ) as response:
                reply = json.load(response)
        except HTTPError as error:
            # Here and not where the other errors are handled, because reading the error page can hang too.
            if call.provider == "cloudflare" and _is_day_used_up(error):
                raise LimitReachedError("Cloudflare says today's free limit is used up.") from None
            if call.provider == "aicredits" and error.code == PAYMENT_REQUIRED:
                raise PotEmptyError(f"{call.model} answered HTTP {error.code}: this key's money is used up.") from None
            raise
        # A reply that is no object goes on as it is: the check of its form refuses it.
        raw_reply = reply.get("result") if call.provider == "cloudflare" and isinstance(reply, dict) else reply
        checked = shape.model_validate(raw_reply)
        if not checked.answers(call.body):
            raise ModelUnavailableError(f"{call.model} did not return what was asked for.")
        return raw_reply, checked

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
        finish_reason = reply.finish_reason if isinstance(reply, _ChatReply | _AnthropicReply) else None
        with self._database(one_answer, SAVING_SECONDS) as execute:
            execute(
                "UPDATE model_calls SET cost = %s, input_tokens = %s, output_tokens = %s, latency_seconds = %s,"
                " finish_reason = %s, reply = %s, reply_ends_at = %s WHERE id = %s",
                (
                    cost,
                    input_tokens,
                    output_tokens,
                    latency_seconds,
                    finish_reason,
                    Json(raw_reply) if call.keep_reply else None,
                    one_answer.replies_end_at,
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


def _neurons_since(execute: _Execute, moment: datetime) -> float:
    [(neurons,)] = execute(
        "SELECT coalesce(sum(cost), 0) FROM model_calls WHERE provider = 'cloudflare' AND started_at >= %s", (moment,)
    ).fetchall()
    return float(neurons)


def live_gateway() -> Gateway:
    """The live site's: its own database user, its own key, and the pot as its cap."""
    # Without it, tracing would be off and nobody would notice.
    setting("LANGFUSE_PUBLIC_KEY")
    return Gateway(
        setting("GATEWAY_DATABASE_URL"),
        setting("CLOUDFLARE_ACCOUNT_ID"),
        setting("CLOUDFLARE_API_TOKEN"),
        setting("AICREDITS_LIVE_API_KEY"),
        spending_cap=POT_RUPEES,
    )


def gateway_from_settings(database_url: str) -> Gateway:
    """The eval's."""
    return Gateway(
        database_url, setting("CLOUDFLARE_ACCOUNT_ID"), setting("CLOUDFLARE_API_TOKEN"), setting("AICREDITS_API_KEY")
    )


def _chat_call(model: ChatModel, messages: list[dict[str, str]]) -> _Call:
    # A token is at least one byte.
    most_input_tokens = len(json.dumps(messages, ensure_ascii=False).encode())
    price_in, price_out = CHAT_PRICES[model]
    dollars = (most_input_tokens * price_in + MAX_ANSWER_TOKENS * price_out) / 1_000_000
    body = {"model": model, "max_tokens": MAX_ANSWER_TOKENS, **_messages(model, messages)}
    return _Call("aicredits", model, body, dollars * RUPEES_PER_DOLLAR, most_input_tokens)


def _messages(model: ChatModel, messages: list[dict[str, str]]) -> dict[str, Any]:
    """The part of a chat request that holds `messages`, as this model's address wants it."""
    if model != ANTHROPIC_MODEL:
        return {"messages": messages}
    texts: dict[str, list[str]] = {"system": [], "user": []}
    for message in messages:
        texts[message["role"]].append(message["content"])
    blocks = [{"type": "text", "text": text} for text in texts["user"]]
    return {
        "system": "\n\n".join(texts["system"]),
        "messages": [{"role": "user", "content": blocks}],
        "output_config": {"effort": EFFORT},
    }


def _used(call: _Call, reply: _Reply) -> tuple[int, int, float]:
    """Tokens in, tokens out and the cost. What the reply does not say stays at our estimate."""
    input_tokens, output_tokens, cost = call.estimated_input_tokens, 0, call.highest_cost
    if reply.usage:
        input_tokens, output_tokens = reply.usage.tokens
        if call.model == EMBEDDING_MODEL:
            cost = call.copies * input_tokens * EMBEDDING_NEURONS
        elif reply.usage.cost is not None:
            cost = reply.usage.cost
    if isinstance(reply, _RerankReply) and reply.meta and reply.meta.neurons is not None:
        cost = reply.meta.neurons
    return input_tokens, output_tokens, cost


def _is_refused(status: int) -> bool:
    """Turned away before any work, so not charged. After any other error the model may have run: also after 408, a time-out."""
    return status in (503, 529) or (400 <= status < 500 and status != 408)


def _is_busy(error: BaseException | None) -> bool:
    """Whether `_ask` tries again after it. A reply in another form is a `ValueError` too, but it answered."""
    if isinstance(error, HTTPError):
        return error.code in BUSY_STATUSES
    return isinstance(error, OSError | HTTPException | ValueError) and not isinstance(error, ValidationError)


def _is_day_used_up(error: HTTPError) -> bool:
    try:
        return any(problem["code"] == CLOUDFLARE_DAY_USED_UP for problem in json.load(error)["errors"])
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        # An error page in another form: its HTTP status decides instead.
        return False
