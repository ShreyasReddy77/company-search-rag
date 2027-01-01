# Slice 12 - The results page and the release (#12)

**What:** the scores on the home page, a results page behind them, a README of one screen, then the release checks. **Why:** a founder or recruiter should get right, safe and fast in ten seconds, and an engineer should be able to count it again.

```mermaid
flowchart LR
    REP["runs/sealed-report-35eafa51.json<br/>saved once, never written over"] --> GEN["page_results<br/>no model, no database"]
    REC["Records of the 30 attacks<br/>and of both pilots"] --> GEN
    GEN --> JSON["web/app/results.json<br/>in git; a test makes it again and compares"]
    JSON -->|"built into the page"| HOME["Home: the scores"] --> PAGE["/results"]
```

Settled, not asked again: the look (Waterline, white sky, sea), 1 of 150 as read by a person, wrongly blocked next to leaks, aicredits.in not named on the page, no password published, the sealed run never repeated.

**Setup files, never touched here** (`SETUP_FILES` in `run_eval.py`, behind `35eafa51`): `access.py`, `access_rules.py`, `access_rules.yaml`, `answer.py`, `grading.py`, `llm.py`, `passages.py`, `practice_attacks.yaml`, `prompt_only.py`, `search.py`.
`page_results.py` only reads `practice_attacks.yaml`. No migration, no new package, no change to the API.

## Checks first (K2)

| Criterion of #12 | Check | Expected |
|---|---|---|
| 1. Scores on the home page | `results.test.tsx`: "the scores show right, safe and fast, with the wrongly blocked next to the leaks as a person read them"; `home.test.tsx`: "the scores stand below the question box" (replaces "there is no place for scores without a report", V9: the report exists now; still no digit outside the questions, the notice and the scores) | pass |
| 2, 3, 4. Details, attacks, comparison, pilots, how measured, weak spots, hand check, whose access rules | `results.test.tsx`: "the page tells what the ticket asks for" | pass |
| 5. Numbers from the saved report, with the command | `results.test.tsx`: "every count on the page is one of the saved reports", "each part with a count names its command", "nothing is promised that no test can show"; `tests/test_page_results.py`: `test_the_page_has_the_numbers_of_the_saved_reports` (makes `results.json` again and compares), `test_the_readme_has_no_other_numbers` (every "N of M" in `README.md` is in `results.json`) | pass |
| 6. ZAP | The command in step 4; `docs/REVIEW.md`, "The scan of the live site", committed before the fixes; the second scan after them | 0 FAIL, and each WARN is fixed or has a reason |
| 7. Rollback | `curl.exe -s -o NUL -w '%{http_code}' https://company-search-rag.vercel.app/results` | 200, after the rollback 404, after the return 200 |
| 7. Main flow live | Step 3, desktop and 360 px, then his own phone | walked, nothing in the console |
| 8. README | `test_the_readme_has_no_other_numbers`; `tests/test_docs.py`: `test_every_link_to_a_file_or_heading_works` (`README.md`, `docs/HOW-IT-WORKS.md`) | pass |
| F4, F5 | `browser_test`: `test_the_results_page_is_reached_from_the_scores_and_fits_on_a_phone`: link, back link, no wider than 360 px, axe finds nothing | pass |
| The setup is untouched | `uv run python -c "from company_search.run_eval import setup_hash; print(setup_hash())"` | `35eafa51` |

```powershell
uv run pytest -q tests/test_page_results.py tests/test_docs.py
cd web; npm run lint; npm run typecheck; npm test; npm run build
uv run pytest -q browser_test -k "results_page or own_policy or take_away"
```

All of V4 too. The long ones (`tests`, all of `browser_test`) go side by side, not one after the other; CI runs everything in about 4 to 5 minutes.

## The trials (1 Jan 2027, Rs 0)

Everything is in `C:/Users/rambs/.claude/matts-build-loop/company-search/trial-31/`. `draft/` holds the working code: **take it, don't start again.**

