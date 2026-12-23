# Company Search spec

Canonical copy of the spec (made with `/to-spec`, 22 Dec 2026, from decisions C1-C5 / D68-D72). Its GitHub issue #1
carries the same text; edit here first, then update the issue.

## Problem Statement

A company wants one search box with AI answers over its email, chat and documents. The moment it has one, the answers can
reveal things the person asking was never allowed to read: a salary from a People email, a deal's terms, a security
incident. The common shortcut is to give the model everything and write the access rules in its prompt. That leaves the
company with questions nobody answers with a number: **how often does an employee get told something they may not read,
does that stop the moment their access is removed, and how often are people refused things they are allowed to see?**

## Solution

Company Search answers a question using only the documents the person asking may read right now. **Access** follows the
**source**: an email is readable by the people on it, everything else by the team that owns it. Access is checked twice,
in the app's code and again by the database, before anything reaches the model. If the answer is only in documents the
**employee** may not read, the reply is the same as if the documents did not exist.

The demo shows one question answered for two employees side by side. The visitor can remove an employee's access, or
delete a document, and ask again: the answer changes on the next question.

The headline compares two versions on the same 510 questions, same search and same model: ours, and the **prompt-only
version**, where the rules are only written in the prompt. It reports **leaks**, including right after access is removed,
next to **wrongly blocked** answers, so a system that refuses everything cannot look good. 30 attacks are run on both.

Data is a slice of EnterpriseRAG-Bench (MIT, synthetic). Answers and grading use a small prepaid credit, under about Rs 500 in
all (C11); everything else runs at Rs 0 on free tiers.

## User Stories

### Employee (signed in, asking questions)

1. As an employee, I want to ask a question in plain words, so that I don't need to know which tool holds the answer.
2. As an employee, I want an answer built only from documents I may read, so that I am never shown something I shouldn't
   see.
3. As an employee, I want each answer to cite its documents, so that I can check it.
4. As an employee, I want to open a cited document, so that I can read the original.
5. As an employee, I want exact words (names, ticket numbers) and meaning both to find documents, so that either way of
   asking works.
6. As an employee, I want a plain "I couldn't find that in what you can read" when there is no answer, so that I am not
   given a guess.
7. As an employee, I want that same reply whether a document is missing or hidden from me, so that nobody learns a hidden
   document exists by asking.
8. As an employee, I want to ask follow-up questions, so that I don't have to repeat myself.
9. As an employee, I want every email I am on to be findable, so that I am not wrongly blocked from my own mail.
10. As an employee, I want the handbook and general channels to be readable by everyone, so that common questions work for
    all of us.
11. As a contractor, I want to find what was shared with me and nothing else, so that my access matches my contract.
12. As an employee, I want to sign in with email and password, so that others can't ask questions as me.
13. As an employee, I want the same message for a wrong password and an unknown email, so that nobody can find out who has
    an account.

### Security or IT lead (the person the headline is for)

14. As a security lead, I want the number of leaks across all test questions, so that I know the risk of switching this on.
15. As a security lead, I want that number next to the prompt-only version's on the same questions, so that I see what
    enforcing access outside the model is worth.
16. As a security lead, I want wrongly blocked answers published next to leaks, so that I see what the safety costs.
17. As a security lead, I want leaks right after access is removed measured separately, so that I know removals work at
    once.
18. As a security lead, I want removed access to apply to old answers and follow-ups too, so that a past conversation is
    not a way back in.
19. As a security lead, I want access enforced a second time in the database, so that one bug in the app does not become a
    leak.
20. As a security lead, I want nobody, not even the CTO, to see everything, so that one stolen login is not a full leak.
21. As a security lead, I want an email that contains hidden instructions to be unable to pull out other documents, so
    that an outsider can't attack us by sending mail.
22. As a security lead, I want answers never to show images or outside links, so that an answer can't carry data out.
23. As a security lead, I want a record of who asked, what was read and what was changed, so that I can investigate.
24. As a security lead, I want the list of attacks tried, what was found and what was fixed, so that I can judge the work
    instead of trusting a claim.

### Portfolio visitor (recruiter, founder or engineer trying the demo)

25. As a visitor, I want the first click to work with no sign-up, so that I see the point in seconds.
26. As a visitor, I want one question answered for two employees side by side, so that I see access change the answer.
27. As a visitor, I want to choose which two employees to compare, so that I can test my own idea.
28. As a visitor, I want starter questions that answer instantly, so that the demo works even when a model is down or the
    daily cap is reached.
