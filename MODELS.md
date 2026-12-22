# Models

Every call goes through `src/company_search/llm.py` (built in #6), which refuses any model not in this table. No model has run
yet. Small models only (C11): no bigger one, no comparison.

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
- Not stated: the most texts per call, and the reranker's longest input. To try in the pilot.

**aicredits.in** (from Tally's MODELS.md: its `/v1/models` and `/v1/credits`, 22 Dec 2026; read again before the pilot)

- Prepaid by UPI, no card, no auto top-up. 60 requests a minute. It keeps request content for 7 days.
- It holds the price of the longest possible answer while a call runs, so `max_tokens` is capped.
- Each reply says what it cost in rupees (`usage.cost`).
