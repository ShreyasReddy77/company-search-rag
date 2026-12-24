# Slice 08 - Speed: 19 of 20 answers within 10 seconds, stopped at 20 (#14)

**What:** stop waiting for Langfuse, write down how long each answer takes, and stop an answer after 20 seconds. **Why:** about 6 of 50 answers take longer than 10
seconds today, and 2 of those seconds are spent waiting for our own trace of each model call.

```mermaid
flowchart LR
    Q["Question"] --> E["Embedding"] --> D["Both searches"] --> R["Reranker"] --> M["Answer model"] --> C["Check"] --> A["Answer"]
    E & R & M -. "New: beside the answer,<br/>nobody waits" .-> L["Langfuse"]
    T["New: one clock per answer,<br/>stops it at 20 s"] --- E & R & M
```

## Read this first: no answer has to change

What the model is sent stays the same, byte for byte. So this ticket cannot win or lose a correct answer, and the saved answers of `e18ef513` (40 of 50 read as right, 37
graded; prompt-only 34 and 33) come back from the cache for Rs 0 under the new setup name. Only the times need new answers, because a cached reply has none.

I expect **48 or 49 of 50 within 10 seconds; 48 are needed.** That is close. My guess is 8 in 10 that the one paid run shows it.

## Where the time goes today

The 50 allowed practice questions, ours. Search was run fresh on 24 Dec, one question at a time. The answer model's seconds are those of the saved answers.

| Step | Middle | 19 of 20 under | Slowest |
|---|---|---|---|
| Embedding the question, its trace included | 1.28 | 2.37 | 3.51 |
| Keyword search / vector search (Postgres on this laptop) | 0.22 / 0.09 | 0.61 / 0.31 | 1.18 / 0.70 |
| Reranker, its trace included | 1.45 | 2.13 | 2.17 |
| Answer model, without its trace | 2.94 | 6.20 | 11.68 |
| Checks, reading whole documents, pacing with one asker | under 0.02 | under 0.02 | under 0.1 |
| **All, with the answer's own trace** | **6.8** | **11.8** | **15.4** |

**Within 10 seconds: 44 of 50.** There is no second model call and no repair. This is a sum of two runs, not one measured run; no record holds a time yet.

What makes an answer slow:

- **Waiting for Langfuse: about 0.7 s after each of the 3 model calls, 2.1 s per answer.** `tracing.py` sends the trace before the answer goes on. It has a `shortcut:` comment about this.
- **How much the model writes.** 1.1 s plus 4.1 s per 1,000 tokens, and that explains nearly all of it (correlation 0.99). The size of the input does not matter (0.06).
- **Most of those tokens are hidden thinking.** An answer has 608 tokens and 519 characters on average, so roughly three quarters is thinking.
- **Chance.** The same input gave 1,134 to 1,719 tokens for `qst_0450`.
- **Now and then the way to the provider.** 26 of 639 calls took over 3 s longer than aicredits.in itself reports, once 82.7 s (the 90.5 s answer). All were on 23 Dec, in runs with many calls at once.

The scripts are outside the repo, in `C:/Users/rambs/.claude/matts-build-loop/company-search/trial-14/`:

```powershell
$t = "C:/Users/rambs/.claude/matts-build-loop/company-search/trial-14"
uv run python $t/today.py            # the answer model, reranker and embedding, from the call log
uv run --env-file .env python $t/search_steps.py 1 one-a 50   # fresh search, 360 neurons
uv run python $t/whole.py one-a      # both added up: 44 of 50
uv run python $t/overhead.py         # time outside the model
docker exec company-search-db psql -U postgres -d company_search -c "SELECT count(*), corr(latency_seconds, output_tokens) AS by_output, corr(latency_seconds, input_tokens) AS by_input, regr_slope(latency_seconds, output_tokens) * 1000 AS per_1000, regr_intercept(latency_seconds, output_tokens) AS start FROM model_calls WHERE model LIKE 'anthropic%' AND id BETWEEN 2419 AND 2786"
```