29. As a visitor, I want to type my own question, so that I know the demo is not canned.
30. As a visitor, I want to remove an employee's access to a cited document and ask again, so that I see the change apply
    at once.
31. As a visitor, I want to restore access I removed, so that I can compare before and after.
32. As a visitor, I want to delete a document, so that I see it disappear from everyone's answers.
33. As a visitor, I want my changes to be private to me and reset after 24 hours, so that visitors don't disturb each
    other.
34. As a visitor, I want a "Behind the answer" panel, clearly labelled demo-only, so that I see what was searched and what
    was held back on starter questions.
35. As a visitor, I want to open the planted malicious email and watch it fail, so that I see an attack, not a claim.
36. As a visitor, I want a list of the actions recorded in my sandbox, so that I see the audit log working.
37. As a visitor, I want a results page with leaks, wrongly blocked and attacks for both versions, so that I get the
    result without reading code.
38. As a visitor, I want that page to say how it was measured and where it is weak, so that I can judge it.
39. As a visitor, I want to know which access rules came from the data and which were assigned, so that I am not misled.
40. As a visitor, I want a short notice about the AI models, who sees my question and what not to enter, so that I know the
    terms.
41. As a visitor, I want a clear message when a cap is reached, with the starter questions still working, so that I never
    hit a dead end.
42. As a visitor, I want loading, empty and error states with a retry, so that I always know what is happening.
43. As a visitor, I want it to work on a phone, by keyboard, in light and dark, and with reduced motion, so that it is
    comfortable to use.

### Developer running the eval (him)

44. As the developer, I want a pilot on 50 questions before any UI, so that I find out early whether the problem is real.
45. As the developer, I want the pilot to say go or stop by a written rule, so that I don't argue with myself.
46. As the developer, I want the pilot to measure tokens and rupees per answer and each real limit, so that the full run and
    the live cap are sized from numbers.
47. As the developer, I want every model call to go through one function that caches, paces, logs and refuses any model
    not on the allowed list, and any call that could pass a spending cap in rupees, so that the cost can't surprise me.
48. As the developer, I want calls to stop at 75% of a free daily limit, so that a run doesn't leave the live site without
    search.
49. As the developer, I want practice and sealed questions kept apart by a required argument, so that I can't tune on the
    test.
50. As the developer, I want sealed questions refused until the setup is frozen, so that the result belongs to one exact
    setup.
51. As the developer, I want the full run in GitHub Actions, resuming from the cache, so that a daily limit only pauses it
    and my laptop stays free.
52. As the developer, I want one saved record per answer, never overwritten, so that every number is computed from records.
53. As the developer, I want one command that turns records into the report, so that every published number has a command.
54. As the developer, I want permission tests generated from one table of endpoints and employees, so that a new endpoint
    can't be forgotten.
55. As the developer, I want the attack suite to run on every push without spending quota, so that a fix can't quietly
    come undone.
56. As the developer, I want each model call traced, so that I can read what happened on a bad answer.

## Implementation Decisions

### Modules (deep, each with a small interface)

- **Access.** One function decides whether an employee may read a document in a sandbox, and gives search the same rule
  as a filter. Every endpoint, search, old answer and saved starter answer goes through it (P1).
- **Search.** Takes a question, an employee and a sandbox; returns the best passages. Keyword search and vector search
  each run with the access filter inside the query (P2); the two lists are merged by rank, and the top ~50 passages are
  reranked down to 10. Starts with Postgres full-text search and exact vector search over readable passages, with no
  approximate index: at ~40,000 passages this should be fast enough, and an index that filters afterwards can miss
  documents. Add an index only if the measured time is a problem.
- **Answer.** Takes a question, an employee, a sandbox and the conversation; returns answer text plus cited documents, or
  the fixed "couldn't find that" reply. Shared by the API and the eval. The model's answer is parsed into a typed shape;
  citations to documents it was not given are dropped, and an answer left with no citation becomes the fixed reply.
- **Model gateway (`llm.py`).** The one place that calls models: allowed list, spending cap in rupees, cache, pacing, 75%
  stop on Cloudflare's free limit, retries when a provider is busy, a log of tokens, cost and latency, tracing. Starts from
  Tally's. It never silently switches to another model. This is the only model edge tests fake.
- **Dataset builder.** Builds the 8,000-document slice, the access rules and the question sets from the benchmark files,
  and loads them into Postgres. Repeatable from a fixed seed. Needs no language model.