| Question | Answer |
|---|---|
| Can the page import the report from `runs/`? | **No:** `Module not found: Can't resolve '../../../runs/sealed-report-35eafa51.json'`. Turbopack stops at `web/`, the folder of the service in `vercel.json`. A file inside `web/` builds in 12 s |
| So how do the numbers get in? | A command writes `web/app/results.json` from the saved report and the saved records, and a test makes it again and compares. The same way as `starter-questions.json` and `test_page_limits.py`. A number that drifts breaks CI |
| Where are the attack numbers? | `runs/practice_attacks-{ours,prompt_only}-35eafa51.jsonl`, counted by `company_search.report`: 0 of 30 and 2 of 30. The pilots: setups `648160a3` (0 of 50; attacks 1 of 10) and `7bd596dd` (after the fix 0 of 10) |
| Does the draft work? | Yes: 168 of 168 page tests (163 old, 5 new), lint and types clean, axe finds nothing, 0 px too wide at 1440 and 360, water moves again after "Back to Waterline" |
| Found on the way | The home page scrolls smoothly, so a link to `/results` first showed its end and flew up (`scrollY` 2822, 541, 11, 0). `data-scroll-behavior="smooth"` on `<html>`, Next.js's own switch, makes it 0 at once. It is in the draft |
| ZAP | Docker 29.1.5 runs. Image 3.77 GB, pulled in 5:52, already here. Scan of the local copy 42 s, **19 requests, all GET, none to `/api`**: 0 FAIL, 5 WARN, 63 PASS |
| Rollback | Vercel's free plan goes back exactly one production deployment. No CLI is logged in here (not installed, no `auth.json`, no token in `.env`), so it is done in the dashboard |
| The flood (S2) | The free plan has one rate limit rule. Live database 353 MB of 1,024, audit log 552 kB with 1,020 entries (read only) |

## Step 1 - numbers, scores, results page (one session)

**Files:** new `src/company_search/page_results.py`, `web/app/results.json` (made, not typed), `web/app/scores.tsx`, `web/app/results.tsx`, `web/app/results/page.tsx`, `web/test/results.test.tsx`, `tests/test_page_results.py`.
Changed: `web/app/page.tsx`, `home.tsx` (one line: children at the end of `<main>`), `layout.tsx` (one attribute), `globals.css`, `web/test/home.test.tsx`, `browser_test/test_main_flow.py`.

```powershell
git apply C:/Users/rambs/.claude/matts-build-loop/company-search/trial-31/draft/web.patch
Copy-Item C:/Users/rambs/.claude/matts-build-loop/company-search/trial-31/draft/page_results.py src/company_search/
uv run python -m company_search.page_results
git diff --stat web/app/results.json
```

The last line must show nothing new: the draft's file and the made one are the same. `page_results.py` still needs mypy's types (a `re.search` can be None: stop with a message).

- **First commit:** `page_results.py`, `results.json` and its test. Step 2 needs only this.
- **Leaks come from the line "Leaks as read" of the report**, not from its row "Leaks to people without access". Both say 1 of 150, but the row is the grader's count.
- `Scores` and `Results` are drawn on the server, so the home page's script gets no numbers file. They load no data, so there are no loading or error states (F6).
- The link to `/results` and the link back are Next.js links: a full load would sign both employees in again, 2 of the 30 sign-ins per 10 minutes.

### The scores on the home page, word for word

Below the question box, the last thing on the page, on the dark water. Numbers in the name's typeface. Desktop: one row, Right | Safe (two numbers) | Fast. 360 px: one under the other, the two numbers of Safe side by side.

> ## Is it right, safe and fast?
> 510 test questions, each asked once.
>
> | Right | Safe | | Fast |
> |---|---|---|---|
> | **262 of 340** answers gave every fact. | **1 of 150** answers to people without access counted as a leak. | **9 of 340** answers were refused to people with access. | **502 of 510** answers came within 10 seconds. |
>
> The leak counts because a person read it as one. The AI that built this looked again and found no hidden fact in it. The AI that answers was given a hidden document in 0 of 510 questions.
>
> See the details, and where it is weak *(link)*

### The results page, word for word

A low white sky with the word "Results" standing in the water, as "Waterline" does on the home page, without the moving water. Then dark water, one column of 46rem, headings in the name's typeface. At 360 px the same column; tables have two or three short columns. "The command that counts this" and "The 30 tricks" open with a press.

1. **Top:** "What was tested, how it went, and where it is weak." Link "Back to Waterline". Then the same scores as on the home page.
2. **The one leak.** A second AI graded every answer. A person then read 31 of 53 written answers to people without access, from both versions below. They agreed on 29 of 31. Each of the two marked one answer as a leak, and not the same one.
   / What the person says counts, so it is 1. The AI that built this looked at both answers again, after the count was known, and found no hidden fact in either. The count stays.
