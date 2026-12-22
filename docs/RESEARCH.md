# Company Search (project 04): research, 22 Dec 2026

Limits change often; read the real ones in each console during the pilot.

- **EnterpriseRAG-Bench** (github.com/onyx-dot-app/EnterpriseRAG-Bench, HF same name, arxiv 2605.05253): MIT, synthetic,
  511,962 docs, fields `doc_id, source_type, title, content`, no permissions. Docs / mean chars: Slack 285,605/3,427;
  Gmail 121,390/7,101; Linear 35,308/5,059; Drive 25,108/7,160; HubSpot 15,017/3,141; Fireflies 10,173/11,605;
  GitHub 8,052/4,741; Jira 6,120/5,563; Confluence 5,189/9,852. 500 questions: basic 175, semantic 125, intra-doc 40,
  project 40, constrained 30, conflicting 20, completeness 20, misc 20, not-found 20, high-level 10. 722 distinct gold
  docs. Fields: question_id, question_type, source_types, question, expected_doc_ids, gold_answer, answer_facts.
  Paper: BM25 68.8 correct vs vector 51.4 on the full set (a slice is NOT comparable).
- **Embeddings:** Cloudflare Workers AI 10,000 neurons/day free, no card (marketing page), REST works from outside.
  embeddinggemma-2 768-dim, 154 neurons/M tokens; check the live model page (older 300m has a page marked Deprecated).
  Voyage 200M free tokens but 3 RPM/10K TPM without a card. Gemini embedding ~1,000/day (unconfirmed).
- **Rerank:** Cloudflare bge-reranker-base ~6.4 neurons per 50 chunks (calc). Cohere trial: no production use.
- **LLMs:** Munito DeepSeek V4.1 Flash 200 req/min, 2M tokens/day (docs.munito.ai via Tally, 21 Dec; low priority, 502s
  seen; public-app + training terms NOT checked). Gemini 3.5 Flash-Lite 500/day, 15 RPM (AI Studio page, 21 Dec); free
  terms: may train on input, apps offered to EEA/UK/Swiss users must use the paid service. Groq 100/day. GitHub Models retired.
  Cerebras $5/30 days, needs a payment method.
- **Neon Free:** 1 GB/project, sleeps after 5 min, pgvector halfvec + HNSW, RLS. Lakebase Search = BM25 with prefilter,
  PG16+; free-plan price not confirmed; fallback Postgres full-text search. 40k chunks halfvec-768 ~275 MB (estimate).
  Supabase Free 500 MB, pauses after 1 week.
- **Vercel Hobby:** 300 s functions, Python 500 MB bundle, FastAPI streaming works, non-commercial use only.
- **AWS Free plan:** $100-200 credits; closes at 6 months or when credits end, so the demo goes offline.
- **Real products:** Glean and Microsoft 365 Copilot respect source permissions at query time; Onyx re-syncs
  Confluence permissions every 30 min; Amazon Q Business only on re-sync. Incidents: EchoLeak (CVE-2025-32711, one email
  could exfiltrate Copilot data), GeminiJack (Dec 2025), Slack AI (Aug 2024), Copilot CW1226324 (Jan 2026).

## Permissions data (read from the repo files, 22 Dec)

- `generated_data/employee_directory.yaml`: 167 employees with name, title, email, department, manager, bio. Engineering 56,
  Infra & SRE 20, ML 14, DevEx 12, Product 10, Sales 10, Solutions 8, CS & Support 8, Marketing 6, Security 6, Design 5,
  Finance 4, People 4, Legal 2, IT 2. So teams come from the dataset, not from us.
- GitHub repo folders show ownership (`generated_data/source_tree.txt`): Gmail by mailbox owner; Slack by channel (finance,
  people-ops, eng-security, general, ...); Confluence and Drive have finance-and-legal, people-ops, security-and-compliance.
  The HF parquet may lack the path (check): the repo or release zips have it.
- Questions per single source: Confluence 64, Jira 60, Slack 57, Linear 44, Gmail 42, Drive 42, GitHub 39, HubSpot 33,
  Fireflies 21, none 30, rest mixed.
