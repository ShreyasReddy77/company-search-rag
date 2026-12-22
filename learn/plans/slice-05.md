# Slice 05 - Search readable passages, through one model gateway (#6)

**What:** a question and an employee go in, the 10 best passages that employee may read come out. **Why:** the answers (#7) can
only be as good, and as safe, as what search hands to the model. Built with fake models: no real model runs in this ticket.

```mermaid
flowchart LR
    Q["Question + employee"] --> K["Keyword search<br/>locks 1 + 2 inside the query"]
    Q -->|"question as a vector"| V["Vector search<br/>locks 1 + 2 inside the query"]
    K --> M["Merge by rank<br/>top 50"]
    V --> M
    M --> R["Rerank to 10"]
    G["llm.py<br/>the only way to a model"]
    V -.-> G
    R -.-> G
    P["Documents, split<br/>into passages"] -->|"once, by a command"| DB[("Postgres")]
    DB --- K
    DB --- V
```

## Tried first (22 Dec, no model, scratch database, since dropped)

A scratch script split all 8,000 documents into 36,919 passages (177 MB with vectors and keywords) and asked the 50 practice
questions as their allowed asker. These numbers only chose the design; the build measures them again with a saved command.

| Keyword ranking | A gold document in the top 10 passages | In the top 50 | Median time |
|---|---|---|---|
| Postgres `ts_rank` | 44 of 50 | 46 of 50 | 44 ms |
| Postgres `ts_rank_cd` | 39 of 50 | 43 of 50 | 95 ms |
| **`ts_rank` per word, rare words count more** | **47 of 50** | **48 of 50** | 223 ms (slowest 634) |

Exact vector search with random vectors, for the employee who can read the most (2,221 documents): median 101 ms with both
locks on. So no vector index, as the spec hoped.

## What gets built

| File | What |
|---|---|
| `llm.py` | `Gateway`: embed passages, embed a question, rerank, ask a chat model. Hides the allowed list, cache, pacing, both limits, retries, log |
| `tracing.py` | From Tally: one Langfuse trace per call, sent only when the keys are set |
| `migrations/0005_search.sql` | `passages` with its own lock 2, and `model_calls`: log, cache and counter in one table |
| `passages.py` | Splits documents; the command that fills `passages` and carries on where it stopped |
| `search.py` | The two searches, the merge and the rerank |
| `access.py` | Startup also refuses a `passages` table without lock 2 |
| `measure_search.py` | The saved command behind the search numbers |

New dependencies: none (`urllib`, as in `sign_in.py`; pgvector is already in the Postgres image and on Neon).

## How the locks reach passages

- **Lock 1:** both searches join `documents` and use the same `MAY_READ` condition. No second copy of the rule.
- **Lock 2:** a passage is visible only if its document is, so Postgres applies the policy that `documents` already has.
- **Rare words** are counted over the passages this employee may read, so a hidden document can't even change the order.

## Options

| Part | Option | Good | Bad | Chosen? |
|---|---|---|---|---|
| Keyword ranking | Rare words count more | Best on the practice set | Slowest of the three | Yes |
| | Plain `ts_rank` | One line, 5 times faster | Misses 3 more questions in the top 10 | |
| Log and cache | One Postgres table | The limits are counted from it, also on Vercel, where files don't last | The eval workflow must save and restore it (#8) | Yes |
| | Files, as in Tally | Already works there | The live site would need a second way to count | |
| Merge | By rank (reciprocal rank fusion) | Needs no tuning, scores don't have to compare | Ignores how sure each search is | Yes |
| | Weighted scores | Can be better | Weights to tune on only 50 questions | |

## Assumptions: say if any is wrong

1. **A passage is at most 1,500 characters**, cut at blank lines, with the document's title added. No overlap.
2. **The chat call for #7 is built here too**, because the spending cap belongs to the gateway. Only fakes call it.
3. **Spending cap Rs 100**, counted over all calls in that database, before each call, at the price of the longest possible
   answer. The laptop, GitHub and the live site have different databases, so the budget on the aicredits key is the real
   limit across all of them. The same goes for Cloudflare's 75%; there, going over is an error, never a charge.
4. **Traces and the log never hold question or document text**, only IDs, tokens, cost and times. The cache does hold replies, so the
   site's limited role gets no access to that table.
5. **Retries wait 2, 8 and 20 seconds**, not Tally's 15 to 180, because a visitor will be waiting. "Daily limit used up" is
   not retried.
6. **The real vectors are made in #7**, from the laptop, on Cloudflare's free plan (my estimate: about 1,600 of 10,000
   neurons). Until then the vector column is empty.
