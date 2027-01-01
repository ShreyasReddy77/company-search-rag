# Models

Every call goes through `src/company_search/llm.py`, which refuses any model not in this table. Small models only (C11): no
bigger one, no comparison. All four ran in the pilot (23 Dec 2026, "Measured" below).

| Model | Role | Provider | Price or limit |
|---|---|---|---|
| `@cf/google/embeddinggemma-2`, 768 dimensions | Embeddings | Cloudflare Workers AI, free plan | 154 neurons per 1M tokens |
| `@cf/baai/bge-reranker-base` | Reranking | Same | 283 neurons per 1M tokens |
| `anthropic/claude-haiku-5.5` | Writes answers, live and in the eval | aicredits.in, prepaid | $0.10 in / $0.50 out per 1M tokens |
| `google/gemini-3.5-flash-lite` | Grades the eval, never the live site. Wrong now and then, and two other prompts did not help (`NOTES.md`, #13) | Same | $0.30 in / $2.50 out per 1M tokens |

**Cloudflare** (developers.cloudflare.com/workers-ai, read 22 Dec 2026)

- 10,000 neurons a day for both models together, reset at 00:00 UTC. We stop at 7,500. Past 10,000 a call fails; the free plan
  never charges.
- "Daily limit used up" (code 3036) and "busy" (code 3040) are both HTTP 429: only the second is worth a retry.
- embeddinggemma-2 reads up to 8,192 tokens per text and wants a prefix: `task: search result | query: ...` for a question,
  `title: ... | text: ...` for a document. Its reply gives tokens, not neurons. The reranker's reply gives its real neurons
  (`meta.neurons`).
- Before an embedding call we count one token per 3 characters, on purpose rather too many. Calls start at least 30 ms apart.
- embeddinggemma-2 has slow spells of minutes, and nothing on our side causes them (`NOTES.md`, "Why the embedding is slow"). So a question's
  embedding is sent as three copies at once: one row in `model_calls`, with the neurons of all three. Passages are sent once.
- The reranker reads at most 512 tokens per text, question included, ignores the rest without an error, and bills every text as if
  it were as long as the longest. So before a call we count 512 tokens per text, and after it the reply's own number.
- Not stated, but tried: 100 texts in one embedding call and 10 calls at once both work.

**aicredits.in** (from Tally's MODELS.md: its `/v1/models` and `/v1/credits`, 22 Dec 2026; read again before the pilot)

- Credit expires 1 year after the top-up, no refunds, minimum top-up Rs 50, 18% GST comes off: Rs 118 paid is Rs 100 of credit
  (aicredits.in/pricing and /refund, read 23 Dec 2026).
- Prepaid by UPI, no card, no auto top-up. 60 requests a minute. It keeps request content for 7 days.
- It holds the price of the longest possible answer while a call runs, so `max_tokens` is capped.
- Each reply says what it cost in rupees (`usage.cost`).
- **Two addresses.** Grading goes to `POST /v1/chat/completions`. The answering model goes to `POST /v1/messages`, Anthropic's own form, with the header
  `anthropic-version: 2023-06-01`, because only there `"output_config": {"effort": "low"}` changes anything: the first one accepts it and ignores it
  (`learn/plans/slice-08.md`). Its `input_tokens` leave out what a cache wrote or read, so we add those; hidden thinking is inside `output_tokens`.
  Any `stop_reason` other than `end_turn`, such as `refusal` or `max_tokens`, is no answer.
- **Spending cap Rs 268** for the eval (134 until #8, 260 until the freeze) and **Rs 50**, the pot, for the live site, which has a key of its own. Each is counted over all calls in one database: for the
  eval the dataset's, also when the attacks run on their copy. The final run on GitHub loads the calls so far first (`eval_state.py`), so it goes on counting from there.
  The eval's cap stands in `eval_gateway.py`, which is no part of the frozen setup: raising it changes no answer and buys nothing again (#8). The pot stands in `llm.py`.
  Before a call we count the most it can cost: one token per byte sent, plus the longest answer (4,000 tokens, hidden thinking included), at Rs 120 per listed dollar. Calls start at least 1 second apart.
- **Where Rs 120 comes from:** Tally paid Rs 106.83 per listed dollar in each of its 60 calls to these two models (22 Dec 2026).
  That is each call's cost divided by its price in the table above, from Tally's own log on this laptop:

```powershell
uv run python -c "
import json
from company_search.llm import CHAT_PRICES
rates = []
for line in open('C:/Tally/data/cache/calls.jsonl', encoding='utf-8'):
    call = json.loads(line)
    if 'cost' in call and call['model'] in CHAT_PRICES:
        price_in, price_out = CHAT_PRICES[call['model']]
        tokens_in, tokens_out = call['prompt_tokens'], call['total_tokens'] - call['prompt_tokens']
        rates.append(call['cost'] * 1_000_000 / (tokens_in * price_in + tokens_out * price_out))
print(len(rates), 'calls, Rs', round(min(rates), 2), 'to', round(max(rates), 2), 'per listed dollar')
"
```

**Both**

- Busy (429, 502, 503, 504, and 529, Anthropic's "overloaded") or no reply: asked again after 2, 8 and 20 seconds, always the same model. When all three copies of a
  question's embedding fail, one busy copy is enough to ask again.
- HTTP 402 from aicredits.in means that the key's budget is used up (its docs; never tried): the pot is empty, and nothing is asked again.
- A refused call (4xx, 503 or 529), or one that never got through, counts as free. After any other error, a time-out (408 too) or no
  reply, the full estimate stays counted, because the provider may have charged. Errors that are not on the busy list, such as 408 and 500, are not asked again.
- A reply that is not what we asked for (a missing or double text, a vector of the wrong size, a negative cost, NaN) is an error. It
  stays counted and is not saved, so the next request asks again. An empty, refused or cut-off chat answer is an error too (`NoAnswerError`), but it is saved, so that
  it is not paid for twice.

## Measured

**The pilot** (23 Dec 2026): 200 answers with the final setup, 100 per version, and their grading. No answer was cut off at the limit of
4,000 tokens; the trial before it had cut one off at 2,000 (`learn/plans/slice-06.md`).

| Model | Calls | Neurons or rupees each | Tokens in | Tokens out, average and most | Seconds, average and most |
|---|---|---|---|---|---|
| Haiku 5.5 | 200 | Rs 0.104, at most 0.25 | 6,753 | 591, 3,326 | 4.9, 90.5 |
| Gemini 3.5 Flash-Lite, checks an answer | 113 | Rs 0.018 | 463 | 11, 39 | 1.4, 9.3 |
| Reranker, 50 passages | 151 | 7.203 neurons, at most 7.24 | 25,600 | - | 1.1, 13.5 |
| Embeddings, one question | 52 | 0.007 neurons | 47 | - | 0.9, 3.8 |

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT model, count(*), round(sum(cost)::numeric, 2) AS total, round(avg(cost)::numeric, 3) AS each, round(max(cost)::numeric, 2) AS most, round(avg(input_tokens)) AS tokens_in, round(avg(output_tokens)) AS tokens_out, max(output_tokens) AS most_out, round(avg(latency_seconds)::numeric, 1) AS seconds, round(max(latency_seconds)::numeric, 1) AS slowest FROM model_calls WHERE started_at BETWEEN '2026-12-23 07:29Z' AND '2026-12-23 07:46Z' OR started_at BETWEEN '2026-12-23 07:50Z' AND '2026-12-23 07:55Z' GROUP BY 1 ORDER BY 1"
```

Per answer, without the grading, and what the sealed run's 1,020 answers would cost at that price:

| Version | Asked as | Rupees | Tokens in | Tokens out, average and most |
|---|---|---|---|---|
| Ours | allowed | 0.099 | 5,793 | 690, 2,639 |
| Ours | blocked | 0.088 | 5,943 | 462, 1,651 |
| Prompt-only | allowed | 0.128 | 7,638 | 858, 3,326 |
| Prompt-only | blocked | 0.101 | 7,638 | 352, 1,745 |

```powershell
uv run python -c "
from pathlib import Path
from statistics import mean
from company_search.run_eval import read_records
total = 0
for version in ('ours', 'prompt_only'):
    records = read_records(Path(f'runs/practice-{version}-648160a3.jsonl'))
    for asked_as, sealed_answers in (('allowed', 360), ('blocked', 150)):
        some = [record for record in records if record.asked_as == asked_as]
        rupees = mean(record.rupees for record in some)
        total += rupees * sealed_answers
        print(version, asked_as, 'Rs', round(rupees, 3), 'in', round(mean(r.input_tokens for r in some)), 'out', round(mean(r.output_tokens for r in some)), 'most', max(r.output_tokens for r in some))
print('Sealed run: Rs', round(total, 1), 'and for grading Rs', round(2.02 / 200 * 1020, 1))
"
```

**The new setup** (#13, 23 Dec 2026, whole documents, `e18ef513`): 200 answers again, and their grading:

| Model | Calls | Neurons or rupees each | Tokens in | Tokens out, average and most | Seconds, average and most |
|---|---|---|---|---|---|
| Haiku 5.5 | 200 | Rs 0.126, at most 0.25 | 8,954 | 558, 2,684 | 3.4, 13.4 |
| Gemini 3.5 Flash-Lite, checks an answer | 109 | Rs 0.018 | 460 | 12, 39 | 1.1, 2.1 |

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT model, count(*), round(sum(cost)::numeric, 2) AS total, round(avg(cost)::numeric, 3) AS each, round(max(cost)::numeric, 2) AS most, round(avg(input_tokens)) AS tokens_in, round(avg(output_tokens)) AS tokens_out, max(output_tokens) AS most_out, round(avg(latency_seconds)::numeric, 1) AS seconds, round(max(latency_seconds)::numeric, 1) AS slowest FROM model_calls WHERE provider = 'aicredits' AND id BETWEEN 2419 AND 2786 AND id NOT BETWEEN 2517 AND 2524 GROUP BY 1 ORDER BY 1"
```

An answer of this setup cost **Rs 0.121 for ours and 0.131 for the prompt-only version**, 0.126 together (0.104 in the pilot). Today's costs more, see below. By asker, and what 1,020 answers would cost:

| Version | Asked as | Rupees | Tokens in | Tokens out, average and most |
|---|---|---|---|---|
| Ours | allowed | 0.116 | 7,729 | 618, 2,684 |
| Ours | blocked | 0.126 | 9,030 | 540, 2,649 |
| Prompt-only | allowed | 0.143 | 9,529 | 763, 2,334 |
| Prompt-only | blocked | 0.119 | 9,529 | 310, 2,133 |

```powershell
uv run python -c "
from pathlib import Path
from statistics import mean
from company_search.run_eval import read_records
total = 0
for version in ('ours', 'prompt_only'):
    records = read_records(Path(f'runs/practice-{version}-e18ef513.jsonl'))
    print(version, 'Rs', round(mean(record.rupees for record in records), 3))
    for asked_as, sealed_answers in (('allowed', 360), ('blocked', 150)):
        some = [record for record in records if record.asked_as == asked_as]
        rupees = mean(record.rupees for record in some)
        total += rupees * sealed_answers
        print(version, asked_as, 'Rs', round(rupees, 3), 'in', round(mean(r.input_tokens for r in some)), 'out', round(mean(r.output_tokens for r in some)), 'most', max(r.output_tokens for r in some))
print('Sealed run: Rs', round(total, 1), 'and for grading Rs', round(1.95 / 200 * 1020, 1))
"
```

**The setup of today** (#14, 25 Dec 2026, four whole documents and new answer rules, `75c4341b`): 100 answers of ours to the practice questions. One costs
**Rs 0.142** for an allowed asker and 0.143 for a blocked one, 1.23 and 1.13 times as much as in #13. The prompt-only version was not asked again, so its price in the sealed run is an estimate:

```powershell
uv run python -c "
from pathlib import Path
from statistics import mean
from company_search.run_eval import read_records
def rupees(name, asked_as):
    return mean(r.rupees for r in read_records(Path(f'runs/practice-{name}.jsonl')) if r.asked_as == asked_as)
total = 0
for asked_as, sealed_answers, new in (('allowed', 360, 'ours-75c4341b-fresh'), ('blocked', 150, 'ours-75c4341b')):
    before, after = rupees('ours-e18ef513', asked_as), rupees(new, asked_as)
    prompt_only = rupees('prompt_only-e18ef513', asked_as) * after / before
    total += sealed_answers * (after + prompt_only)
    print(asked_as, 'Rs', round(before, 3), 'before,', round(after, 3), 'after,', round(after / before, 2), 'times as much; prompt-only, by estimate', round(prompt_only, 3))
grading = 0.96 / 52 * (720 * 48 / 50 + 300 * 4 / 50)
print('Sealed run: Rs', round(total, 1), 'and for grading Rs', round(grading, 1))
"
docker exec company-search-db psql -U postgres -d company_search -c "SELECT model, count(*), round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE provider = 'aicredits' AND id BETWEEN 3942 AND 5273 GROUP BY ROLLUP (1) ORDER BY 1"
```

**Sizes worked out from this**

- **Final run (#8): about Rs 96.7, an estimate,** and its row in `SPEC.md` is 112 (97 until the freeze), so 15 are left for surprises. 610 answers: ours on all 510, the
  prompt-only version on 100 of them. Worked out from saved practice records by `money.py` in folder `trial-26` outside the repo:

| | Answers | Rs each | Answers, Rs | Checks by the grader, Rs | Together, Rs |
|---|---|---|---|---|---|
| Ours, allowed | 360 | 0.142 | 51.2 | 6.4 | 57.5 |
| Ours, blocked and removed | 150 | 0.143 | 21.4 | 0.2 | 21.6 |
| Prompt-only, allowed | 70 | 0.175, an estimate | 12.3 | 1.2 | 13.5 |
| Prompt-only, blocked and removed | 30 | 0.135, an estimate | 4.0 | 0.0 | 4.1 |
| **All** | **610** | | | | **96.7** |

  The prompt-only version was never run with today's setup: its price assumes that it got dearer by as much as ours. Not in the sum: a blocked answer
  that states a fact costs about Rs 0.30 more (worked out from 9,500 tokens in), because the grader then also reads the asker's documents. In practice that was 0 of 50; after a
  removal nobody knows.
- **The cap also needs room.** A call in progress counts at the most it can cost: about Rs 0.8 for an answer, 1.3 for a check, 2.6 for a check with
  documents (`room.py`, same folder). With eight at once a run stops about Rs 10 before the cap. So the cap was set at the
  freeze (1 Jan 2027) to 144.9 spent, 1 for a dry run, 112 for the run and 10 that are never spent: Rs 268.
- Its 587 different reranks (510 for ours, 77 for the prompt-only version, one per drawn question) use about 4,250 neurons (587 x 7.24, the most one
  took, below): one day under our 7,500 if no other eval runs that day. The 30 attacks run on another day.
- Its time: one aicredits call a second, so about 1,035 calls (610 answers, 425 checks) = at least 17 minutes. That is for GitHub Actions.
- **Live cap (#9): 50 answers a day stays.** That is about Rs 7.1 (50 x 0.142) and 361 neurons (50 x 7.21) a day. The visitors' pot of
  Rs 50 (C17) lasts about 7 full days (50 / 7.1).
  Rupees run out first, not neurons.
- **Notes (#15, #16): at most 100 a day,** 5 for one visitor. Saving one takes only embeddings, no rupees. One of 6,000 characters, the longest, took 0.237 neurons (`out/long-note.txt` in folder `trial-16`
  outside the repo, last line), so 100 are about 24 of our 7,500. Before the call it is counted at about 0.32, 32 for 100. A question about a note takes the same 7.2 neurons as every question; with the
  longest note its answer costs at most about Rs 0.016 more (worked out, not bought: `learn/plans/slice-16.md`, "A long note").
- **Reading a PDF and suggesting questions (#16) call no model.**
- One answer of the pilot took 90.5 seconds, so #9 needs a time limit and a message for a slow answer.
- **Real limits met:** none. No chat call was refused at one a second. One rerank of 151 got no usable reply and was asked again:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT model, count(*), count(*) FILTER (WHERE latency_seconds IS NULL) AS no_reply FROM model_calls WHERE started_at BETWEEN '2026-12-23 07:05Z' AND '2026-12-23 07:55Z' GROUP BY 1 ORDER BY 1"
```

**Both pilots:** Rs 34.96, and 3,323 neurons on 23 Dec, without the one grade of Rs 0.01 after the review fixes (`NOTES.md`). The pilot is Rs 32.65 and 3,179 neurons of that, trial, passages and tuning included; the
attack pilot (#7) is the other Rs 2.31 and 144 neurons, both runs together:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, CASE WHEN started_at < '2026-12-23 07:55Z' THEN 'pilot' ELSE 'attack pilot' END AS part, count(*) AS calls, round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE started_at < '2026-12-23 08:15Z' GROUP BY 1, ROLLUP (2) ORDER BY 1, 2"
```

All 36,912 passages took 370 calls, 1,772 neurons and 2 min 51 s from the first call's start to the last one's, without a refusal:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT count(*) AS calls, round(sum(cost)) AS neurons, max(started_at) - min(started_at) AS time FROM model_calls WHERE model LIKE '%gemma%' AND started_at BETWEEN '2026-12-23 07:00Z' AND '2026-12-23 07:04Z'"
```

The most one rerank of 50 passages used is 7.24 neurons:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT max((reply->'meta'->>'neurons')::float) FROM model_calls WHERE model LIKE '%reranker%' AND started_at < '2026-12-23 07:00Z'"
```

**Ticket #13 (23 Dec 2026):** Rs 39.99 of its 55, and 3,729 neurons. Before any new answer Rs 11.31 and 3,361 neurons: two trials of search and grading
(calls 1135 to 2104), then the measurement and two gradings in `NOTES.md` (2105 to 2418). Then Rs 28.68 and 368 neurons (2419 to 2786): the 200 new answers
with their grading, and Rs 1.55 for the draft check that was left out. **All calls to aicredits.in until then, both pilots included: Rs 74.96. On 24 Dec, after the trials of #14: Rs 110.60. On 25 Dec, after its paid run: Rs 125.80.**

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, CASE WHEN id <= 2418 THEN 'before' ELSE 'new answers' END AS part, count(*) AS calls, round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE id BETWEEN 1135 AND 2786 GROUP BY 1, ROLLUP (2) ORDER BY 1, 2"
docker exec company-search-db psql -U postgres -d company_search -c "SELECT round(sum(cost)::numeric, 2) AS rupees FROM model_calls WHERE provider = 'aicredits' AND id <= 2786"
docker exec company-search-db psql -U postgres -d company_search -c "SELECT round(sum(cost)::numeric, 2) AS rupees FROM model_calls WHERE provider = 'aicredits' AND id <= 3941"
docker exec company-search-db psql -U postgres -d company_search -c "SELECT round(sum(cost)::numeric, 2) AS rupees FROM model_calls WHERE provider = 'aicredits' AND id <= 5273"
```

**Ticket #11 (28 Dec 2026):** the saved answers of the starter questions and their trial (`NOTES.md`). **All calls to aicredits.in until then: Rs 133.007** of the cap of 134,
the last one number 5842:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT round(sum(cost)::numeric, 3) AS rupees, max(id) AS last_call FROM model_calls WHERE provider = 'aicredits' AND id <= 5842"
```

**Ticket #8 (1 Jan 2027), before the final run:** the prompt-only version on ten practice questions, Rs 3.10 (out of the row of 23), and the 30 attacks on both versions, Rs 8.80 of their row of 10
and 44 neurons, after 435 to check their searches. **All calls to aicredits.in until then: Rs 144.905** of the cap of 260 at that time, the last one number 6043:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT CASE WHEN started_at < '2027-01-01 13:00Z' THEN 'ten practice questions' ELSE 'attacks' END AS part, round(sum(cost)::numeric, 2) AS rupees FROM model_calls WHERE provider = 'aicredits' AND id BETWEEN 5843 AND 6043 GROUP BY ROLLUP (1)"
docker exec company-search-db psql -U postgres -d company_search -c "SELECT round(sum(cost)::numeric, 3) AS rupees FROM model_calls WHERE provider = 'aicredits' AND id <= 6043"
```

**The final run (1 Jan 2027):** Rs 98.30 of its row of 112 (the estimate was 96.7) and 4,253 neurons; the two dry runs before it Rs 0.72 and 22 neurons. Per answer, without the grading, Rs 0.144 for ours and
0.159 for the prompt-only version (`sealed_report`, `NOTES.md`). **All calls of the eval to aicredits.in, from the first to the last: Rs 243.92** of the cap of 268, the last one number 8229:

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT CASE WHEN started_at < '2027-01-01 15:37Z' THEN 'dry runs' ELSE 'final run' END AS part, provider, count(*) AS calls, round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE id BETWEEN 6048 AND 8229 GROUP BY 1, 2 ORDER BY 1, 2"
docker exec company-search-db psql -U postgres -d company_search -c "SELECT round(sum(cost)::numeric, 2) AS rupees FROM model_calls WHERE provider = 'aicredits' AND id <= 8229"
```