- Good demo questions: qst_0165 (senior hire approved under the hiring freeze, Gmail), qst_0248 (who approves an offer
  ~20% above the pay midpoint, Confluence), qst_0009 (counter-offer to a 50% competitor discount, Gmail).

## Munito terms (legal.munito.ai/terms, updated 14 Dec 2026; read 22 Dec)

- Free tier in a public app: neither banned nor clearly allowed. If our visitors use it, we "must bind them to the rules"
  of section 5 (no unlawful content, no bypassing limits, no important decisions about people without review), so the
  site needs a short usage notice.
- Inputs and outputs are not used for training and not kept by default (`store: true` keeps them 30 days: never set it).
- Free calls run on spare capacity and get 503s first: saved starter answers and retries are required, not optional.
- 2M tokens/day per organisation, input + output, cache reads included; resets 00:00 UTC; then 429
  `free_daily_limit_exceeded`.

## Neon Auth: how FastAPI knows who is calling (Neon docs, 22 Dec)

- The browser signs in with Neon Auth and gets a JWT (`authClient.getSession()` -> `data.session.token`), sent to FastAPI
  as a bearer token. FastAPI checks it itself against `<NEON_AUTH_BASE_URL>/.well-known/jwks.json`.
- Signed with EdDSA (Ed25519). Check signature, `exp`, `iss` and `aud` (both = the auth URL's origin, no path). `sub` is
  the user id. No custom claims. PyJWT with `cryptography` handles this key type (tested locally); cache the keys.
- A token lives 15 minutes. Neon does not document that signing out cancels one, so assume it works until it expires.
  Document access is therefore never stored in the token; it is read from the database on every request.
- Free plan: 60,000 monthly users. Does not work with IP Allow or private networking. AWS regions only.
- Not confirmed: creating the five employees' accounts by script; the safe way to do one-click sign-in without showing a
  password in the browser; setting identity per transaction through Neon's pooler. Settle these in the login ticket.

## Data checks for ticket #2 (22 Dec; counts printed by `load_dataset` unless a query is given)

- Use release `v1.0.0`, `all_documents.zip` (1.26 GB, sha256 `9d1174928696ad08bc15f3f104739519de633c1605a4ec2034e0e3c0087bc5cd`):
  511,962 `.txt` files at `source/folder/.../dsid_<id>__<title>.txt`. All 722 gold documents are in it. Downloaded to
  `data/bench/` with `questions.jsonl`, `employee_directory.yaml`, `source_tree.txt`.
- Email: some files hold literal `\n` text; unescape before reading headers. Then 1,522 of the slice's 1,524 emails
  have a From and a To line. All 58 gold ones do (the `emails` lines of `COUNTS` in `load_dataset.py`, plus
  `AND picked_as = 'gold'`). Domains and address styles vary (`aisha@`, `lauren_bishop@redwood.ai`);
  match by display name, then address, then first name among mailbox owners (first names there are unique).
- Slack files in no folder (44, 17 of them gold) name the channel on the first line. GitHub files in no folder: 720, 37 gold.
- `google_drive/users/` (5,756 files) names no owner folder.
- Four IDs appear twice in different folders: `dsid_8a0c5430...`, `dsid_f292876d...`, `dsid_feb1e906...`, `dsid_6df52fdb...`.
  Only the last is gold (qst_0413, which lists it twice). Its answer (72-hour window, no manager approval) is in the
  `jira/misc-requests` copy; the `internal-support` copy says the opposite, so we use `misc-requests`.
- Nobody may read all gold documents of 80 questions: 61 need several documents, 19 one personal Drive note. 10 more name no source.
  Query for the split: `SELECT gold, count(*) FROM (SELECT count(*) AS gold FROM questions JOIN question_gold_documents ON
  question_id = id WHERE left_out_reason = 'nobody_may_read_all' GROUP BY id) AS q GROUP BY gold` (1 = the 19).
  All 146 documents readable by nobody are personal Drive notes.
- Loaded: 214,123 reader rows, 77 MB in Postgres (`pg_database_size`), before any embeddings.
- `linear/business-ops` is mostly technical work, though we give it to Finance by its name.
- `extra_questions.jsonl`: 100 more questions, all type `metadata`, 100 other gold documents. Not used.

## Sign-in and hosting, for ticket #5 (read 22 Dec)

- **Neon Auth sign-in:** `POST <NEON_AUTH_BASE_URL>/sign-in/email` with email and password. Needs an `Origin` header from the
  trusted list, or 403. Wrong password: 401 `INVALID_EMAIL_OR_PASSWORD`. Session cookie: `__Secure-neon-auth.session_token`.
  Neon only documents the SDK's reply holding a token (`access_token`); Better Auth has `GET /token`. Try it.
- **Accounts:** Neon's API makes a user from email and name only, no password. The admin calls can set one but need a
  signed-in admin. Sign-up closes with `disable_sign_up`; email verification is off by default. Neon does not say whether
  existing accounts still sign in afterwards. (neon.com/docs/auth/guides/manage-auth-api, .../plugins/admin, /docs/cli/neon-auth)
- **Limits:** Neon documents none. Better Auth's default in production is 3 sign-ins per 10 s per IP, reply 429 with
  `X-Retry-After` (better-auth.com/docs/concepts/rate-limit). Calls from our server may all count as one IP.
- **Pooler:** PgBouncer in transaction mode; `set_config(..., true)` inside a transaction is supported and ends with it. Use the
  direct address for migrations. The pooled one adds `-pooler` to the host. (neon.com/docs/connect/connection-pooling)
- **Roles:** passwords must be given in plain text and be strong. Roles made in the console belong to `neon_superuser`, which
  skips row level security; roles made with SQL do not belong to it. (neon.com/docs/manage/roles)
- **Neon Free now:** 1 GB per project, 100 compute hours a month, 5 GB traffic out a month, sleeps after 5 minutes.
- **Vercel Services** (beta, all plans): Next.js and FastAPI in one project on one address, `services` + `rewrites` in
  `vercel.json`; the path keeps its `/api`. Not documented: a `src/` package at the repo root, or the region setting with
  Services. Hobby allows one region. (vercel.com/docs/services)
- **Client IP on Vercel:** Vercel overwrites `x-forwarded-for`, so a visitor can't choose it. (vercel.com/docs/headers/request-headers)
- **Next.js policy:** a nonce means every page view is rendered on the server; without one, inline scripts must be allowed.
  (nextjs.org/docs/app/guides/content-security-policy)

### Tried on the real Neon project (22 Dec, one throwaway account, removed afterwards)

- **Getting the token works from a server:** `POST /sign-in/email` sets the session cookie; `GET /token` with that cookie returns
  `{"token": ...}`. EdDSA, 900 seconds, `iss` and `aud` are the address without its path, `sub` is the user ID: what
  `identity.py` already checks. The `token` in the sign-in reply itself is the session, not this token.
- **Sign-up by script works:** `POST /sign-up/email` with email, password and name returns the user ID in `user.id`. Same email
  again: 422.
- **Origin:** Neon Auth's own address is accepted without adding it to a list. None: 400. A foreign one: 403.
- **The sign-in limit is real:** 15 sign-ins in a row from one address: 5 passed, then 429 with `X-Retry-After: 9`. Earlier in the
  same test, right after four sign-up calls, the second sign-in was already refused. So count on no more than about 3 per 10 s.
  Not tried: whether it counts per address or for the whole project.
- **Unknown email:** 401 `INVALID_EMAIL_OR_PASSWORD`. The wrong password reply was hidden by the limit (429), so not seen.
- **Pooler:** 40 transactions from 4 clients shared 1 server connection, and no identity was left over after any of them.
- **Closed sign-up works:** a new email gets 400 `EMAIL_PASSWORD_SIGN_UP_DISABLED`, and existing accounts still sign in (two of the
  five tried).