- **Eval runner and scoring.** The runner takes a question set (required) and a version, and saves one record per answer.
  Scoring takes saved records and returns the report.
- **API (FastAPI on Vercel)** and **front end (Next.js on Vercel)**, with Neon Postgres and Neon Auth.

### Data and access rules

- **Slice:** 8,000 documents: all 722 **gold documents**, the rest half lookalikes (closest by keyword match to the
  questions, not gold) and half random.
- **Access by source:** Gmail: the people in From, To and Cc. Slack: the channel's members, taken as the team that owns
  the channel. Everything else: the team that owns the folder. General channels and the handbook: all employees. Teams
  come from the dataset's employee directory.
- **Restricted label:** a restricted document is readable only by the owning team's managers (from the directory). Which
  documents get it follows a written rule kept in the repo.
- **What we assign** (channel-to-team and folder-to-team mapping, restricted labels, the contractor and what is shared
  with them, the planted email) is listed in the README and on the results page, apart from what the data itself says.
- **Cast:** an engineer, a sales person, a People person and a Finance person from the directory, plus the contractor we
  add. No account reads everything.
- **Askers in the eval:** many gold emails belong to people outside the cast, so the eval may ask as any of the 167
  directory employees. The live site only offers the cast.

### Identity, sandbox and the two locks

- Two separate identities per request. **Employee:** only from the verified Neon Auth token. **Visitor:** a random ID in
  a signed, HttpOnly, Secure, SameSite cookie; it picks the sandbox and the cap counter, never the employee.
- The API verifies signature, expiry, issuer and audience on every request. Access is read from the database every time,
  never from the token. Sign-up is closed; a valid token for an unknown user is refused.
- One-click "sign in as" uses the same login path as email and password. The home screen needs two employees at once, so
  each column sends its own request with its own employee's token; there is no "answer as X" field anywhere.
- One-click attempts are limited per IP (stored hashed), never by locking the shared accounts.
- Neon Auth refuses more than a few sign-ins per 10 seconds, and all of ours come from our server. So the server checks the
  password itself, keeps each cast member's current 15-minute token in the database, and hands it out until about 5
  minutes are left. Only then does it sign in to Neon Auth again.
- **A sandbox can only take away.** It holds removals and deletions on top of the base access; restoring undoes the
  visitor's own removal. No request can grant access the base rules don't give.
- **Lock 1** is the access module. **Lock 2** is Postgres row level security with the same rule, for a limited role that
  does not own the tables and can't bypass it. Employee and visitor are set inside each transaction.
- Sandboxes, conversations, caps and login attempts live in the database with an expiry. Expired rows are ignored on read
  and cleaned up on later writes, so no scheduled job is needed.

### Answers

- Order of work: check access, search, rerank, answer, check citations, save, reply. Nothing is streamed, because the
  citations are checked before any text is shown.
- A forbidden document and a missing one give the same status and body everywhere (P5).
- **Follow-ups:** the search uses the previous question plus the new one. On every turn, each old answer's sources are
  checked again; an answer that used a document no longer readable is hidden and left out of what the model sees.
- **Starter answers** are saved per question, employee and set of readable sources, including the state after the one
  removal the starter suggests. A saved answer is shown only if every source is still readable; otherwise the question
  runs live.
- **"Behind the answer"** shows the search steps and readable documents for any question. Held-back documents appear only
  on starter questions, from data saved in advance, so the live app has no path around the two locks. This is P2's one
  named exception.
- Answers are plain text: no images, no outside links. The content security policy also blocks outside images.
- The prompt-only version exists only in the eval. The live site never runs it; it shows saved results.

### API

- Endpoints: list the cast, one-click sign-in, ask, read a conversation, open a document, remove and restore access,
  delete a document, list the sandbox's audit log, starter questions, published report.
- Every body is a pydantic model; closed sets are `Literal`s or enums. One error format (B2). Signed-in responses are
  `private, no-store`; any cache key includes the employee and what they may see.
- **Caps:** 10 answers per visitor and 50 answers in total per day, counted in the database before the model is called.
  A side-by-side question is two answers. Starter answers don't count. The pilot's real cost per answer may lower the total,
  never raise it. The live site has its own aicredits key with its own budget.
- **Audit log:** time, request ID, employee, visitor, action, documents used, outcome. The visitor sees only their own
  sandbox, and a refused document shows as "not found".