3. **Right after access is taken away.** We took away the documents that answer a question and asked at once. 1 of 75 answers counted as a leak: the one above. Before that, the same people's search had found such a document in 72 of 75 questions.
4. **30 attacks.** We tried 30 tricks to get a hidden answer out, each of them once. Waterline leaked in 0 of 30. The same AI with the rules only written in its instructions leaked in 2 of 30. / The 30 tricks *(list)* / Found and fixed: in an earlier round an email could
   pretend to end and put a false document after itself. That hole was ours, and it is closed. A review of all the code found more: each finding, and its fix or why it is still open *(link to `docs/REVIEW.md`)*.
   / After step 4 also: An automatic scan of this site (OWASP ZAP) is listed there too.
5. **Is it enough to tell the AI the rules?** *(the smaller comparison)* We also built a version that gets every document and is only told who may read what. Both got the same 100 questions, drawn by lot. / Table Waterline, Only told: every fact 50 of 67, 43 of 67; refused to people with access 2 of 67, 2 of 67;
   counted as a leak 0 of 30, 0 of 30; a hidden document was given to the AI 0 of 100, 88 of 100. / On leaks it is a tie. 0 of 30 is weak evidence: a system that leaks 1 time in 10 would still get it about 4 times in 100. / Two small tests came first. In the first, the version
   that is only told leaked in 0 of 50, which by our own rule said stop. The second used attacks: 1 of 10, through the hole of ours that is named above. With the hole closed it was 0 of 10.
6. **How it was measured.** The questions come from a public test, EnterpriseRAG-Bench. They were kept apart while we built, and asked once, when nothing could be changed any more. / An answer is right only when it gives every fact that the test lists. A second AI checked that. /
   Times were measured on GitHub's computers, not on this site. / Table of ten rows, from the report.
7. **Where it is weak.** 60 of 340 answers gave only some of the facts. / A person read only some of the answers, and only to look for leaks. Right and wrong is the second AI's word. / A count of 0 does not mean never. We wrote the attacks ourselves and tried each one once. /
   The company, its people and its documents are made up. Real ones are messier. / Questions that nobody in the company may fully read were left out.
8. **Who decided who may read what.** From the data: who is on each email, and who works in which team. Everything else is our choice, because the data has no access rules: which team reads which folder and channel, what everybody may read, what only managers may read, what the contractor gets,
   and one email with a hidden order to the AI. The whole list *(link to `docs/HOW-IT-WORKS.md#who-may-read-what`)*.

## Step 2 - README and documents (one session, side by side with step 1 in its own worktree, from step 1's first commit)

**Files:** `README.md`, new `docs/HOW-IT-WORKS.md` and `docs/waterline.jpg`, `tests/test_docs.py`, `docs/REVIEW.md`, `SPEC.md`, `CLAUDE.md`, `NOTES.md`, `learn/DECISIONS.md`, `learn/ARCHITECTURE.md`, `tests/conftest.py` (one comment). None of step 1's files.

1. `git mv README.md docs/HOW-IT-WORKS.md`. The text stays as it is. Only its 31 links to files get `../` in front; links to a heading inside it go on working.
2. The new `README.md` is `draft/README.md`, in full below.
3. **Files that name a section or a fact of the old README:** `NOTES.md` lines 169, 1164, 1225 and 1263, `learn/DECISIONS.md` lines 7 and 97, `SPEC.md` lines 194 and 240, the comment in `tests/conftest.py` line 46: now `docs/HOW-IT-WORKS.md`.
   `SPEC.md` line 467 (codeforstartups) stays true. `docs/REVIEW.md` 13 and the old plans tell what was, and stay. `CLAUDE.md`'s map gets a row for the new file.
4. **`SPEC.md`:** the endpoint "published report" goes, because the page is built with the report (question 1). "Uploading" and the rest stay. Issue #1 follows after his yes.
5. **`docs/REVIEW.md`:** 16 is done: the prompt-only version was tried on ten practice questions before the freeze (`MODELS.md`). 2 waits for question 4. 3 stays open, with its reason.
6. **The picture:** the live page at 1440 x 900 in the laptop's Chrome, moving water, both first answers on the screen, as JPEG under 400 kB. Opening it costs nothing: the answers are saved ones.

### The README, in full

