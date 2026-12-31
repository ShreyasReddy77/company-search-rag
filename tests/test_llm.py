"""The model gateway on a real Postgres, with both providers faked: what it refuses, repeats, counts and writes down."""

import json
import logging
import socket
import threading
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime, timedelta
from email.message import Message
from io import BytesIO
from itertools import count, pairwise
from typing import Any, LiteralString, cast
from urllib.error import HTTPError
from urllib.request import Request

import psycopg
import pytest
from conftest import (
    FakeModels,
    FakeTime,
    add_past_call,
    chat_reply,
    eventually,
    for_the_first,
    held,
    message_reply,
)

from company_search import llm, tracing
from company_search.eval_gateway import SPENDING_CAP_RUPEES
from company_search.llm import (
    AnswerStoppedError,
    ChatModel,
    ChatReply,
    Gateway,
    LimitReachedError,
    ModelUnavailableError,
    MoneyHeldError,
    NoAnswerError,
    PotEmptyError,
)
from company_search.request_log import RequestLogRecord, start_request

HAIKU: ChatModel = "anthropic/claude-haiku-5.5"
GEMINI: ChatModel = "google/gemini-3.5-flash-lite"
MESSAGES = [{"role": "user", "content": "A secret question?"}]


def costs(owner: psycopg.Connection) -> list[float]:
    return [cost for (cost,) in owner.execute("SELECT cost FROM model_calls ORDER BY id")]


def test_same_question_twice_calls_the_model_once(gateway: Gateway, models: FakeModels) -> None:
    assert gateway.ask(HAIKU, MESSAGES) == gateway.ask(HAIKU, MESSAGES)
    assert gateway.embed_question("Why?") == gateway.embed_question("Why?")
    assert gateway.rerank("Why?", ["a", "b"], 1) == gateway.rerank("Why?", ["a", "b"], 1)
    # The one embedding is sent as three copies.
    assert [model for model, _ in models.asked] == [HAIKU, *[llm.EMBEDDING_MODEL] * 3, llm.RERANK_MODEL]


def test_the_answering_model_is_asked_at_its_own_address_with_low_effort(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection
) -> None:
    messages = [("system", "Be brief."), ("user", "Documents é"), ("user", "Why?")]
    gateway.ask(HAIKU, [{"role": role, "content": content} for role, content in messages])
    [(_, body)] = models.asked
    # The order of the fields too: this is the request that was measured (NOTES.md, "40 new practice questions").
    assert json.dumps(body) == (
        '{"model": "anthropic/claude-haiku-5.5", "max_tokens": 4000, "system": "Be brief.", "messages": [{"role": "user", '
        '"content": [{"type": "text", "text": "Documents \\u00e9"}, {"type": "text", "text": "Why?"}]}], '
        '"output_config": {"effort": "low"}}'
    )


def test_the_grading_request_never_changed(gateway: Gateway, models: FakeModels, owner: psycopg.Connection) -> None:
    gateway.ask(GEMINI, [{"role": "system", "content": "Grade."}, {"role": "user", "content": "Fact é?"}])
    [(_, body)] = models.asked
    assert json.dumps(body) == (
        '{"model": "google/gemini-3.5-flash-lite", "max_tokens": 4000, "messages": [{"role": "system", "content": "Grade."}, '
        '{"role": "user", "content": "Fact \\u00e9?"}]}'
    )
    # Written down before the answering model got another address: the saved grades are found by it.
    before = "f7f3810ec743d1ff42bd22914f6d3a512bc5f479d554c895b7b9bae5b55cf5b1"
    assert owner.execute("SELECT request_hash FROM model_calls").fetchall() == [(before,)]


