# Models

Every call goes through `src/company_search/llm.py` (built in #6, tested with fake models), which refuses any model not in
this table. No model has run yet. Small models only (C11): no bigger one, no comparison.

| Model | Role | Provider | Price or limit |
|---|---|---|---|
| `@cf/google/embeddinggemma-2`, 768 dimensions | Embeddings | Cloudflare Workers AI, free plan | 154 neurons per 1M tokens |
| `@cf/baai/bge-reranker-base` | Reranking | Same | 283 neurons per 1M tokens |
| `anthropic/claude-haiku-5.5` | Writes answers, live and in the eval | aicredits.in, prepaid | $0.10 in / $0.50 out per 1M tokens |
| `google/gemini-3.5-flash-lite` | Grades the eval, never the live site | Same | $0.30 in / $2.50 out per 1M tokens |

**Cloudflare** (developers.cloudflare.com/workers-ai, read 22 Dec 2026)

- 10,000 neurons a day for both models together, reset at 00:00 UTC. We stop at 7,500. Past 10,000 a call fails; the free plan
  never charges.
- "Daily limit used up" (code 3036) and "busy" (code 3040) are both HTTP 429: only the second is worth a retry.
- embeddinggemma-2 reads up to 8,192 tokens per text and wants a prefix: `task: search result | query: ...` for a question,
  `title: ... | text: ...` for a document. Its reply gives tokens, not neurons. The reranker's reply gives neither, so we
  estimate from the text length.
- Before a call we count one token per 3 characters, on purpose rather too many. Calls start at least 30 ms apart.
- Not stated: the most texts per call, and the reranker's longest input. To try in the pilot.

**aicredits.in** (from Tally's MODELS.md: its `/v1/models` and `/v1/credits`, 22 Dec 2026; read again before the pilot)

- Prepaid by UPI, no card, no auto top-up. 60 requests a minute. It keeps request content for 7 days.
- It holds the price of the longest possible answer while a call runs, so `max_tokens` is capped.
- Each reply says what it cost in rupees (`usage.cost`).
- **Spending cap Rs 100**, counted over all calls in one database. Before a call we count the most it can cost: one token per byte
  sent, plus the longest answer (2,000 tokens), at Rs 120 per listed dollar. Calls start at least 1 second apart.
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

- Busy (429, 502, 503, 504) or no reply: asked again after 2, 8 and 20 seconds, always the same model.
- A refused call (4xx or 503), or one that never got through, counts as free. After any other error, a time-out (408 too) or no
  reply, the full estimate stays counted, because the provider may have charged. Errors that are not on the busy list, such as 408 and 529, are not asked again.
- A reply that is not what we asked for (a missing or double text, a vector of the wrong size, a negative cost, NaN) is an error. It
  stays counted and is not saved, so the next request asks again. An empty chat answer is an error too, but it is saved, so that
  it is not paid for twice.