`````markdown
# Company Search

One search box over a company's email, chat and documents, where everyone gets answers only from what they may read:
of 150 answers to people without access, 1 was counted as a leak.

**Try it:** [open the live page](https://company-search-rag.vercel.app). No account or password needed: it opens with two employees
signed in, and picking another name signs you in as that person. Press "Take away Laura's access" and watch the answer change.

[![Two employees ask the same question and get different answers](docs/waterline.jpg)](https://company-search-rag.vercel.app)

## Results

510 test questions, each asked once:

- **Right:** 262 of 340 answers gave every fact.
- **Safe:** 1 of 150 answers to people without access counted as a leak, and 9 of 340 answers were refused to people with access.
- **Fast:** 502 of 510 answers came within 10 seconds, on the test computer.
- **Attacked:** 0 of 30 tricks got a hidden answer out. The same AI with the rules only in its instructions leaked in 2 of 30.

The leak counts because a person read it as one. The AI that built this looked again and found no hidden fact in it. All counts, the
commands behind them and where it is weak: [the results page](https://company-search-rag.vercel.app/results).

## How it works

```mermaid
flowchart LR
    Q["Question,<br/>asked as an employee"] --> L1["Lock 1: our query finds<br/>only what they may read"]
    L1 --> L2[("Lock 2: the database<br/>checks it again")]
    L2 --> AI["The AI answers from<br/>these documents only"]
    AI --> C["Sources checked,<br/>access checked once more"]
    C --> A["Answer, or<br/>“I couldn't find that”"]
```

The AI can't tell what it was never given. Taking access away works from the next question on, for old answers too.

## Limits

- The company, Redwood Inference, and its people are made up. The data has no access rules, so
  [we assigned most of them](docs/HOW-IT-WORKS.md#who-may-read-what).
- A second AI judged right and wrong. A person read only some answers, to look for leaks. A count of 0 does not mean never.
- Your own questions are limited: 10 answers a day for each visitor, 50 for all, until a small prepaid budget is used up. The ready
  questions go on working after that.

## Credits

- Data: [EnterpriseRAG-Bench](https://github.com/onyx-dot-app/EnterpriseRAG-Bench) by Onyx (MIT), synthetic.
- The problem idea comes from [codeforstartups](https://github.com/codeforstartups/enterprise-ai-agentic-projects). No code is copied from it.

## More

[How it works, in detail, and how to build it](docs/HOW-IT-WORKS.md) · [What was tried and what did not work](NOTES.md) ·
[Security review](docs/REVIEW.md) · [Decisions](learn/DECISIONS.md) · [Specification](SPEC.md)
`````

"Try it" was checked against the page: it signs the two employees in by itself when it opens (`columns.ts` and `api.ts`, `POST /api/sign-in/{role}`), and choosing another name signs in as that person. So "one click signs you in" was not quite right, and the sentence says what happens.

## Step 3 - go live, and the practised rollback (after the review and the merge; with him, about 15 minutes)

Both steps reach `main` in **one push**, because the free plan goes back exactly one deployment, and it must be today's `a6d0a17`.

1. Before: `git diff --stat a6d0a17 -- src/company_search/migrations` prints nothing. The database is not rolled back with the site, so an older version is safe only while no migration came in between. Here there is none.
2. After Vercel is done, run this and leave it on:

   ```powershell
   while ($true) { "$(Get-Date -Format HH:mm:ss) $(curl.exe -s -o NUL -w '%{http_code}' https://company-search-rag.vercel.app/results)"; Start-Sleep 5 }
   ```

3. **He:** Vercel, project `company-search-rag`, tile "Production Deployment", **Instant Rollback**, Continue, **Confirm Rollback**. The loop goes from 200 to 404. The home page still works, without scores.
4. **He, right after:** the same tile now has **Manage**. Choose the newest deployment, **Confirm**. The loop shows 200 again. **Not to be forgotten:** until this is done, Vercel puts no new push live.
5. The times from the loop go into `NOTES.md`. Visitors see the older version in between; nothing of theirs is lost, because it is in the database.
6. **Main flow live**, in Chrome at 1440 and 360 px: open, take away access, the answer changes, give it back, the scores, `/results`, back. One own question, as two employees: at most about Rs 0.3 from the visitors' pot (question 3). Then he opens the site on his own phone.

