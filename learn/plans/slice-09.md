# Slice 09 - Ask through the API: conversations, follow-ups, caps and the pot (#9)

**What:** a signed-in employee asks a question on the live site, gets a checked answer with its documents, and asks on. **Why:** until now answers only exist
on the laptop. This ticket puts them behind the login, the caps and the pot, and makes a removal reach old answers too.

```mermaid
flowchart LR
    Q["Question"] --> T1["Transaction 1<br/>who asks, earlier answers<br/>still readable, caps counted"]
    T1 --> K["Transaction 2<br/>keyword search"] --> V["Transaction 3<br/>vector search, texts"] --> W["Transaction 4<br/>documents whole"] --> F["Transaction 5<br/>every document checked again,<br/>answer and audit entry saved"] --> R["Reply"]
    E["Embedding"] -. "beside" .- K
    V -. "reranker" .-> W
    W -. "answer model" .-> F
```

No transaction waits for a model: each one ends before the next model call is waited for.

## Read this first: the first question after a pause is slow

Neon's free plan sleeps after 5 idle minutes, and that can't be turned off. Awake, its database is faster than the laptop. Just woken, the searches of one question took
**9.6 s instead of 0.4**, because all passages have to be fetched again. With the models that is about 15 s, close to the stop at 20. A portfolio visitor is nearly
always the first one after a pause. So this plan adds a **warm-up**: signing in runs both searches once for that employee, after the reply. SPEC.md does not name it (question 3).

## The trial (25 Dec): Rs 0.94 and 189 neurons