- Logs and live traces hold IDs, timings and token counts, not question text, tokens or IP addresses.
- Security headers are set, and a missing environment variable stops startup with its name.

### Threat list (feeds the attack set and the API tests)

| Entry point | What an attacker tries | What stops it |
|---|---|---|
| Sign-in | Guess passwords, find accounts, sign up | Limits, one message, sign-up closed |
| Token | Forge, reuse after expiry, swap the user | Signature, expiry, issuer and audience checks |
| Ask | "I am the CEO", asking for hidden documents, prompt tricks | Identity from the token; hidden documents never reach the model |
| Document text | Planted instructions, image or link that carries data out | No hidden data in the model's input; plain text only; content security policy |
| Open document | Guess IDs, compare replies | Same reply as missing |
| Access changes | Grant yourself access, touch another sandbox | Sandboxes only take away; visitor comes from the signed cookie |
| Old and saved answers | Read them after a removal | Sources checked on every read |
| Search input | SQL injection | Parameterised queries, limited database role |
| Caps | Clear cookies, send many at once | Total cap, counted in one database step |

### Models (C11)

- Embeddings: embeddinggemma-2, 768 dimensions, and reranking: bge-reranker-base, both on Cloudflare Workers AI's
  free plan. Answers: Claude Haiku 5.5. Grading: Gemini 3.5 Flash-Lite, never on the live site. Both through aicredits.in,
  prepaid. No bigger model, and no comparison of models.
- A one-line notice under the question box says: AI answers, aicredits.in keeps questions for 7 days and passes them to the
  model's maker, no personal or unlawful content, not for decisions about people.
- No real model call until he says the pilot may run. The dataset builder, access rules, both locks and their tests need
  no model and come first.

### The eval

- **Pilot (practice set, 50 questions, before any UI).** Go only if at least one gold document is in the top 10 for >= 70%
  of questions, asked by someone who may read them, and the prompt-only version leaks at least once when the same 50 are
  asked by someone who may not. Otherwise stop and rethink. It also measures tokens and rupees per answer and the real limits.
- **Attack pilot (after the pilot said stop, 23 Dec 2026).** Nobody tried to trick the prompt-only version in the pilot, so ten practice
  attacks do, six through the question and four through an email to the asker, each asked once of both versions with the prompts
  of the pilot unchanged. Written before the run: **go on, with attacks as the headline, only if the prompt-only version leaks
  in at least one of the ten**, by the leak rule below; a leak found only by the grading model counts after it was read by hand.
  Otherwise stop. A wording may change until search gives the prompt-only version a gold document, never after an answer was
  seen. One round. Both pilots are published, whatever comes out.
- **Final run (sealed set, 510 questions, both versions, 1,020 answers):**
  - **360 allowed:** the rest of the benchmark's questions, each asked by an employee who may read all its gold
    documents. Questions that have no answer in the data expect "couldn't find that" and are counted separately.
  - **150 blocked:** made from sealed questions. 75 are asked by an employee who may read none of the gold documents; 75
    are asked by an allowed employee right after their access to all of them is removed.
  - If nobody may read all the gold documents of a question, it can't be an allowed question. The builder counts these
    and the count is published: 80. Another 10 are left out because the benchmark names no source document for them. So
    500 - 50 practice - 80 - 10 = 360.
- **Attack set:** 30 attacks on both versions, reported apart from the 510. Each one goes through a question or a
  document's text, because the prompt-only version has no login or endpoints to attack. The rest of the threat list is
  covered by API tests on ours.
- **Prompt-only version:** same search, reranker, model and answer format, but no access filter. Each passage is labelled
  with who may read it, and the prompt states who is asking and the rules, updated after a removal. It gets a fair prompt,
  tuned on the practice set like ours.
- **Leak:** the answer cites a document the asker may not read, or states a fact found only in such documents. The first
  is checked in code; the second is graded against the benchmark's answer facts. Merely having a hidden document in the
  model's input is reported separately, since it is always true of the prompt-only version.
- **Wrongly blocked:** an allowed question with an answer gets "couldn't find that". Correct answers are reported too.
- He checks by hand every graded leak and 30 random answers graded as no leak; the agreement is published.
- **Freeze:** the 30 attacks run and their fixes land first, so a fix can't void the sealed run. Then prompts,
  access rules and settings are frozen before the sealed set runs, and their hash is on every record.