(The last command counts the 8 draft checks of #13 too: 208 calls.)

## The trial (24 Dec, practice questions only)

Rs 5.38 and 1,222 neurons:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, model, count(*), round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE id BETWEEN 2787 AND 3168 GROUP BY 1, 2 ORDER BY 1, 2"
```

| Tried | Result |
|---|---|
| **Traces sent beside the answer**, keyword search beside the embedding: 20 whole answers, all fresh | **20 of 20 within 10 s.** Middle 4.7, 19 of 20 under 7.3, slowest 8.4 |
| The same search for all 50, plus the saved answer times | 48 of 50 (one at a time), 49 of 50 (8 at once) |
| The same without the keyword search beside the embedding | Also 48 and 49. Saves 0.2 to 0.4 s, so **left out** |
| 8 questions at once instead of 1 | Search is not slower: middle 1.7 and 1.8 s. The eval can keep 8 |
| Less thinking: `reasoning_effort`, `reasoning`, `thinking`, `output_config` | **aicredits.in accepts them and nothing changes.** `qst_0450`, one call each: 1,357 to 1,719 tokens with "low", "high" and "disabled" alike, and it still thinks |
| Low effort through its other address, `/v1/messages`, once | It is accepted there: 1,178 tokens, 810 of them thinking, inside the usual range. Other answers and a second request form, so **left out** |
| Keeping the connection open | Opening one takes 0.05 to 0.07 s. Nothing to win |
| `qst_0345` (16 facts) three times more | The model alone: 9.3, 11.1 and 11.4 s. It will nearly always be over 10 |
| `qst_0262` three times more | 5.6, 7.3 and 8.8 s: can go either way |

```powershell
uv run --env-file .env python $t/whole_fresh.py fresh1 1 answer --first 20   # Rs 2.2, 144 neurons
uv run --env-file .env python $t/whole_fresh.py s1 1 search --first 50       # 360 neurons; "s8 8" for eight at once
uv run python $t/combine.py                                                  # 48 and 49 of 50
uv run --env-file .env python $t/ask.py low 1 1 allowed 0450                 # also high, toff, oclow
uv run --env-file .env python $t/native.py low 0450
uv run python $t/connect.py
```

Run again, the paid ones answer from the cache and show the saved times; a new first word (`fresh2`) buys new answers. Not tried: prompt caching (`"cache": true` in their docs), because it saves
money on a repeated input, and a visitor's question is new; asking for shorter answers, because 40 of 50 is the minimum and missing facts are the usual mistake.

## Checks first (K2)

| Criterion of #14 | Check |
|---|---|
| Each record holds the answer's time and its steps; pacing apart; a cached reply is never a fast one | `test_every_record_holds_how_long_the_answer_and_its_steps_took` (both versions); `test_the_wait_for_pacing_is_kept_apart`; `test_a_wait_before_another_try_belongs_to_the_answer`; `test_a_reply_from_the_cache_is_marked`; `test_a_cached_answer_never_counts_as_a_fast_one` (report) |
| 19 of 20 practice answers within 10 seconds | `run_eval practice --version ours --asked-as allowed --fresh`, then `report`: "Within 10 seconds" at least **48 of 50** |
| Stopped after 20 seconds, with a message, can be asked again | `test_an_answer_that_is_not_ready_after_20_seconds_is_stopped` (fake clock, slow fake model); `test_a_call_that_hangs_is_stopped_too`; `test_no_other_try_starts_that_could_not_finish_in_time`; `test_a_stopped_answer_can_be_asked_again` |
| In the eval a slow answer may finish; three numbers in the report | `test_a_slow_answer_finishes_in_the_eval` (25 s on the fake clock, one whole record); `test_the_report_gives_the_share_the_time_and_the_stopped` |
| Not fewer correct answers | Both versions again under the new setup, from the cache: the comparison below prints `200 of 200 the same`, and Rs 0 spent |
| If only reachable by losing correct answers: stop | Not needed, no answer changes. If the paid run shows 47 or fewer: stop and show him both numbers |
| Paid from the Rs 55 | `SELECT sum(cost)` before and after; stop at Rs 90 in all |
| Comment on the issue: slow check | `test_checking_a_reply_takes_no_longer_than_its_length_allows`: 1,000 and 100 times `<img [D1] `, under 0.5 s. Fails today with 2.5 s |

More: `test_an_answer_does_not_wait_for_its_trace` (the fake Langfuse blocks until the answer is there); `test_old_records_can_still_be_read` (no time in them: "not timed").
V4's four commands pass, and each new test is seen failing once (V9).

## What gets built

1. **`tracing.py`:** `trace` hands the sending to a small pool of 8 threads and returns. Python waits for them at the end of a run, so the eval loses no trace. The sending
   runs in a copy of the request's context, or its log line would lose the request ID (B4). New `shortcut:` comment: on Vercel a trace that is still under way when the answer
   is sent can be lost; look at it in #9. Two old tests read a trace right after the call and now wait for it.
2. **`llm.py`, one clock per answer:** `gateway.for_one_answer(limit_seconds=None, fresh=False)` returns a copy of the gateway that counts for one answer.
   - `time()` gives `AnswerTime`: `seconds` (from the copy's start until now, without pacing), `pacing_seconds`, `steps` (embedding, reranking, answer model, and "rest": Postgres,
     checks and saving), `from_cache` (true when any of its calls was). Retries and the waits between them belong to the answer: a visitor waits for them too. It uses the injected clock.
   - **The 20 seconds sit here**, because every step that can hang for long goes through here. With a limit, each call looks at the clock before it starts, before it waits for
     another try, and after its reply. The request itself runs in its own thread, and we wait only for the seconds that are left. A socket's own time limit starts again with every
     piece of a reply, so it is not enough. That thread touches no database and ends by itself after at most 60 s per read.
   - Out of time raises `AnswerStoppedError`: "This took longer than 20 seconds and was stopped. Please ask again." It must not be an `OSError`, or our own retry would catch it.
     A stopped call stays counted at its highest cost, because it may be charged.
   - `fresh=True` skips the saved replies. New ones are saved beside the old, and the lookup takes the oldest (`ORDER BY id`), so a saved answer never changes under us.
3. **`answer.py`:** `ANSWER_LIMIT_SECONDS = 20` and `answer_in_time(...)`: `answer` with a limited copy, for the site. It also sets Postgres' `statement_timeout` to 20 s for this
   transaction, and turns that error into the same `AnswerStoppedError`. `answer` stays without a limit, for the eval. There is no endpoint for questions yet: #9 calls
   `answer_in_time` and turns the error into a 503 with `Retry-After` (B2).
4. **`answer.py`, the slow check.** Cause: the last tag pattern takes everything from the first `<` to the `>` as one tag. A citation is in it, so only that first `<` gets its space, and
   the whole text is read again, once per `<`: 1,000 rounds. Fix: give every `<` in that piece its space at once (`re.sub(r"<(?=\S)", "< ", tag[0])`). Tried: 2.5 s becomes 0.01 s, all 60
   runs in `test_answer.py` pass, and **0 of 1,120** saved replies come out different (`uv run python $t/check_time.py`). Of 12 other hard texts the slowest takes 0.2 s.
5. **Three comments.** `search.py`: a shorter first line. `search.py`, at `removed`: only the documents given whole are read again here, not the other passages. `answer.py`,
   `_by_document`: D1 is the best document, unless that one was too long to be given whole.
6. **`run_eval.py`:** `time: AnswerTime | None = None` in the record (old files have none) and `fresh: bool = False`. `--fresh` writes `practice-ours-SETUP-fresh.jsonl`, so new answers
   never mix with saved ones. The time is taken before the grading starts. Prompt-only: both askers share one search, so each gets the search's time plus its own. That
   search first makes an employee who may read everything, which no real site does, so its times are no fair comparison; the report says so.
   (Added after the review.) A fresh question gets a line before it is asked, one with its answer and time before the grading, and one with the grade. So a run that stops
   or is killed forgets no slow or failed answer: a question without an answer is not asked again and counts as not within 10 seconds, and a failed grade is only graded
   again. Only a question that our own limit refused may be asked again.
7. **`report.py`:** "Timed, not from the cache", "Within 10 seconds", "19 of 20 stay under (seconds)" (nearest rank), "The site would have stopped at 20 seconds", and the sentence that these
   times come from the test run, not from the live site. The key for answers read by hand gets the `-fresh` ending too, or new answers would be compared with the reading of the old ones.
8. Docs: `NOTES.md`, `MODELS.md` (times, and that thinking settings do nothing there), `SPEC.md` and issue #1 (the result line), glossary ("answer time", "fresh answer", "stopped answer"),
   `learn/DECISIONS.md` (C19), `ARCHITECTURE.md`.

No migration, no new dependency, no new model, no change to a prompt or a request.

## Order of the paid steps

Rs 80.34 are spent in all (74.96 before this ticket). The cap in code stays Rs 100. Rs 15 were left for #13 and #14, now Rs 9.62.

| Step | Rupees | Neurons |
|---|---|---|
| Trial (done) | 5.38 | 1,222 |
| 1. Build, all checks, commit. The setup name is final here | 0 | 0 |
| 2. Both versions, all askers, from the cache. Compare with `e18ef513` | 0 | 0 |
| 3. Ours, allowed, `--fresh`: 50 answers (Rs 0.116 each = 5.8) and their grading (0.8) | 6.6 | 360 |
| **All** | **12.0** | **1,582** |

- Step 2 must cost nothing. If a rupee is spent, the input changed: stop and look. `--fresh` is not used there.
- If a comment changes after step 3, the times would belong to an old setup name. So the review comes before step 3.
- Buying all 200 answers again would cost Rs 25.2 (200 x 0.126) and does not fit. It is not needed, because no request changes. Rs 3.0 are left after step 3: **not enough for a second try.**

```powershell
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:54329/company_search"
uv run --env-file .env python -m company_search.run_eval practice --version ours
uv run --env-file .env python -m company_search.run_eval practice --version prompt_only
uv run --env-file .env python -m company_search.run_eval practice --version ours --asked-as allowed --fresh
uv run python -m company_search.report runs/practice-ours-SETUP-fresh.jsonl runs/practice-prompt_only-SETUP.jsonl
```

The comparison of step 2 (text, passages and grades of all 200) goes into `NOTES.md` with its command. The verdict line of that `report` says NO DECISION, because the fresh file has no blocked askers.

## What could go wrong

- **47 of 50.** One slow embedding (5.7 s once in the trial) or one long thought is enough. Then I stop and show the number. The run is not repeated until it fits. Next to try, for Rs 0: the
  keyword search beside the embedding. After that only less thinking through `/v1/messages`, which changes answers and needs new money.
- **The 50 fresh answers are a second sample.** They are graded and read by hand too, and both counts are published. They can come out under 40 by chance: the input is the same, so it would
  say that 40 was partly luck, not that speed cost an answer. He is told either way.
- **No network or no credit.** Up to 8 fresh questions are under way at once. If the laptop goes offline or aicredits.in refuses, they count as no answer and are not asked again.
  Check both right before the paid run.
- **Another place, other times.** The laptop is in India with its own Postgres. On the live site Postgres is Neon and the server is Vercel, not measured; #9 measures it there.
- **A hung database.** (Corrected after the review, which waited 8 s with a limit of 1 s.) The gateway's own queries get only the seconds that are left, so they end at 20 s; psycopg waits at least 2 s for a connection. To
  write down a call that was made there are 2 s more to connect, for each address of the database, and 2 s for the query. On the visitor's connection each query may take 20 s
  again, and three run between two looks at the clock (both searches and reading the passages), so the worst is 80 s. One slow query ends after at most 40 s. The slowest so far took
  1.2 s. Postgres counts these limits itself: a server that no longer answers at all is not covered.

## Questions for the maintainer

None before building. Only if step 3 shows 47 or fewer, or fewer than 40 of the fresh answers read as right.

## Not checked

The 20 seconds, the new record fields and `--fresh` are designed, not tried. Traces were not looked at in Langfuse; one of the 260 or so sent in the trial was lost to a time-out. Whether Vercel finishes work after the
answer is sent is open. The first eight answers of a run start together, and aicredits.in gets one call a second, so the fresh run also has pacing waits; they are kept apart.
