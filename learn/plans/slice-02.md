# Slice 02 - Open a document as an employee, behind both locks (#3)

**What:** `GET /documents/{id}` with an employee's token returns the document if they may read it. If not, the reply is the
same as for a document that does not exist. Access is checked twice: in our query, and again by Postgres.
**Why:** search, answers and sandboxes (#4, #6, #9) all sit on these two locks.

```mermaid
flowchart LR
    B["Request<br/>bearer token"] --> T["identity.py<br/>signature, expiry, issuer, audience"]
    T -->|"user id"| E["employees.auth_user_id<br/>which employee?"]
    E --> I["Set employee inside<br/>this transaction"]
    I --> L1["Lock 1: access.py<br/>filter in our query"]
    L1 --> L2["Lock 2: Postgres row level security<br/>limited role"]
    L2 --> R["200, or one 404<br/>for hidden and missing"]
    T -.->|"any problem"| X["401, one message"]
    E -.->|"unknown user"| X
```

## Tried before planning (22 Dec, on a throwaway copy of the real dataset, dropped afterwards)

| Check | Result |
|---|---|
| Lock 2 alone, as each of the 168 employees: same number of documents as the reader list gives them | 168 of 168 |
| No employee set, or the transaction is over | 0 documents |
| Limited role reads `questions` (it holds the gold answers) or adds itself as a reader | Both refused |
| PyJWT fetches Neon's keys once, and again for an unknown key at most every 30 s | Yes, by default (its docs) |

## What gets built

| File | What |
|---|---|
| `migrations/0002_locks.sql` | `employees.auth_user_id` (filled in #5); role `company_search_app`, read-only on three tables; row level security on `documents` and `document_readers` |
| `access.py` | Lock 1: the one access function, a condition that goes inside any query. Also sets the employee for lock 2 |
| `identity.py` | Token in, user id out, or refused |
| `api.py` | `create_app(...)`, the endpoint, one error format, `private, no-store` on every reply |
| `database.py` | A command that runs migrations on a database that already has the data |

New dependencies: `fastapi`, `pyjwt[crypto]`; for tests only, `httpx2` (FastAPI's test client now asks for it instead of `httpx`). FastAPI hides request parsing and running each
request in a thread; PyJWT hides the signature maths and key fetching.

## Options

| Part | Option | Good | Bad | Chosen? |
|---|---|---|---|---|
| Access function | A condition placed inside the query | Opening and searching share one rule; nothing hidden is ever fetched | - | Yes |
| | Yes/no check first, then fetch | Reads simply | Two queries, and search needs a second version of the rule | |
| Token to employee | Column `auth_user_id` on `employees` | One place, no new table | - | Yes |
| | Match by email | No column | Neon's token is not documented to carry an email | |
| Connections | One per request, pooled by Neon | No state in server memory (P8) | A few ms each (estimate; measure in #5) | Yes |
| | Our own pool | Faster on a long-running server | Extra dependency, little use on Vercel | |

## Assumptions: say if any is wrong

1. **Every token problem gets the same 401**, unknown users included, so nobody learns which accounts exist.
2. **Two database addresses.** `DATABASE_URL` = owner, for loading and migrations. `APP_DATABASE_URL` = limited role, for the
   site. The app refuses to start if Postgres says row level security is not active for it: a wrong address would otherwise
   switch lock 2 off without any sign.
3. **The role is created by SQL without a password**, because the repo is public. The password is set once per database.
4. **Both locks read the same reader list** (C6). Lock 2 catches a query that forgot the filter, not a wrong list.
5. **FastAPI's automatic docs pages are off:** fewer public endpoints to protect.
6. **Left for later:** running it on a server and reading its settings (#5), request IDs (#4, with the audit log), the
   sandbox part of the access rule (#4).

## Checks first (K2)

- `test_every_endpoint_and_employee_gets_what_the_table_says`: one hand-written table. Fails if the app has an endpoint that
  is not in the table. Runs three ways: both locks on, **lock 1 alone** and **lock 2 alone**. With both on, one lock
  would hide a bug in the other. Lock 2 alone is tested directly on Postgres.
- `test_hidden_and_missing_documents_get_the_same_reply` (status, body and headers)
- `test_bad_tokens_are_refused`: missing, not a token, signed by another key, unsigned, expired, no expiry, wrong issuer,
  wrong audience, unknown user
- `test_removed_access_applies_on_the_next_request_with_the_same_token`
- `test_app_role_cannot_bypass_or_change_access`: owns nothing, no bypass, can't write, can't read the questions
- `test_no_employee_set_means_no_documents`, also after a transaction ends on the same connection
- `test_app_refuses_to_start_as_the_owner`
- `test_errors_share_one_format`: 400, 401, 404, 405, 500, with no stack trace; every reply is `private, no-store`
- `test_sign_in_keys_unreachable_is_503_not_401`: a Neon outage must not look like a bad token
- Tokens are signed by a test key, served by a small local web server standing in for Neon.
- One real run: the migration on the local dataset, then all 168 employees through lock 2, compared with the reader list.
- CI already has Postgres with pgvector; no workflow change expected.
