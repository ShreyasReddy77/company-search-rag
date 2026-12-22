# Slice 04 - Real sign-in, live on Vercel and Neon (#5)

**What:** a live, unstyled page where a visitor signs in as two employees at once, by one click or by email and password, and
opens documents. **Why:** until now every token came from a test key; nothing has run on real Neon or Vercel.

```mermaid
flowchart LR
    P["Page, two columns<br/>one token each, in memory"] -->|"one click, or email + password"| S["Our /api/sign-in<br/>limit per IP"]
    S -->|"password stays on the server"| N["Neon Auth"]
    N -->|"15-minute token"| S
    S --> P
    P -->|"that column's token"| D["Open a document<br/>lock 1 + lock 2"]
    D --> DB[("Neon Postgres<br/>pooler, limited role")]
```

## The five open questions

Facts and sources: `docs/RESEARCH.md`, "Sign-in and hosting". "Try" = Neon does not document it, so it is tried on the real
project before the code that needs it.

| Question | Answer planned | Try first |
|---|---|---|
| Five accounts by script | The script signs up each account while sign-up is open, saves its user ID in `employees.auth_user_id`, then sign-up is closed in the console and the script checks that it is refused | Neon Auth in Singapore; that closed sign-up leaves existing accounts working |
| One click without a password in the browser | Our server signs in to Neon Auth and returns only the 15-minute token. One click and the form call the same function | How a server gets the token after `/sign-in/email` |
| Two employees at once | Each column keeps its own token in page memory. No Neon cookie reaches the browser. A reload signs out | - |
| Limits on Neon Auth's own endpoint | We can't add one there, so passwords are long random values nobody could guess. Ours counts per IP | **Neon's own limit, see below** |
| Identity per transaction through the pooler | `set_config(..., true)`, as today. Neon documents that it ends with the transaction | Lock 2 alone, through the pooler, as all five |

**The main risk came true (tried 22 Dec).** Of 15 sign-ins in a row, 5 passed and the rest got 429 for about 9 seconds. All ours
come from our server, so visitors would block each other. He left the choice to me: **reuse each employee's current token.**

- One function for one click and for email + password. It compares the password with the one worked out from our secret, so
  wrong guesses, unknown emails and strangers' accounts are refused without asking Neon.
- The current token is one database row per cast member, handed out until about 5 minutes are left. Then one request at a
  time signs in to Neon Auth and saves the new one (row lock).
- If Neon refuses or is down: hand out the old token while it still works, otherwise `503` with `Retry-After`.
- Cost: a column may need signing in again after 5 to 15 minutes. Tokens that live 15 minutes at most sit in our database.

## What gets built

| File | What |
|---|---|
| `sign_in.py` | Email + password in, token out; the cast's passwords; hides Neon Auth's replies |
| `migrations/0004_sign_in.sql` | Sign-in attempts: one row per hashed IP, counted in one step, with an end time. Current tokens: one row per cast member |
| `api.py` | `GET /cast`, `POST /sign-in`, `POST /sign-in/{cast_role}`, security headers |
| `main.py` | Reads the settings, names a missing one, serves the API under `/api` |
| `prepare_site.py` | Run from the laptop as the owner: migrations, the limited role's password, the five accounts |
| `web/` | Next.js: one plain page, two columns; loading, empty, error and success states; content security policy |
| `vercel.json` | Both parts on one address: `/api/*` to Python, the rest to Next.js |
| `ci.yml` | Secret scan of the git history and the browser bundle, dependency audits, front end checks |

New Python dependencies: none. New front end: Next.js and React (FastAPI and Next.js hide the servers).

## Options

| Part | Option | Good | Bad | Chosen? |
|---|---|---|---|---|
| Cast passwords | All five worked out from one secret | One value to keep; the script and the site always agree | Changing it means making the accounts again | Yes |
| | Five saved passwords | Change one at a time | Five more secrets to copy by hand | |
| Accounts | Script signs up, then sign-up closes | Works with a chosen password | Open for a few minutes; a stranger's account is refused anyway | Yes |
| | Neon's own API | Sign-up never opens | Can't set a password, and needs an account-wide key | |
| Page policy | A new code per page view | No inline script runs without it | Each view runs a function | Yes |
| | Allow inline scripts | Static page | Weakens the protection where the tokens are | |

## Assumptions: say if any is wrong

1. **Sign-in addresses end in `.example`** (`connor.obrien@redwoodinference.example`), not the directory's
   `redwoodinference.com`. That could be a real domain: whoever owns it could ask Neon for a password reset and get the account.
2. **Limit: 30 sign-ins per IP in 10 minutes**, both ways of signing in together. Then `429` with `Retry-After`.
3. **The page has no list of documents:** you type a document ID. Search comes in #6 and the design in #10.
4. **Database changes are run from the laptop before a push**, not by the deploy, so Vercel never holds the owner's address.
   This bends B1: nothing but the order of the steps stops a deploy after a failed migration.
5. **Only the live site gets the settings.** Preview copies have none, so they don't start.
6. **The dataset goes to Neon now** (78 MB of the free 1 GB), with the existing command.

## Checks first (K2)

- `test_one_click_and_password_sign_in_open_a_document`: both, for all five
- `test_wrong_password_and_unknown_email_get_the_same_reply`: status, body and headers
- `test_a_real_account_that_is_not_an_employee_is_refused`
- `test_sign_in_attempts_are_limited_per_ip`: both ways count, another IP still works, same-moment requests, the window ends
- `test_ip_addresses_are_stored_hashed`; `test_sign_in_unavailable_is_503`, never "wrong password"
- `test_a_token_is_reused_until_it_is_nearly_over`: many sign-ins, one at Neon Auth, also at the same moment; a wrong password
  never reaches Neon Auth; Neon Auth refusing = old token while it works, then 503 with `Retry-After`
- `test_every_reply_has_security_headers`; `test_a_missing_setting_stops_startup_with_its_name`
- The permission table gains the new endpoints
- CI: a planted fake key makes each secret scan fail once
- Live: lock 2 alone and both locks for all five, through the pooler; a forged IP header does not dodge the limit; sign-up
  refused; two employees at once, each opening what the other may not; desktop and 360 px

## Two sessions

1. **Settle and API:** you do `SETUP.md` step 3; I try the open points, write them down, then build the API part.
2. **Page and live site:** `web/`, CI, your Vercel steps, the live checks.