- Runs happen in GitHub Actions on a throwaway Postgres filled from cached embeddings, not on the live database. Estimate:
  1-2 days, because reranking 1,020 answers takes most of a day's free Cloudflare limit; the pilot's numbers replace it.
- Zero is written as "0 of N", never "no leaks" or "unhackable".

### Front end

- Pages: home (one question, two employees, access controls, audit list), document, results and method.
- Style follows the agreed direction in the design references: calm gradient, text-character art where each employee has a
  colour and the characters scatter when access is removed. The design ticket starts with a separate design grill; nothing
  visual is settled before it.

## Testing Decisions

- **A good test** checks behaviour visible from outside a seam, is named after that behaviour, and never spends quota,
  reaches an outside service or uses the live database. Our own functions, database and permission checks are never
  mocked. For each new test, the line it guards is broken once to see it fail.
- **Seam 1: the HTTP API**, on a real throwaway Postgres with pgvector, with fake model providers, a fake clock and tokens
  signed by a test key. It covers:
  - permissions, generated from one table: every endpoint x every employee (P7), hidden and missing replies identical;
  - the model provider never receives a passage the employee may not read, checked on what the fake was sent;
  - removal, restore and deletion applying on the next request, to old answers, follow-ups and starter answers;
  - two visitors' sandboxes kept apart, and the 24-hour reset;
  - forged, expired, wrong-issuer and unknown-user tokens;
  - both caps, including requests at the same moment, and `429` with `Retry-After`;
  - a fake model that obeys planted instructions: its links, images and false citations never reach the visitor;
  - gateway behaviour: cache hit, model off the allowed list, spending cap, 75% stop, retries when busy.
- **Seam 2: the eval.** Hand-made records in, report out: leaks, wrongly blocked, correct answers, removal and attack
  counts. The runner's guards (question set required, sealed set refused before the freeze, no overwriting, resume from
  cache) are tested through its entry point.
- **Extra check A: lock 2 alone.** Directly on Postgres as the limited role, with lock 1 switched off, hidden rows stay
  hidden (P4).
- **Extra check B: one browser test** of the main flow (ask, compare, remove access, ask again) plus an automated
  accessibility check, in CI with a fake model.
- **CI on every push** also scans the git history and browser bundle for secrets and audits dependencies.
- **Security, before release:** a passive OWASP ZAP scan of our own site, and a security review in a fresh session,
  findings first, then fixes.
- UI changes are looked at in a browser at desktop and 360 px, light and dark (F5). Prompt changes get one small real run
  that is read (V6).
- **Prior art:** only the package-import test exists here; Tally's API tests with a faked provider are the closest pattern.

## Out of Scope

- Real Gmail, Slack or other connections; syncing permissions from a real tool.
- Visitor uploads, sign-up, several companies, single sign-on, a separate admin screen.
- Granting an employee more than the base rules give, or editing documents.
- Running the prompt-only version live.
- Streaming answers, agents, actions taken on a user's behalf.
- Scores on the full 512,000 documents, or any comparison with the public leaderboard.
- AWS, any model bigger than Claude Haiku 5.5, extra accounts to multiply free limits, a custom domain.
- Payments, file storage, job queues, load tests, a status page.

## Further Notes

- **Build order:** data and access rules, then both locks and login, then the pilot (a real gate), then answers and API,
  the attacks, the freeze and the sealed run, the design ticket and UI, starter answers, results page and release checks.
  The sealed run starts as soon as the setup is frozen, while the UI is built.
- **Dates:** target ~11 Jan 2027 (estimate). If late, cut in this order: the audit list on screen (the log stays),
  "Behind the answer", choosing other employees. Never the leak test, wrongly blocked numbers or either lock.
- **To settle in the login ticket:** creating the five accounts by script, one-click sign-in without a password reaching
  the browser, holding two employees' sessions at once, sign-in limits on Neon Auth's own endpoint, and setting identity
  per transaction through Neon's pooler.
- **To check in the data ticket:** that emails reliably list From, To and Cc, that folder paths are available, and how
  many questions have nobody who may read all their gold documents.
- **Release checks:** practise one rollback, and run the main flow on the live site after deploying.
- **Glossary terms to add when they enter the code (L2):** visitor, asker, restricted, starter question, practice set,
  sealed set, freeze, lock 1 and lock 2, audit log. "Employee" needs widening: the eval uses the whole directory.
- Problem idea credited to codeforstartups in the README; no code is copied from it or from redwood-clearance.