def test_another_model_is_another_question(
    gateway: Gateway, models: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway.embed_question("Why?")
    assert len(models.asked) == 3
    monkeypatch.setattr(llm, "EMBEDDING_MODEL", "@cf/a-newer-model")
    gateway.embed_question("Why?")
    assert len(models.asked_of("@cf/a-newer-model")) == 3


def test_another_passage_is_another_question(gateway: Gateway, models: FakeModels) -> None:
    gateway.rerank("Why?", ["a", "b"], 1)
    gateway.rerank("Why?", ["a", "c"], 1)
    assert len(models.asked) == 2


@pytest.mark.parametrize("model", ["anthropic/claude-opus-5.6", llm.EMBEDDING_MODEL])
def test_a_model_off_the_allowed_list_is_refused(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, model: str
) -> None:
    with pytest.raises(ValueError, match="not on the allowed list"):
        gateway.ask(cast(ChatModel, model), MESSAGES)
    assert (models.asked, costs(owner)) == ([], [])


def test_calls_stop_at_75_percent_of_the_daily_limit(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    gateway.embed_question("Asked before?")
    add_past_call(owner, "cloudflare", 9000, fake_time.now - timedelta(days=1))
    add_past_call(owner, "cloudflare", 7499, fake_time.now)
    # 10,000 tokens: 1.54 neurons for a passage. A third of it is as much for a question, which is sent three times.
    long_passage, long_question = ("", "x" * 30_000), "x" * 10_000
    for ask in (lambda: gateway.embed_passages([long_passage]), lambda: gateway.embed_question(long_question)):
        with pytest.raises(LimitReachedError):
            ask()
    assert len(models.asked) == 3
    gateway.embed_question("Asked before?")
    gateway.embed_question("Short enough?")
    assert len(models.asked) == 6

    fake_time.now = fake_time.now.replace(hour=23, minute=59)
    with pytest.raises(LimitReachedError):
        gateway.embed_question(long_question)
    fake_time.now += timedelta(minutes=1)
    gateway.embed_question(long_question)
    assert len(models.asked) == 9


def test_the_day_starts_at_midnight_utc_wherever_the_database_is(
    database_url: str, gateway: Gateway, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    in_india = f"{database_url}?options=-ctimezone%3DAsia/Kolkata"
    gateway = Gateway(in_india, "test-account", "", "", fake_time.clock, fake_time.sleep, spending_cap=0.5)
    add_past_call(owner, "cloudflare", 7499.99, fake_time.now)
    # 01:30 on the next day in India. A call was just made, so the next start time comes from the database.
    fake_time.now = fake_time.now.replace(hour=20)
    add_past_call(owner, "cloudflare", 0, fake_time.now)
    with pytest.raises(LimitReachedError):
        gateway.embed_question("x" * 30_000)


def test_a_call_that_could_pass_the_spending_cap_is_refused(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    # The longest answer from Haiku is 4,000 tokens: Rs 0.24 at our cautious rate.
    add_past_call(owner, "aicredits", SPENDING_CAP_RUPEES - 0.27, fake_time.now - timedelta(days=300))
    for role in ("system", "user"):
        with pytest.raises(LimitReachedError):
            gateway.ask(HAIKU, [*MESSAGES, {"role": role, "content": "x" * 10_000}])
    assert models.asked == []
    gateway.ask(HAIKU, MESSAGES)
    with pytest.raises(LimitReachedError):
        gateway.ask(HAIKU, [*MESSAGES, *MESSAGES])
    assert len(models.asked) == 1


def test_calls_at_the_same_moment_can_not_pass_the_cap_together(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    add_past_call(owner, "aicredits", SPENDING_CAP_RUPEES - 0.49, fake_time.now)
    models.next = [(504, {})] * 40

    def ask(number: int) -> None:
        with pytest.raises((LimitReachedError, ModelUnavailableError)):
            gateway.ask(HAIKU, [{"role": "user", "content": str(number)}])

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(ask, range(8)))
    assert len(models.asked) == 2
    assert sum(costs(owner)) <= SPENDING_CAP_RUPEES


def test_only_money_that_calls_in_progress_hold_can_come_back(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    add_past_call(owner, "aicredits", SPENDING_CAP_RUPEES - 0.3, fake_time.now)
    refused: list[type[Exception]] = []

    def ask_two_more() -> None:
        # Rs 0.24 at most, and 1.44.
        for question in ("Me too?", "x" * 100_000):
            with pytest.raises(LimitReachedError) as raised:
                gateway.ask(HAIKU, [{"role": "user", "content": question}])
            refused.append(raised.type)

    models.before_reply = for_the_first(HAIKU, ask_two_more)
    gateway.ask(HAIKU, MESSAGES)
    assert refused == [MoneyHeldError, PotEmptyError]
    assert len(models.asked) == 1
    # It cost Rs 0.04 in the end. The next one may be charged in full, and nobody ever tells.
    models.next = [(500, {})]
    with pytest.raises(ModelUnavailableError):
        gateway.ask(HAIKU, [{"role": "user", "content": "Me too?"}])
    fake_time.now += timedelta(seconds=llm.REQUEST_TIMEOUT_SECONDS)
    with pytest.raises(PotEmptyError):
        gateway.ask(HAIKU, [{"role": "user", "content": "And me?"}])


@pytest.mark.parametrize(
    "failure", [(429, {}), (502, {}), (503, b"<html>"), (504, {}), (529, {}), "drop", (200, b"not JSON")]
)
def test_a_busy_provider_is_retried(gateway: Gateway, models: FakeModels, fake_time: FakeTime, failure: Any) -> None:
    models.next = [failure] * 3
    assert gateway.ask(HAIKU, MESSAGES).text == "A secret answer."
    # The same request each time: never another model.
    assert models.asked == [models.asked[0]] * 4
    assert [wait for wait in fake_time.sleeps if wait > 0] == [2, 8, 20]


@pytest.mark.parametrize(
    ("failure", "message"), [((503, {"error": "secret"}), "HTTP 503"), ((200, b"secret, not JSON"), "no reply")]
)
def test_a_provider_that_stays_busy_is_given_up(
    gateway: Gateway, models: FakeModels, failure: Any, message: str
) -> None:
    models.next = [failure] * 9
    with pytest.raises(ModelUnavailableError, match=message) as raised:
        gateway.ask(HAIKU, MESSAGES)
    assert "secret" not in "".join(traceback.format_exception(raised.value))
    assert len(models.asked) == 4


def test_a_used_up_daily_limit_is_not_retried(gateway: Gateway, models: FakeModels, owner: psycopg.Connection) -> None:
    models.next = [(429, {"errors": [{"code": 3036, "message": "..."}]})]
    with pytest.raises(LimitReachedError):
        gateway.rerank("Why?", ["a"], 1)
    assert (len(models.asked), costs(owner)) == (1, [0])
    models.next = [(429, {"errors": [{"code": 3040, "message": "..."}]})]
    gateway.rerank("Why?", ["a"], 1)
    assert len(models.asked) == 3
    # All three copies of a question's embedding hear the same.
    models.next = [(429, {"errors": [{"code": 3036, "message": "..."}]})] * 3
    with pytest.raises(LimitReachedError):
        gateway.embed_question("Why?")
    assert len(models.asked) == 6


def test_a_key_whose_money_is_used_up_is_no_failing_model(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection
) -> None:
    models.next = [(402, {"error": "secret"})]
    with pytest.raises(PotEmptyError) as raised:
        gateway.ask(HAIKU, MESSAGES)
    assert "secret" not in "".join(traceback.format_exception(raised.value))
    assert (len(models.asked), costs(owner)) == (1, [0])


@pytest.mark.parametrize(
    ("failure", "may_be_charged"),
    [
        ((400, {"error": "secret"}), False),
        ((500, {}), True),
        ((200, {"error": "secret"}), True),
        # A time-out, and Cloudflare's own errors in front of a provider: the model may have done the work.
        *(((status, {}), True) for status in (408, 520, 522, 524)),
    ],
)
def test_other_failures_are_not_retried(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, failure: Any, may_be_charged: bool
) -> None:
    models.next = [failure]
    with pytest.raises(ModelUnavailableError) as raised:
        gateway.ask(HAIKU, MESSAGES)
    assert "secret" not in "".join(traceback.format_exception(raised.value))
    assert len(models.asked) == 1
    assert [cost > 0 for cost in costs(owner)] == [may_be_charged]


@pytest.mark.parametrize(
    ("failure", "may_be_charged"),
    [((429, {}), False), ((503, {}), False), ((529, {}), False), ((502, {}), True), ((504, {}), True), ("drop", True)],
)
def test_a_try_that_may_be_charged_stays_counted(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, failure: Any, may_be_charged: bool
) -> None:
    models.next = [failure]
    gateway.ask(HAIKU, MESSAGES)
    first, second = costs(owner)
    assert ((first > 0), second) == (may_be_charged, 0.04)


def test_an_unreachable_provider_costs_nothing(
    gateway: Gateway, owner: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(llm, "AICREDITS_URL", "http://127.0.0.1:1")
    with pytest.raises(ModelUnavailableError, match="could not be reached"):
        gateway.ask(HAIKU, MESSAGES)
    assert costs(owner) == [0] * 4


def test_a_reply_comes_with_its_tokens_and_rupees(gateway: Gateway, models: FakeModels) -> None:
    # The second one comes from the cache. The 20 tokens out hold 15 of hidden thinking.
    assert [gateway.ask(HAIKU, MESSAGES) for _ in range(2)] == [ChatReply("A secret answer.", 100, 20, 0.04)] * 2
    assert len(models.asked) == 1


@pytest.mark.parametrize(
    ("model", "reply", "kept"),
    [
        (GEMINI, chat_reply(None, "length"), ""),
        (GEMINI, chat_reply(None), ""),
        (GEMINI, chat_reply("Half a secret", "length"), "Half a secret"),
        (HAIKU, message_reply(None, "max_tokens"), ""),
        (HAIKU, message_reply(None), ""),
        (HAIKU, message_reply("Half a secret", "max_tokens"), "Half a secret"),
        (HAIKU, message_reply(None, "refusal"), ""),
        (HAIKU, message_reply("Half a secret", "refusal"), "Half a secret"),
        (HAIKU, message_reply("Half a secret", "a new reason"), "Half a secret"),
        (HAIKU, message_reply("Half a secret", None), "Half a secret"),
    ],
)
def test_a_cut_off_or_refused_answer_is_an_error_and_is_not_paid_twice(
    gateway: Gateway,
    models: FakeModels,
    owner: psycopg.Connection,
    model: ChatModel,
    reply: tuple[int, Any],
    kept: str,
) -> None:
    models.next = [reply]
    for _ in range(2):
        with pytest.raises(NoAnswerError) as raised:
            gateway.ask(model, MESSAGES)
        assert raised.value.reply == ChatReply(kept, 100, 20, 0.04)
        assert "secret" not in "".join(traceback.format_exception(raised.value))
    assert (len(models.asked), costs(owner)) == (1, [0.04])


def test_only_the_text_blocks_of_a_reply_are_the_answer(gateway: Gateway, models: FakeModels) -> None:
    status, reply = message_reply("Two ")
    reply["content"] += [{"type": "something new", "text": "secret"}, {"type": "text", "text": "parts."}]
    models.next = [(status, reply)]
    assert gateway.ask(HAIKU, MESSAGES).text == "Two parts."


def test_what_a_reply_does_not_say_about_its_cost_stays_at_the_most(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection
) -> None:
    models.next = [(200, answered(cache_read_input_tokens=None, output_tokens=7))]
    reply = gateway.ask(HAIKU, MESSAGES)
    assert (reply.input_tokens, reply.output_tokens) == (1, 7)
    # 4,000 tokens out at $0.50 per 1M and Rs 120 per dollar are Rs 0.24, and the question comes on top.
    assert costs(owner) == [reply.rupees] == [pytest.approx(0.2406, abs=0.0003)]


def test_the_real_neurons_of_a_rerank_are_counted(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    # The model reads up to 512 tokens a text, and bills every text as long as the longest: 7.24 neurons for 50.
    add_past_call(owner, "cloudflare", 7493, fake_time.now)
    texts = ["short"] * 50
    with pytest.raises(LimitReachedError):
        gateway.rerank("Why?", texts, 10)
    owner.execute("TRUNCATE model_calls")
    gateway.rerank("Why?", texts, 10)
    models.next = [(200, ranked(1, 0))]
    gateway.rerank("How?", ["a", "b"], 2)
    # The second reply does not say what it used, so the most it can be stays counted.
    assert costs(owner) == [0.42, pytest.approx(2 * 512 * 283 / 1e6)]


def test_calls_are_paced(gateway: Gateway, owner: psycopg.Connection) -> None:
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda number: gateway.ask(HAIKU, [{"role": "user", "content": str(number)}]), range(8)))
    starts = [start for (start,) in owner.execute("SELECT started_at FROM model_calls ORDER BY started_at")]
    assert min(later - earlier for earlier, later in pairwise(starts)) >= timedelta(seconds=1)


def test_a_call_waits_for_its_turn(gateway: Gateway, fake_time: FakeTime) -> None:
    for question in ("Why?", "How?"):
        gateway.ask(HAIKU, [{"role": "user", "content": question}])
    for question in ("Why?", "How?"):
        gateway.embed_question(question)
    assert [wait for wait in fake_time.sleeps if wait > 0] == [1, 0.03]


def test_each_call_is_logged_and_traced_without_text(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection
) -> None:
    gateway.ask(HAIKU, MESSAGES)
    gateway.embed_question("A secret question?")
    gateway.rerank("A secret question?", ["A secret text."] * 3, 1)
    log = owner.execute(
        "SELECT provider, model, cost, input_tokens, output_tokens, finish_reason FROM model_calls ORDER BY id"
    ).fetchall()
    assert log == [
        ("aicredits", HAIKU, 0.04, 100, 20, "end_turn"),
        # The neurons of its three copies, and the tokens of one.
        ("cloudflare", llm.EMBEDDING_MODEL, pytest.approx(3 * 0.154), 1000, 0, None),
        ("cloudflare", llm.RERANK_MODEL, 0.42, 3 * 512, 0, None),
    ]
    without_reply = owner.execute("SELECT to_jsonb(model_calls) - 'reply' FROM model_calls").fetchall()
    assert owner.execute("SELECT min(latency_seconds) > 0 FROM model_calls").fetchone() == (True,)
    # Sent beside the calls, so in any order.
    assert eventually(lambda: len(models.traces) == 3)
    assert json.dumps(models.traces).count("0.0400 rupees") == 1
    assert "secret" not in json.dumps([without_reply, models.traces])


def test_vectors_come_back_in_the_order_asked_and_are_not_kept_twice(
    gateway: Gateway, owner: psycopg.Connection
) -> None:
    first, second = gateway.embed_passages([("Leave", "25 vacation days."), ("Offices", "Two.")])
    assert (first[1], second[1]) == (1, 0)
    assert owner.execute("SELECT count(*) FROM model_calls WHERE reply IS NULL").fetchone() == (1,)


def vectors(*found: list[float]) -> dict[str, Any]:
    return {"result": {"data": [{"index": index, "embedding": vector} for index, vector in enumerate(found)]}}


def ranked(*places: int) -> dict[str, Any]:
    return {"result": {"response": [{"id": place, "score": 0.5} for place in places]}}


def answered(stop_reason: str = "end_turn", **usage: Any) -> dict[str, Any]:
    content = [{"type": "text", "text": "secret"}]
    return {"content": content, "stop_reason": stop_reason, "usage": {"input_tokens": 1, "output_tokens": 1, **usage}}


def graded(finish_reason: str = "stop", **usage: Any) -> dict[str, Any]:
    choice = {"message": {"content": "secret"}, "finish_reason": finish_reason}
    return {"choices": [choice], "usage": {"prompt_tokens": 1, **usage}}


GOOD_VECTOR = [0.5] * llm.VECTOR_SIZE


@pytest.mark.parametrize(
    ("kind", "reply"),
    [
        *(("rerank", ranked(*places)) for places in [(0, 3), (0, -1), (1, 1), (0, 1, 1), (0, 1, 2), (0,), ()]),
        ("rerank", {"result": {"response": [{"id": 0, "score": "NaN"}, {"id": 1, "score": 1}]}}),
        ("rerank", ["secret"]),
        *(("embed", vectors([0.5] * size)) for size in (0, 1, llm.VECTOR_SIZE - 1, llm.VECTOR_SIZE + 1)),
        *(("embed", vectors([number, *GOOD_VECTOR[1:]])) for number in (1e300, -1e300)),
        *(("embed", vectors(*found)) for found in ([], [GOOD_VECTOR, GOOD_VECTOR])),
        ("embed", {"result": {"data": [{"index": 1, "embedding": GOOD_VECTOR}]}}),
        *(("ask", answered(cost=cost)) for cost in (-1, "NaN")),
        *(
            ("ask", answered(**{name: tokens}))  # type: ignore[arg-type]
            for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
            for tokens in (-1, 2**29)
        ),
        ("ask", answered(stop_reason="secret\0")),
        ("ask", graded()),
        *(("grade", graded(cost=cost)) for cost in (-1, "NaN")),
        *(("grade", graded(prompt_tokens=tokens)) for tokens in (-1, 2**31)),
        *(("grade", graded(total_tokens=tokens)) for tokens in (-1, 2**31)),
        ("grade", graded(finish_reason="secret\0")),
        ("grade", answered()),
        # Too deep for Python to read.
        *((kind, b"[" * 100_000) for kind in ("ask", "embed", "rerank")),
        *(("ask", json.dumps(answered(extra=0)).replace("0", odd).encode()) for odd in ("NaN", "-Infinity", "1e999")),
    ],
)
def test_an_unusable_reply_is_counted_but_not_kept(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, kind: str, reply: Any
) -> None:
    ask: Callable[[], object] = {
        "rerank": lambda: gateway.rerank("Why?", ["a", "b", "c"], 2),
        "embed": lambda: gateway.embed_question("Why?"),
        "ask": lambda: gateway.ask(HAIKU, MESSAGES),
        "grade": lambda: gateway.ask(GEMINI, MESSAGES),
    }[kind]
    copies = llm.QUESTION_COPIES if kind == "embed" else 1
    models.next = [(200, reply)] * copies
    with pytest.raises(ModelUnavailableError) as raised:
        ask()
    assert "secret" not in "".join(traceback.format_exception(raised.value))
    [cost] = costs(owner)
    assert (len(models.asked), cost > 0) == (copies, True)
    ask()
    assert len(models.asked) == 2 * copies


def test_a_missing_vector_is_an_error(gateway: Gateway, models: FakeModels) -> None:
    models.next = [(200, vectors(GOOD_VECTOR))]
    with pytest.raises(ModelUnavailableError, match="what was asked for"):
        gateway.embed_passages([("Leave", "25 vacation days."), ("Offices", "Two.")])


def test_text_that_postgres_finds_odd_is_kept(gateway: Gateway, models: FakeModels) -> None:
    models.next = [(200, {**message_reply("A NUL \0.")[1], "thinking": "Half an emoji \ud83d"})]
    assert [gateway.ask(HAIKU, MESSAGES).text for _ in range(2)] == ["A NUL \0."] * 2
    assert len(models.asked) == 1


def test_the_highest_score_comes_first(gateway: Gateway, models: FakeModels) -> None:
    models.next = [(200, {"result": {"response": [{"id": 0, "score": 0.1}, {"id": 1, "score": 0.9}]}})]
    assert gateway.rerank("Why?", ["a", "b"], 2) == [1, 0]


@pytest.mark.parametrize("address", ["http://127.0.0.1:1", "langfuse.example"])
def test_a_lost_trace_does_not_lose_the_answer(
    database_url: str,
    gateway: Gateway,
    fake_time: FakeTime,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    address: str,
) -> None:
    monkeypatch.setenv("LANGFUSE_BASE_URL", address)
    untraced = Gateway(database_url, "test-account", "", "", fake_time.clock, fake_time.sleep, spending_cap=0.5)
    assert untraced.ask(HAIKU, MESSAGES).text == "A secret answer."
    assert eventually(lambda: "Trace lost" in caplog.text)
    assert "secret" not in caplog.text


def test_an_answer_does_not_wait_for_its_trace(
    gateway: Gateway, models: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Longer than the wait below: giving up on the trace is not the same as not waiting.
    monkeypatch.setattr(tracing, "TRACE_TIMEOUT_SECONDS", 30)
    answered = threading.Event()
    answer_was_first: list[bool] = []

    def hold_the_trace(name: str) -> None:
        if name == "langfuse":
            answer_was_first.append(answered.wait(timeout=10))

    models.before_reply = hold_the_trace
    gateway.ask(HAIKU, MESSAGES)
    answered.set()
    assert eventually(lambda: len(models.traces) == 1)
    assert answer_was_first == [True]


@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError()])
def test_a_lost_trace_is_logged_with_its_request(
    gateway: Gateway, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise error

    monkeypatch.setattr(tracing, "urlopen", fail)
    logging.setLogRecordFactory(RequestLogRecord)

    def request() -> str:
        request_id = start_request()
        gateway.ask(HAIKU, MESSAGES)
        return request_id

    request_id = copy_context().run(request)
    assert eventually(lambda: f"[{request_id}] Trace lost" in caplog.text)


def takes(fake_time: FakeTime, seconds: dict[str, float]) -> Callable[[str], None]:
    """A provider that is this slow, by model."""

    def wait(model: str) -> None:
        fake_time.now += timedelta(seconds=seconds.get(model, 0))

    return wait


def test_the_time_of_an_answer_is_split_into_its_steps(
    gateway: Gateway, models: FakeModels, fake_time: FakeTime
) -> None:
    models.before_reply = for_the_first(llm.EMBEDDING_MODEL, lambda: fake_time.sleep(1))
    one_answer = gateway.for_one_answer()
    one_answer.embed_question("Why?")
    models.before_reply = takes(fake_time, {llm.RERANK_MODEL: 2, HAIKU: 4})
    fake_time.now += timedelta(seconds=0.5)
    one_answer.rerank("Why?", ["a"], 1)
    one_answer.ask(HAIKU, MESSAGES)
    took = one_answer.time()
    assert took.steps == pytest.approx({"embedding": 1, "reranking": 2, "answer model": 4, "rest": 0.5})
    assert took.seconds == pytest.approx(7.5)


def test_the_wait_for_pacing_is_kept_apart(gateway: Gateway, models: FakeModels, fake_time: FakeTime) -> None:
    gateway.ask(HAIKU, MESSAGES)
    models.before_reply = takes(fake_time, {HAIKU: 3})
    one_answer = gateway.for_one_answer()
    one_answer.ask(HAIKU, [*MESSAGES, *MESSAGES])
    took = one_answer.time()
    assert (took.seconds, took.pacing_seconds, took.steps["answer model"]) == (3, 1, 3)


def test_a_wait_before_another_try_belongs_to_the_answer(gateway: Gateway, models: FakeModels) -> None:
    models.next = [(503, {})]
    one_answer = gateway.for_one_answer()
    one_answer.ask(HAIKU, MESSAGES)
    took = one_answer.time()
    assert (took.seconds, took.pacing_seconds, took.steps["answer model"]) == (2, 0, 2)


def test_a_reply_from_the_cache_is_marked(gateway: Gateway) -> None:
    first, second = gateway.for_one_answer(), gateway.for_one_answer()
    first.ask(HAIKU, MESSAGES)
    second.ask(HAIKU, MESSAGES)
    # One reply from the cache is enough.
    second.embed_question("Why?")
    assert (first.time().from_cache, second.time().from_cache) == (False, True)


def test_a_fresh_answer_is_asked_again_and_changes_no_saved_one(gateway: Gateway, models: FakeModels) -> None:
    gateway.ask(HAIKU, MESSAGES)
    models.chat = lambda _: "Another answer."
    fresh = gateway.for_one_answer(fresh=True)
    assert fresh.ask(HAIKU, MESSAGES).text == "Another answer."
    assert not fresh.time().from_cache
    assert gateway.ask(HAIKU, MESSAGES).text == "A secret answer."
    assert len(models.asked) == 2


def test_no_other_try_starts_that_could_not_finish_in_time(
    gateway: Gateway, models: FakeModels, fake_time: FakeTime
) -> None:
    models.next = [(503, {})] * 9
    # Not "within 20 seconds": it is given up after 10.
    with pytest.raises(ModelUnavailableError, match="no time is left"):
        gateway.for_one_answer(limit_seconds=20).ask(HAIKU, MESSAGES)
    # The third wait of 20 seconds would end after 30.
    assert [wait for wait in fake_time.sleeps if wait > 0] == [2, 8]
    assert len(models.asked) == 3


def test_a_call_whose_turn_comes_too_late_takes_no_turn(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, fake_time: FakeTime
) -> None:
    add_past_call(owner, "aicredits", 0, fake_time.now + timedelta(days=1))
    with pytest.raises(AnswerStoppedError):
        gateway.for_one_answer(limit_seconds=20).ask(HAIKU, MESSAGES)
    # No row, so it neither costs anything nor holds up the calls of other answers.
    assert (models.asked, costs(owner), fake_time.sleeps) == ([], [0], [])


def test_a_saved_reply_comes_too_late_as_well(gateway: Gateway, fake_time: FakeTime) -> None:
    gateway.ask(HAIKU, MESSAGES)
    one_answer = gateway.for_one_answer(limit_seconds=20)
    # Spent outside the gateway, by Postgres.
    fake_time.now += timedelta(seconds=20)
    with pytest.raises(AnswerStoppedError):
        one_answer.ask(HAIKU, MESSAGES)


def test_a_call_that_hangs_is_stopped_too(gateway: Gateway, models: FakeModels, owner: psycopg.Connection) -> None:
    provider_goes_on = threading.Event()

    def hang(asked: dict[str, Any]) -> str:
        if len(asked["messages"][0]["content"]) == 1:
            assert provider_goes_on.wait(timeout=30)
        return "A secret answer."

    models.chat = hang
    before = {*threading.enumerate()}
    try:
        # Real seconds: the clock of the tests stands still while the provider hangs.
        with pytest.raises(AnswerStoppedError):
            gateway.for_one_answer(limit_seconds=0.1).ask(HAIKU, MESSAGES)
        left_behind = [thread for thread in {*threading.enumerate()} - before if thread.name.startswith("model call")]
        # Another answer is not held up by it.
        assert gateway.for_one_answer(limit_seconds=20).ask(HAIKU, [*MESSAGES, *MESSAGES]).text == "A secret answer."
    finally:
        provider_goes_on.set()
    assert len(left_behind) == 1
    left_behind[0].join(timeout=20)
    assert not left_behind[0].is_alive()
    # It may be charged, so it stays counted at the most it can cost, also after its reply came.
    rows = owner.execute("SELECT cost > 0.1, reply IS NULL FROM model_calls ORDER BY id").fetchall()
    assert rows == [(True, True), (False, False)]


LOCKED_TABLE = "LOCK TABLE model_calls"


@pytest.mark.parametrize("lock", [LOCKED_TABLE, f"SELECT pg_advisory_xact_lock({llm.MODEL_CALLS_LOCK})"])
def test_a_database_that_hangs_before_a_call_stops_the_answer(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection, database_url: str, lock: LiteralString
) -> None:
    with held(database_url, lock) as take_lock:
        take_lock()
        with pytest.raises(AnswerStoppedError, match="Please ask again"):
            gateway.for_one_answer(limit_seconds=0.2).ask(HAIKU, MESSAGES)
    assert (models.asked, costs(owner)) == ([], [])


@pytest.mark.parametrize("reply", [None, (503, {})])
def test_a_database_that_hangs_after_a_call_stops_the_answer(
    gateway: Gateway,
    models: FakeModels,
    owner: psycopg.Connection,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    reply: tuple[int, Any] | None,
) -> None:
    monkeypatch.setattr(llm, "SAVING_SECONDS", 0.2)
    models.next = [reply]
    with held(database_url, LOCKED_TABLE) as take_lock:
        models.before_reply = lambda _: take_lock()
        # On the clock of the tests no time passes, so all of it is left when the reply comes.
        with pytest.raises(AnswerStoppedError):
            gateway.for_one_answer(limit_seconds=1).ask(HAIKU, MESSAGES)
    # What it cost could not be written down, so it stays counted at the most.
    assert [cost > 0.1 for cost in costs(owner)] == [True]


def test_a_paid_reply_that_comes_too_late_is_still_saved(
    gateway: Gateway, models: FakeModels, fake_time: FakeTime, owner: psycopg.Connection
) -> None:
    models.before_reply = takes(fake_time, {HAIKU: 25})
    with pytest.raises(AnswerStoppedError):
        gateway.for_one_answer(limit_seconds=20).ask(HAIKU, MESSAGES)
    assert owner.execute("SELECT cost, reply IS NOT NULL FROM model_calls").fetchall() == [(0.04, True)]


def test_a_question_is_embedded_three_times_at_once_but_passages_only_once(
    gateway: Gateway, models: FakeModels, owner: psycopg.Connection
) -> None:
    all_here = threading.Barrier(3)

    def wait_for_all(_: str) -> None:
        all_here.wait(timeout=10)

    models.before_reply = wait_for_all
    gateway.embed_question("Why?")
    assert models.asked == [models.asked[0]] * 3
    models.before_reply = lambda _: None
    gateway.embed_passages([("Leave", "25 vacation days.")])
    assert len(models.asked) == 4
    # Each copy uses 1,000 tokens, 0.154 neurons. One row holds all three.
    assert costs(owner) == [pytest.approx(3 * 0.154), pytest.approx(0.154)]


@pytest.mark.parametrize("limit_seconds", [None, 20])
def test_the_first_good_embedding_counts_and_the_others_are_not_waited_for(
    gateway: Gateway, models: FakeModels, limit_seconds: float | None
) -> None:
    provider_goes_on = threading.Event()
    arrived = count()
    waited: list[bool] = []

    def hang_twice(_: str) -> None:
        if next(arrived) < 2:
            waited.append(provider_goes_on.wait(timeout=10))

    models.before_reply = hang_twice
    vector = gateway.for_one_answer(limit_seconds).embed_question("Why?")
    provider_goes_on.set()
    assert (len(vector), eventually(lambda: waited == [True, True])) == (llm.VECTOR_SIZE, True)


def test_one_good_embedding_of_three_is_enough(gateway: Gateway, models: FakeModels, owner: psycopg.Connection) -> None:
    models.next = [(400, {}), (200, vectors([0.5])), None]
    assert len(gateway.embed_question("Why?")) == llm.VECTOR_SIZE
    assert len(models.asked) == 3
    assert costs(owner) == [pytest.approx(3 * 0.154)]


def test_only_when_all_three_fail_is_the_question_asked_again(
    gateway: Gateway, models: FakeModels, fake_time: FakeTime
) -> None:
    models.next = [(503, {})] * 3
    gateway.embed_question("Why?")
    assert (len(models.asked), [wait for wait in fake_time.sleeps if wait > 0]) == (6, [2])


@pytest.mark.parametrize("busy", [(503, {}), (529, {}), "drop", (200, b"not JSON")])
@pytest.mark.parametrize("place", range(3))
@pytest.mark.parametrize("other", [(400, {}), (200, {"result": {}})])
def test_one_busy_copy_of_three_that_fail_is_enough_to_ask_again(
    gateway: Gateway, models: FakeModels, busy: Any, place: int, other: Any
) -> None:
    models.next = [other] * 3
    models.next[place] = busy
    assert len(gateway.embed_question("Why?")) == llm.VECTOR_SIZE
    assert len(models.asked) == 6


@pytest.mark.parametrize("failure", [(400, {}), (200, {"result": {}})])
def test_three_copies_that_are_not_busy_are_not_asked_again(gateway: Gateway, models: FakeModels, failure: Any) -> None:
    models.next = [failure] * 3
    with pytest.raises(ModelUnavailableError):
        gateway.embed_question("Why?")
    assert len(models.asked) == 3


def test_a_late_query_gets_only_the_seconds_that_are_left(
    database_url: str, gateway: Gateway, models: FakeModels, fake_time: FakeTime
) -> None:
    with psycopg.connect(database_url, autocommit=True) as watcher, held(database_url, LOCKED_TABLE) as take_lock:

        def clock() -> datetime:
            """19.8 seconds are over as soon as the booking has its lock."""
            waited = watcher.execute(
                "SELECT count(*) FROM pg_locks"
                " WHERE locktype = 'advisory' AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
            ).fetchall()[0][0]
            return fake_time.now + timedelta(seconds=19.8 * waited)

        # Fresh, so that the booking is the first to need the database.
        late = Gateway(database_url, "test-account", "", "", clock, fake_time.sleep, spending_cap=0.5)
        late = late.for_one_answer(20, fresh=True)
        take_lock()
        with pytest.raises(AnswerStoppedError):
            late.ask(HAIKU, MESSAGES)
    assert models.asked == []


def test_a_database_that_takes_no_connection_stops_the_answer() -> None:
    with socket.create_server(("127.0.0.1", 0)) as silent:
        # Without its limit the test fails after 10 seconds.
        hang_up = threading.Timer(10, silent.close)
        hang_up.start()
        nowhere = Gateway(f"postgresql://127.0.0.1:{silent.getsockname()[1]}/none", "", "", "", spending_cap=0.5)
        with pytest.raises(AnswerStoppedError):
            nowhere.for_one_answer(limit_seconds=0.2).ask(HAIKU, MESSAGES)
        hang_up.cancel()


def test_an_error_page_that_hangs_is_left_behind_too(gateway: Gateway, monkeypatch: pytest.MonkeyPatch) -> None:
    page_goes_on = threading.Event()

    class HangingPage(BytesIO):
        def read(self, *_: object) -> bytes:
            page_goes_on.wait(timeout=30)
            return b"{}"

    def refuse(request: Request, **_: object) -> None:
        raise HTTPError(request.full_url, 429, "", Message(), HangingPage())

    monkeypatch.setattr(llm, "urlopen", refuse)
    try:
        with pytest.raises(AnswerStoppedError):
            gateway.for_one_answer(limit_seconds=0.1).embed_question("Why?")
    finally:
        page_goes_on.set()


def test_half_set_tracing_keys_stop_the_start(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "public")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    with pytest.raises(SystemExit, match="LANGFUSE_SECRET_KEY"):
        Gateway(database_url, "", "", "", spending_cap=0.5)