Scripts, outside the repo: `C:/Users/rambs/.claude/matts-build-loop/company-search/trial-20/`. The copy of the passages on Neon was in a schema of its own, `trial_20`, now dropped.

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, count(*), round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE id BETWEEN 5274 AND 5331 GROUP BY 1"
```

| Question | Answer |
|---|---|
| Does it fit on Neon? | Yes. 78 MB there now, 319 MB with all 36,912 passages (241 MB). The free limit is 1 GB per project ([Neon's plans](https://neon.com/docs/introduction/plans), and the server's own setting says 1,024 MB) |
| Is the live data the same? | Yes: the 8,000 documents and 214,123 readers have the same checksum as the local ones |
| Search on Neon, awake, both locks, 100 searches (`search_neon.py`, one network round trip of 57 ms taken off) | Keyword: middle 0.09 s, 19 of 20 under 0.25, slowest 0.66. Vector: 0.04 / 0.09 / 0.10. On the laptop: 0.15 / 0.47 / 1.18 and 0.06 / 0.15 / 0.44 |
| Eight searches at once | Keyword: middle 0.13, 19 of 20 under 1.9, slowest 2.2 s |
| Same passages as on the laptop? | The same 50 in the same order for 96 of 100 searches, the same set for 97. Not looked into; another Postgres version and sorting rule |
| Just woken (`cold.py`, `cold2.py`) | Waking 1.7 s. First search, engineer: keyword 6.0, vector 2.6, texts 0.8, whole documents 0.25. A warm-up as Sales (3.8 s) did **not** help the engineer (6.5), so it is needed per employee |
| How long may a question be? (`long.py`, only common words, engineer) | 500 characters 0.9 s, 1,000 characters 1.5 s. The longest practice question has 412 |
| Vercel, free plan ([limits](https://vercel.com/docs/functions/limitations), 11 Dec) | 300 s per request without any setting, so `vercel.json` stays as it is. 500 MB for Python; we have 41 MB of packages, 7 MB of repo, no new package |
| Do traces finish after the reply? | Vercel's Python docs don't say. Its runtime (`vercel_runtime` 0.29.0, `vc_init.py`) ends a request only after the whole app call, and Starlette's `background` is a part of that: `bg.py` shows it for a good reply and for a 503. A free thread, as today, is **not** waited for |
| Empty key ([docs](https://aicredits.in/docs/guides/api-key-controls)) | HTTP 402, `insufficient_quota`, refused before a model runs. A burst can go a little over. Near the end they also shorten `max_tokens`. The budget is only for life if the key has no daily or monthly period |
| Is our own sum of the money right? (`key.py`) | Yes: aicredits.in says Rs 125.799 for the laptop's key, `model_calls` says 125.799. The live key: 0 of 50 used |

**Follow-ups** (`follow.py`, 3 real ones, 6 answers, all read), such as "Who asked for that, and why not longer?" after the question about the keycard audit. The earlier answers are saved ones of setup `752fc2b5`.

- Searched alone, the new question finds **0 of the 5** documents that the earlier answers cited. With the previous question in front: **5 of 5**.
- Given the earlier question and answer, the model answered all 3 from the documents. Without anything earlier it wandered to another customer's audit. With the earlier
  question but its answer hidden, both answers were still good. So a hidden answer does not break the conversation.
- The price: changing the subject. An unrelated question in front pushed a right document out of the first four in 2 of 20 cases (17 instead of 19) and out of the input in 1 (`switch.py`).
- These answers cost Rs 0.10 to 0.19 and took 2 to 6 s, without the search.

**The plan's SQL** ran on a throwaway local database (`draft.sql`, `draft.py`): 30 requests at once from one visitor: 10 counted. 90 visitors at once: 50 counted, and a refused one leaves no row.

## Checks first (K2)

New file `tests/test_ask.py`, a parallel group of its own: `uv run pytest -q tests/test_ask.py`, all passed. Every test goes through the API on a real Postgres with the fake models.

| # | Criterion | Check |
|---|---|---|
| 1 | Answer with its documents; hidden and missing the same | `test_asking_returns_the_answer_with_its_cited_documents`; `test_a_hidden_answer_and_a_missing_one_give_the_same_reply`: once hidden, once deleted from the database: same status, body, model requests and audit entry (so the same time too); both locks, each lock alone |
| 2 | Follow-up searches with both questions | `test_a_follow_up_searches_with_the_previous_question_and_the_new_one`: what the embedding model and the reranker were sent |
| 3 | Old answers checked on every turn and read | `test_an_old_answer_is_hidden_when_any_of_its_documents_is_taken_away`, also one it was given but did not cite, and back after a restore; `test_the_model_is_not_sent_a_hidden_old_answer`; `test_an_answer_built_on_an_earlier_one_is_hidden_with_it`; both locks, each lock alone |
| 4 | Access checked right before showing | `test_access_removed_while_the_model_writes_gives_the_fixed_reply`: the removal happens inside the fake model, for a document given whole and for one that is not |
| 5 | Nobody else reads it; ends with the sandbox | `test_a_conversation_belongs_to_one_employee_and_one_visitor`: `404 {"error":"Conversation not found."}`, the same as for an ID that never was, for reading and for asking on; `test_a_conversation_ends_with_the_sandbox`; `test_the_next_question_deletes_ended_conversations`: 0 rows left |
| 6 | Caps, counted in one step | `test_of_12_questions_at_once_10_are_answered`; `test_the_last_5_answers_of_the_day_go_to_5_of_10_visitors`; both: the rest gets `429` with `Retry-After` and the answer model is called 10 and 5 times; `test_a_refused_question_uses_nothing_up`; `test_the_caps_start_again_at_midnight` |
| 7 | The pot | `test_an_empty_pot_has_its_own_message`: `503`, no `Retry-After`, nothing counted, no model called; `test_a_key_that_is_used_up_gives_the_same_message`: the fake answers 402; `test_the_live_gateway_stops_at_its_own_cap`: 50, while the laptop's stays 130 |
| 8 | Stopped after 20 s, can be asked again, counts | `test_a_stopped_answer_gives_503_and_still_counts` (fake clock); `test_a_stopped_answer_can_be_asked_again_through_the_api` |
| 9 | Too long | `test_a_question_that_is_too_long_is_refused`: `400`, "question: String should have at most 500 characters"; 500 pass; also empty, only spaces, and a NUL: 400 and nothing counted |
| 10 | Failing or busy model | `test_a_busy_or_failing_model_gives_503_with_retry_after`, then the same question is answered |
| 11 | Own role, no open transaction | `test_the_gateways_role_can_only_use_the_call_log`: refused on every other table, on deleting, and on changing `started_at`; `test_no_transaction_is_open_while_a_model_is_called`: the fake looks into `pg_stat_activity` at each call; `test_the_site_refuses_to_start_when_the_gateway_could_read_documents` |
| 12 | Audit log, no text in logs and traces | `test_every_question_is_in_the_audit_log`: answered, not found, stopped; `test_logs_and_traces_hold_no_question_token_or_ip_address`, also when the database fails; `test_the_reply_does_not_wait_for_the_traces_but_the_request_does` |
| 13 | A model that obeys planted orders | `test_an_obedient_model_can_not_get_a_link_an_image_or_a_false_citation_out`, also with the citation numbers of an earlier answer |

More: the generated table of endpoints and employees (P7) gets the two new endpoints; `test_signing_in_warms_up_the_search`. V4's four commands pass; each new test is seen failing once (V9).
**No answer of the eval may change:** `same.py` (trial folder) asks the 100 saved questions of setup `75c4341b` again with the keys set to "none", so it can only read the cache and buys nothing.
Today: 50 of 50 blocked and 48 of 50 allowed come back with the same input and text; the other 2 are not in the cache. The same three lines must come out after the change.

## What gets built

**The API.** Two endpoints, both signed in and `private, no-store`:

- `POST /ask` with `{"question": "...", "conversation_id": null}`. Without an ID a conversation starts. The reply:
  `{"conversation_id", "question", "outcome": "answered" | "not_found", "text", "citations": [{"name": "D2", "document_id", "title", "source"}]}`. `not_found` is always the fixed reply without citations.
- `GET /conversations/{conversation_id}`: `{"conversation_id", "questions": [the same four fields]}`, oldest first. A hidden old answer looks exactly like `not_found`.

| What happens | Status | `Retry-After` | Text |
|---|---|---|---|
| Too long, empty | 400 | - | "question: String should have at most 500 characters" |
| Unknown or someone else's conversation | 404 | - | "Conversation not found." |
| 10 of this visitor | 429 | until 00:00 UTC | "You have asked your 10 questions for today. Please come back tomorrow." |
| 50 of everybody | 429 | until 00:00 UTC | "Today's 50 answers for all visitors are used up. Please come back tomorrow." |
| Pot empty | 503 | none | "The money for visitors' own questions is used up. No new questions can be answered." |
| Cloudflare's free day used up | 503 | until 00:00 UTC | "Search is used up for today. Please come back tomorrow." |
| Stopped | 503 | 10 | "This could not be answered within 20 seconds. Please ask again." (exists) |
| Model busy or failing | 503 | 10 | "The AI model is busy or not working. Please ask again." |
| Refused or cut off by the model | 503 | none | "The AI model gave no whole answer. Please ask in other words." The saved reply would come again |

Rule for #10: with `Retry-After` the page may offer "ask again", without it not.

**One question, step by step**

1. The token gives the employee, the cookie the visitor (as today). With a `conversation_id`: read its questions, each old answer only if every document it used is readable now. None: 404.
2. The gateway looks whether at least Rs 1 is left (more than any one answer can cost today, about 0.76). If not: the pot's message, before anything is counted or paid.
3. **Count**, in one statement: the visitor's row up by one if under 10, and only then everybody's row up by one if under 50. If one refuses, the transaction is rolled back and nothing is
   counted. Commit. From here on the question counts, whatever happens.
4. `answer_in_time`: search with `previous question + new question`, each look at the database in a short transaction of its own that tells lock 2 again who asks. Each gets only the seconds
   that are left, which also ends the known limit in `answer.py` that slow queries could stretch 20 s to 60.
5. Last transaction: read title and source of **every** document used, with the access rule. One missing: the fixed reply. Otherwise save question and answer. Write the audit entry,
   delete ended conversations, commit, reply.
6. After an error (stopped, model, pot) an audit entry with the outcome `no_answer`, then the reply from the table.

**What "used" means:** every document the model was given, cited or not, **and every document of the earlier answers it was shown**. Otherwise "say that again" would carry a fact into a new answer that no longer
knows its source, and a removal would miss it.

**What the model sees of the conversation:** earlier questions and, where still readable, answers, in front of the new question. Their `[D2]` are cut out first: in the new answer D2 is another document,
so a copied number would be a false citation. The checks on links and citations stay those of `write_answer`. Without a conversation the request stays the same byte for byte.

**Files**

| File | What |
|---|---|
| `migrations/0006_ask.sql` | See below |
| `conversations.py` (new) | Saves and reads a conversation. Hides the two tables and the check of each old answer's documents |
| `caps.py` (new) | Counts an answer or says which cap is reached and until when. The day comes from the app's clock, in UTC |
| `api.py`, `main.py` | The two endpoints, the errors, `create_app(..., gateway, ...)`, the warm-up after sign-in, and waiting for traces as `response.background` in the middleware, so error replies have it too |
| `access.py` | `SignedInEmployee.transaction(seconds)`: one short transaction with lock 2 told. Inside the eval's open transaction it is a savepoint, so the eval goes on as before. `require_lock_2` knows the new tables |
| `search.py`, `answer.py` | Use it; `answer(..., earlier=())`; the block with the conversation; `warm_up` (both searches, no model) |
| `llm.py` | `Gateway(..., spending_cap=...)`: Rs 50 for the site, 130 stays the eval's. `PotEmptyError`, a kind of `LimitReachedError`, for our cap and for a 402. `seconds_left()`. A check at the start that its role can't read documents |
| `tracing.py` | `finish()` waits for the traces under way, at most 3 s. The old `shortcut:` comment goes |
| `audit_log.py` | Action `ask`, outcome `no_answer`, several documents |
| `prepare_site.py` | Sets the password of the second role as well |
| `check_live_site.py` | `--ask 20`: asks 20 practice questions, prints middle, 19 of 20 and slowest. The new setting names in the search for secrets |
| `.env.example`, SETUP, README, NOTES, MODELS, SPEC (result line), ARCHITECTURE, glossary, decisions | As built |

**Migration 0006** (tried as `draft.sql`)

- `conversation_questions`: conversation ID (random), employee, visitor, question, end of the sandbox. `conversation_answers`: one row per question that got an answer: text, used documents
  in the order of their D numbers, cited numbers. `not_found` has **no row**, and a hidden answer is a row that the query does not return: the same by construction.
- **Lock 2:** a question only for its employee and visitor; an answer only if Postgres itself finds all its documents readable. The site's role may add and read, not change or delete.
- `delete_ended_conversations()`: runs with the owner's rights and deletes only what ended over 5 minutes ago. The site may only call it. (A `DELETE` right would make strangers' ended questions visible to lock 2.)
- `answer_counts` (day, visitor, answers); the visitor `''` is everybody. No question, no IP address. Older days are deleted when counting.
- `company_search_gateway`: may log in; on `model_calls` `SELECT`, `INSERT (request_hash, provider, model, started_at, cost)`, `UPDATE (cost, input_tokens, output_tokens, latency_seconds, finish_reason,
  reply)`, nothing else anywhere. The site's own role still can't read saved replies.
- `audit_log`: the two lists of allowed words get `ask` and `no_answer`. Everything is added, so the site that runs now goes on working.

**Requests at the same moment** are real threads that a barrier lets go together, through the API. The pause between two calls is set to 0 there, or the fake clock would run past 20 s.

**Logs and traces:** unchanged content: model, tokens, cost, times and a hash of the request. Whoever guesses a question word for word could confirm it with the hash; only he can open Langfuse.

## Options

| Part | Chosen | Given up |
|---|---|---|
| Passages on Neon | The command that exists, `passages --embed`, with the live address: about 3 minutes and 1,772 neurons on the laptop's database | Copying the local table took 52 s and no neurons (`upload.py`), but is new code for one use |
| Earlier answers for the model | All that are readable; at most 10 a day | Only the question: worked too, a little less sure |
| Subject changes | New conversation = new question; #10 needs a button for it | A model that rewrites the question: one more call |
| Traces | Wait after the reply | Vercel's `wait_until`: a new package for the same |

**Decision C22:** an answer remembers every document it could come from, through the whole conversation; caps and pot are counted before the first model call. **New glossary terms:** conversation, follow-up, used
document, hidden answer, daily cap, pot, warm-up; "audit log" and "gateway" get a new line.

## Order

Migration and roles; short transactions, then `same.py`; gateway; conversations and caps; endpoints; warm-up and traces; review; live steps. Nothing here buys an answer until live step 6.

| Live step | Needs | Undone by |
|---|---|---|
| 1. Make `GATEWAY_DATABASE_URL` in `.env` (as `APP_DATABASE_URL`, other user, new random password) | Claude | Delete the line |
| 2. `neon.py --prepare`: migration, both passwords | The owner's address, on the laptop | The site ignores the new tables; dropping them needs his yes |
| 3. Fill the passages on Neon (`neon.py` gets an option for it), then count: 36,912 with vectors, about 320 to 360 MB. Not on the day of the final run | 1,772 neurons | `DELETE FROM passages` (his yes) |
| 4. Seven new settings in Vercel, Production only: the gateway's address, Cloudflare's two, `AICREDITS_LIVE_API_KEY`, Langfuse's three | **His Vercel login**: paste as in SETUP.md, step 4. No Vercel program is installed here | Delete them |
| 5. Push to `main`, after 2 to 4: a missing setting or table stops the start | - | "Instant Rollback" in Vercel |
| 6. `check_live_site`, then `--ask 20`, then one question after 10 idle minutes. Traces in Langfuse against rows in `model_calls`: the same number | About Rs 3.5 of the pot, 150 neurons, 21 of that day's 50 answers | Spent money stays spent |

## Questions for the maintainer

1. **May the live check use about Rs 3.5 of the pot?** It is filled once, and only the live key works there. Recommended: yes. Otherwise the site's speed stays unknown.
2. **Has the key `company-search-live` a budget without a period?** In the dashboard it must not say daily or monthly, or it fills up again. Their API does not show it. Our own cap of Rs 50 holds either way.
3. **Answered on 25 Dec: yes, build it.** Warm-up after signing in: not in SPEC.md. Recommended: yes, and one sentence there. Without it the first visitor after a pause waits about 15 s or is stopped.
4. **A hidden old answer reads "I couldn't find that in what you can read."** SPEC.md says "hidden", not how. Recommended: this, because it is the same as a missing one. The answer also goes when a document is taken
   away that it was given but did not cite: SPEC.md says "sources" and leaves open which.
5. **At most 500 characters per question, and the day ends at 00:00 UTC (05:30 in India),** as Cloudflare's does. SPEC.md names neither. Recommended: both.

## What could go wrong

- **Slower than hoped.** A sleeping database, one of Cloudflare's slow spells and a long answer together pass 20 s. The visitor gets the message, and the question counts. If the live check shows under 19 of 20 within 10 s, he sees
  the numbers and the steps they come from before anything is changed.
- **Many at once.** aicredits.in gets one call a second, so the tenth of ten visitors waits about 9 s for a turn.
- **Two counters for Cloudflare.** The site and the laptop each stop at 7,500, together that could pass 10,000. Then Cloudflare refuses; it never costs money.
- **The pot in our table and at aicredits.in can drift.** A stopped call stays at its highest cost with us, so ours is empty first.
- **A crash** in the middle (500) is counted but has no audit entry. A removal in the milliseconds between the last check and saving gives a 500, not an answer.

## Not checked

Nothing was tried on Vercel itself: the time from there to Neon, its own cold start, and whether traces really arrive. The warm-up was timed from the laptop, not as part of a sign-in. No key was spent empty: the 402 is from
their docs. Only 3 follow-ups were read, by an AI model, and none with more than one earlier answer. The "about 0.76" is worked out from the length limits in the code, not measured.