7. **Search is not on the live site yet** (#9), but its table must be there before the push, because the site checks lock 2 when
   it starts.

## Checks first (K2)

- Gateway: `test_same_question_twice_calls_the_model_once`; `test_a_model_off_the_allowed_list_is_refused`;
  `test_calls_stop_at_75_percent_of_the_daily_limit` and start again after 00:00 UTC; `test_a_call_that_could_pass_the_spending_cap_is_refused`;
  `test_a_busy_provider_is_retried`, never with another model; `test_a_used_up_daily_limit_is_not_retried`;
  `test_calls_are_paced`; `test_each_call_is_logged_and_traced_without_text`
- `test_models_are_never_sent_a_passage_the_employee_may_not_read`: every employee, both locks, lock 1 alone, lock 2 alone
- `test_an_exact_word_finds_its_document`: a name, a ticket number; `test_a_reworded_question_finds_its_document` (a fake
  embedding that knows the two mean the same)
- `test_search_applies_removals_and_deletions` on the next search, only for that visitor
- `test_search_returns_10_of_the_50_it_reranked`; `test_no_readable_match_returns_nothing`, without calling the reranker
- `test_a_stopped_embedding_run_carries_on`: no passage embedded twice
- Full-size table: search time for the five cast members and the employee who reads the most, written down with its command

## Order

Migration and passages, then the gateway, then search, then the measurement. One session. Before the push, the new tables go to
Neon with `prepare_site`; I look the address up through 1.1.1.1 for that one command, so Windows' DNS stays as it is.

## Changed while building (22 Dec)

- **The numbers now come from the saved command:** 36,912 passages, a gold document in the top 10 for 47 of 50 and in the top 50 for
  48, keyword median 407 ms for the employee who reads the most (README.md, NOTES.md). Still no index.
- **A third check of lock 1:** the texts are read again under both locks after the question was embedded, so access removed during
  that call counts too.
- **`test_a_stopped_embedding_run_carries_on`** checks the function; one more test runs the command itself.
- **For #9:** the site's role can't use `model_calls`, so the live gateway needs a database role of its own.

## Build notes (22 Dec), so the next session need not read the sources again

Step 1, done: migration 0005, `passages.py`, lock 2 on `passages`, `test_passages.py`.

**Provider facts** (Cloudflare's docs, read 22 Dec)

- `POST https://api.cloudflare.com/client/v4/accounts/{id}/ai/run/{model}`; replies sit in `result`, errors in `errors[].code`.
- embeddinggemma-2: `{"input": [texts], "dimensions": 768}` gives `data[].index`, `data[].embedding`, `usage.prompt_tokens`.
  Limit 3,000 requests a minute. Most texts per call: not stated.
- bge-reranker-base: `{"query", "contexts": [{"text"}], "top_k"}` gives `response[]`; its `id` and `score` fields are not in the
  docs, so check them in the pilot. Limit 2,000 a minute (read from its "Text Classification" label).
- aicredits: `POST https://api.aicredits.in/v1/chat/completions`, body and reply as in Tally's `llm.py`, `usage.cost` in rupees.

**Gateway** (`urllib`; takes its own database address, a clock and a sleep; tests point its two URLs at a local fake server)

- Each attempt first saves a `model_calls` row at the most it can cost, under one advisory lock that also counts both limits and
  picks the pacing slot. The reply then replaces that cost.
- Most a paid call can cost: one token per byte sent, plus `max_tokens`, at a cautious rupee rate. Cloudflare: characters / 3.
- A refusal (4xx, 503) sets the cost to 0. A time-out (408 too) or any other error keeps it, because the provider may have charged.
- Passage vectors are not cached in `model_calls`: `passages.embedding` holds them, and the free Neon database is small.
- Error messages and traces never hold request or reply text. Tracing uses `LANGFUSE_BASE_URL`.

**Search:** `search(employee, gateway, question)`, using `access.MAY_READ` at call time so that tests can switch lock 1 off

- Keyword: a materialized list of readable passages, one `ts_rank` per word of the question, times how rare the word is in that
  list. Quote each word for `tsquery` (double `'` and `\`). No GIN index: Postgres can't use one behind row level security.
- Vector: `ORDER BY embedding <=> question`, exact. Merge by rank with k = 60, then read the texts with `MAY_READ` again.
- `passages --embed` fills the empty vectors in batches, one commit each. Not run before #7.

**`measure_search.py`:** practice questions only. Empty vectors get random ones inside a transaction that is rolled back; it runs
as `company_search_app` (`SET LOCAL ROLE`), with employee and visitor set by hand, because most employees have no sign-in.
