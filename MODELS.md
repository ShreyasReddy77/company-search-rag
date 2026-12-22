# Models

Rs 0 (D67). Every call goes through `src/company_search/llm.py` (first ticket that calls a model, starting from Tally's),
which caches, paces, logs and refuses any model with a price. Use at most 75% of each daily limit (D70).

| Model | Role | Provider | Free limits | Where from |
|---|---|---|---|---|
| embeddinggemma-2, 768 dimensions (exact id: pilot) | Embeddings | Cloudflare Workers AI | 10,000 neurons/day, shared with reranking; 154 neurons per 1M tokens | Cloudflare pages, 22 Dec 2026 |
| bge-reranker-base | Reranking | Cloudflare Workers AI | Same 10,000; ~6.4 neurons per 50 chunks (our calculation) | Same |
| `deepseek-ai/deepseek-v4.1-flash-1017` | Writes answers, live and in the eval | Munito free tier, spare capacity | 2M tokens/day (input + output, resets 00:00 UTC), 200 req/min, 400K in + 60K out tokens/min, per organisation | docs.munito.ai/rate-limits, 22 Dec 2026 |
| `gemini-3.5-flash-lite` | Grades the eval, never the live site | Google AI Studio, no billing | 15 req/min, 250K tokens/min, 500 req/day | AI Studio rate-limit page (Tally), 21 Dec 2026 |

Munito and Gemini limits are shared with Tally.