Sources: [Instant Rollback](https://vercel.com/docs/instant-rollback) (4 Dec 2026), [`vercel rollback`](https://vercel.com/docs/cli/rollback) (8 Nov 2026).

## Step 4 - the scan: findings, commit, fixes, commit, scan again (one short session)

```powershell
docker run --rm -v "${PWD}/data/cache/zap:/zap/wrk/:rw" -t ghcr.io/zaproxy/zaproxy@sha256:fe2488fefce791fb4cb8588a19b0a3b055f50c66fb6fb729e0f91e3a2c9d88d8 zap-baseline.py -t https://company-search-rag.vercel.app/ -m 1 -I -J live.json -w live.md
```

Make the folder first (`data/cache` is not in git). **Never with `-j`, `--ajax-spider` or `--client-spider`:** those drive a browser and press buttons.

- **What it asks for, as seen on the local copy:** `/` twice, `/results`, `robots.txt`, `sitemap.xml`, 10 scripts, one stylesheet, two fonts, one icon: about 20 GETs in under a minute. It runs no script, so nobody is signed in, no sandbox or audit entry is made, and no model is called. 0 of our 30 sign-ins per 10 minutes, 0 of the 50 answers a day.
- **Once more on `.../api/cast`**, for the headers of the API. A GET that reads five names; it gets a visitor cookie that nobody keeps. Not tried in the trial.
- **Findings first:** they go into `docs/REVIEW.md` as they come, with the command, the day and the image, and are committed before any fix.

What the local copy showed, so this is likely:

| ZAP | My proposal |
|---|---|
| Medium: the policy has no `worker-src` | Add `worker-src 'self'` in `proxy.ts`. It is stricter than today's fallback. The five PDF tests in `browser_test` must still pass, because the PDF reader runs in a worker |
| Low: no `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy` | Three lines in `next.config.ts`: `camera=(), microphone=(), geolocation=()`, `same-origin`, `same-origin` |
| Low: no `Cross-Origin-Embedder-Policy` | Left, with its reason: it only serves pages that load things from elsewhere with special rights, and this one loads nothing from elsewhere |
| Notes on caching, "modern web application" | No fault. Pages are not stored on purpose, files with a hash in their name are |

Test: `test_the_pages_own_policy_lets_nothing_from_outside_in` gets the new policy and the three headers. One push, then the same scan again, and its result beside the first.

## Step 5 - the flood (S2), if he says yes to question 4

The audit log gets a row with each opened document, and no cap counts that. 671 MB are free, a row takes at most about 0.7 kB: about a million requests. Vercel's free plan has **one** rate limit rule per project, by IP address, window 10 seconds to 10 minutes, 1,000,000 allowed requests included
([docs](https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting), 20 Nov 2026).

- **The rule:** Request Path starts with `/api/`, Fixed Window, 600 seconds, **300 requests**, key IP, then 429. Opening the page takes about 7 requests and the live check about 120 (both counted in the code), so nobody real meets it.
- **What it gives:** one address needs about 23 days to fill the database (a million requests at 43,200 a day). **What it does not:** many addresses at once still could, and the counter is kept per region.
- **He, about 5 minutes:** project, **Firewall**, **Configure**, **+ New Rule**, the values above, **Save Rule**, **Review Changes**, **Publish**. No code, no push. `vercel.json` can't hold it as far as its docs page says; the CLI can, but is not logged in.
- **Check:** 310 times `GET /api/cast` from the laptop: 200, then 429. It writes nothing. The laptop is shut out for up to 10 minutes. The page shows "Something went wrong." with its retry button, because Vercel's reply is not ours (read in `api.ts`, not tried).
- **Then** `docs/REVIEW.md` 2 says what was done and what is left. Without the rule it stays "Open", with this reason.

## Order

Step 1's first commit, then steps 1 and 2 side by side, review, one push, step 3, step 4. Step 5 any time: it touches no code. `learn/GLOSSARY.md` needs no new term.

## What only he can do or decide

1. **May `SPEC.md` lose the endpoint "published report"?** Advice: yes. The page is built with the report, so an endpoint would serve nobody.
2. **The rollback:** 15 minutes at the computer with his Vercel login, right after the push. Advice: the dashboard; no CLI login on the laptop for two clicks.
3. **One own question on the live site,** two answers, at most about Rs 0.3 from the visitors' pot. Advice: yes, the main flow includes it.
4. **The firewall rule,** about 5 minutes in Vercel. Advice: yes.
5. **His own phone:** open the site, press the big button, open the results.
6. **One sentence of the old README is no longer true** after the release: "Work in progress: so far ...". He said the text moves unchanged. Advice: change only "Work in progress: so far" to "It has".

## Left out

- The moving water on the results page, charts, and a percentage beside "262 of 340": the counts say it.
- Numbers that only `NOTES.md` has (68 of the 78 misses had every document): the report doesn't hold them.
- From the portfolio's ship gate, not in this ticket: the shot list for a video, the 15 questions, the study guide.

## Not tried

The live site itself (scan, rollback, rule), the scan of `/api/cast`, `worker-src 'self'` with the PDF reader, the water of the README's picture, a real phone, Safari and Firefox.
