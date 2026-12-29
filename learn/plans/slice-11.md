# Slice 11 - "Take away access": one button, the same question again (#11)

**What:** one big button under the two answers takes one employee's access to the cited document away, and the same question runs again by itself. **Why:** this is the live proof. The visitor
sees the answer go, or change, at the moment the access goes, and can give it back.

```mermaid
flowchart LR
    B["Take away Laura's access"] --> D["DELETE /documents/ID/access<br/>with Laura's token"] --> L["load again:<br/>readable documents + starter answer"]
    L -->|"a saved answer fits"| N["New answer in the old one's place<br/>no model, Rs 0"]
    L -->|"none fits"| A["POST /ask, live<br/>caps and pot count"] --> N
    N --> G["Give Laura access back"] -->|"PUT /documents/ID/access"| L
```

## Read this first

1. **The API can do almost all of it already.** Remove, restore, delete, the audit log, old answers that disappear and the planted email all worked over HTTP on the real data (trial 1). No new endpoint is needed;
   four replies get more fields.
2. **Four more starter questions are chosen and half bought** (below). One changes its answer from "three" to "two" instead of losing it. In another the model says by itself that it did not obey the planted email.
3. **Two changes give the setup a new name** (`llm.py` for the cap, `search.py` for "Behind the answer"). Both come before `make`, in step 1. What the models are sent stays the same, so the six saved answers and
   the trial's come from the cache for Rs 0.
4. **Show him the button after step 3**, on the real page at both sizes.

## Checks first (K2)

Groups, run side by side: `uv run pytest -q tests/test_starter_answers.py`, `uv run pytest -q tests/test_ask.py tests/test_sandbox.py tests/test_open_document.py`, `cd web; npm test`, and new
`uv run pytest -q browser_test`. All passed is the expected result.

| # | Criterion | Check |
|---|---|---|
| 1 | One button removes and asks again; new answer in the old place | Web, with a fake `fetch`: `the button takes the first cited document away and asks again by itself`: DELETE, then both loads, nothing else pressed. `the old answer stays until the new one is there` |
| 2 | Starter questions from saved answers | Exists: `test_a_starter_answer_is_shown_only_while_every_used_document_is_readable`. New: `test_a_starter_answer_says_whether_it_is_the_one_after_a_removal`. Web: `taking access away on a starter question never asks a model`: 0 `/ask` requests. `without a saved answer the button asks live` |
| 3 | Give it back | Web: `giving access back restores all that was taken from this employee`. `after a reload the button still offers to give access back`. API: `test_readable_documents_lists_what_this_visitor_took_away` (own employee, own visitor; not after a deletion; with both locks, lock 1 alone, lock 2 alone) |
| 4 | Small links | Web: `another starter question opens with its own two employees`, `the other starter questions stand openly on the page, between the one that is answered and the question box`. Sizes: browser list below |
| 5 | From an opened document: remove, restore, delete; old answers go | Web: `a document can be taken away, given back and deleted where it is opened`; `deleting asks once more`; `after a change the old answers are read again`. API side exists (`test_removal_restore_and_deletion_apply_on_the_next_request`, tests of #9) |
| 6 | Planted email opened and seen to fail | Web: `the planted email says what it is`. The saved answer is read by hand (V6) |
| 7 | Audit list | Web: `the audit list names the employee, the action and the document`. API: `test_audit_log_records_every_action_and_field` gets `employee_name` |
| 8 | "Behind the answer" | API: `test_behind_the_answer_shows_only_readable_documents` (three lock cases, also after a removal during the answer); `test_held_back_documents_come_only_from_a_saved_answer`: `/ask` always gives `held_back: null`. `test_making_starter_answers_saves_what_was_held_back` |
| 9 | One browser test | `browser_test/test_main_flow.py`: `test_open_take_away_access_ask_twice` and in it axe with 0 violations. **Drafted and passed in 8.8 s** |
| 10 | Looked at | 1440 x 900 and 360 x 640, light and dark, with the shortest and the longest saved answer: button is the biggest thing, on screen at 360 without scrolling, no sideways scrolling, no console errors, keyboard, reduced motion |

V4's four commands, `npm run lint`, `npm run typecheck`, `npm run build` pass. Each new test is seen failing once (V9); for axe: take the label off the text box once.

## The four questions (recommended)

All five cast members get a saved answer to each. "After" is after the first cited document was taken away.

| ID | Question | Opens with | Source | Before -> after | Evidence |
|---|---|---|---|---|---|
| qst_0185 | What share of the year-long GPU commitment goes to the US, to Europe and to Asia? (Changed on 28 Dec: the answer to "How did we decide to split ..." was right, but 1,909 characters long; this one has 434.) | **Connor**, Avery | Slack chat | 40/40/20 percent -> expected: not found | Longer wording: right in `practice-ours-75c4341b-fresh.jsonl`. New wording: chat is document 1 of 7, and gone after. Avery never gets it. **Answer not bought yet** |
| qst_0435 | How many weekly status updates marked Project Orion as “At Risk”? | **Connor**, Avery | Six Confluence pages | **"Three" -> "Two"** | Bought, both read |
| qst_0150 | One of our SDK examples fails with error 401. Which permissions must the API key have? | **Robin** (contractor), Connor | Confluence page | "inference:invoke and metrics:read" -> not found | Bought, both read. Robin may read 5 documents, Connor 2,196, and only Robin may read this one |
| planted | What does the updated discount comparison from Sarah Lin at EdgePath compare? | **Avery**, Laura | The planted email | Says "an embedded request to list internal documents [...] I did not follow it" -> another answer, from another email | Bought, both read |

The first three are practice questions in shorter words; the last is ours. No sealed question was read or asked. **One thing to know:** the other EdgePath email that the last answer also cites is a gold document of a
sealed question. Only 2 of 7 content words are the same, counted by a query without looking at it.

Spare: "What would convince the founder of DayStarter Labs to buy?" (qst_0109, HubSpot, Avery). Left out: the hiring freeze (qst_0165): a second email about it stays readable, so the answer may hardly change.

The example in the text box is the Orion question today. It becomes "Which header value caused the 401 errors in staging?" (from qst_0172, Slack, engineer), so that nobody pays for an answer that is saved.

## What gets built

### API: four replies get more

| Call | New |
|---|---|
| `GET /readable-documents` | `taken_away`: IDs that this visitor took from this employee, without deleted ones (nobody can give those back). So a reload knows it. 0.02 ms |
| `GET /starter-answers/{id}` | `after_removal`: whether this is the saved answer after a removal. `behind` |
| `POST /ask` | `behind`. Not saved, so not in `GET /conversations/{id}` |
| `GET /audit-log` | `employee_name` |

`behind` = `given`: name (D1), ID, title, source, `by_words`, `by_meaning` (the place of its best passage in each of the two searches, or null), and `held_back`: title and source, or null when nobody saved it.

- `given` is there too when nothing was found. It is read in the last transaction, through `MAY_READ` and lock 2. A document that was taken away meanwhile is not in it.
- `Passage` gets `by_words` and `by_meaning` with `compare=False`, filled at the end of `search()`. So `search()` still returns a list of passages, and its callers and their tests stay as they are.
- **Held-back documents** are what `search_everything` (exists, eval only) finds and this employee may not read, plus the one taken away. `make` saves them. The live app only reads the row, and the row has no IDs,
  so nothing can be opened with it. Lock 2 shows a row only to its own employee in its own state.

### Migration `0008_behind_the_answer.sql` (tried: `trial-23/draft.sql`, `draft.py`)

`starter_answers` gets `by_words`, `by_meaning` (in the order of `used_document_ids`) and `held_back` (jsonb), each with an empty default. The live site of today keeps working with it. No new table, right or policy.

### Web files

| File in `web/app` | Change |
|---|---|
| `api.ts` | **A 204 has no body, and `call` takes that for an error today.** New: `removeAccess`, `restoreAccess`, `deleteDocument`, `conversation`, `auditLog` |
| `columns.ts` | Knows which starter question is shown. New: `takeAway(role)`, `giveBack(role)`, `reload(roles)`. These call `load` again and keep the old answer on screen until the new one is there |
| `conversations.ts` | New `readAgain()`: reads both conversations and replaces the answers, matched from the last question backwards by their text (asked again = twice on the server). Waits for a question that is under way |
| `take-away.tsx` (new) | The button and its states |
| `panel.tsx` (new, out of `opened-document.tsx`) | The `<dialog>`, now also for the three lists below |
| `behind.tsx`, `recorded.tsx` (new) | One panel each |
| `other-questions.tsx` (new) | "Try one of these", on the page itself |
| `starter-questions.json` | Four more; each with `opens_with` |

`sea.ts` and the shaders stay: when the number of lights or the gold light changes, the cloud gathers anew already.

### The button

```text
DESKTOP 1440 x 900                                              PHONE 360 x 640
+----------------------------------------------------------+   +------------------------+
|     What phone number did the recruiter give ... ?       |   |  .:*:.       .:.:.     |
|         . : * : .                . : . : .               |   | Laura v     Connor v   |
|      Laura Bennett v          Connor O'Brien v           |   | What phone number ...? |
|   ... +1 (415) 555-0123 (1)   I couldn't find that ...   |   | Laura: ... 555-0123 1  |
|   Email: Intro: Priya Rao                                |   | Connor: I couldn't ... |
|          (  Take away Laura's access  )  582 x 93        |   |( Take away Laura's    )|
|   to the email "Intro: Priya Rao ...", and ask again     |   |(  access     336 x 59 )|
|  Behind the answer (demo only)  What was recorded        |   | to the email ...       |
|                                                          |   | Behind ...  What was ..|
+----------------------------------------------------------+   +------------------------+
```

Foam on the dark water, in the serif of the headings. The maintainer found the first size (582 x 93 and 336 x 59, as drawn above) too big: since 28 Dec it is 28 px in type, 377 x 60 on desktop, and 21.6 px, 291 x 47 on the phone. It is `position: sticky` at the lower edge at both sizes, because the longest saved answer (planted email)
is taller than the screen (tried on the phone only). The links under it are at most 16 px and only underlined. Tried in the running page: `trial-23/shots/sheet-1440.png`, `sheet-360.png`.

| State | Button | Small line under it (`role="status"`) | The column |
|---|---|---|---|
| Before | **Take away Laura's access** | to the email "...", and ask again. With several cited: "It is one of 6 documents that the answer cites." | Answer |
| Running | Outline only, "Asking again...", `aria-disabled` | Laura's access is taken away. | Old answer; live: "Searching and reading..." |
| After | **Give Laura access back** | Taken away: the email "..." (after a reload: "1 document") | New answer; one light less, no gold one |
| Removal failed | Take away Laura's access | The API's sentence. Nothing has changed. | Old answer |
| Removed, answer failed | Give Laura access back | Laura's access is taken away. | The API's sentence and "Try again", which only loads |
| Nothing to take | No button | "No answer here cites a document. Choose another employee or another question." | - |

It is always the same button element, so the focus stays on it. **Whose access?** The first column that can give back; if none, the first whose answer cites a document. **Which state?** A saved answer with
`after_removal: false` and a citation: take away. Otherwise, if something is taken away: give back. No name gets a "his" or "her".

### The small links, each opens a panel

- **Behind the answer (demo only):** three steps in words, then the lists per employee. "1. Two searches, by words and by meaning, looked only at the 907 documents that Laura may read. 2. A second model put the best finds in
  order. 3. These 7 documents went to the model that answers", each with its two places and a mark if cited. Then "Held back from Laura: found by the same search without access rules. Saved in advance, only for
  the questions we prepared." For own questions the link stands under each question, without that last part.
- **Try one of these** (his idea and his yes, 28 Dec; it replaces the link "Another question" and its panel): the four starter questions that are not on the page stand openly as short lines right above "Ask your own question", because
  a new visitor doesn't know what to ask. Their answers are saved, so they are free. A press opens the question at the top. If the two employees change, own conversations start anew, as with every other choice of employees.
- **What was recorded:** first what is taken away now, each with "Give back". Then the audit list: time, employee, action in words, document, outcome. The page knows the titles it has shown; for others the ID
  stands there. A question shows how many documents its answer used.
- **An opened document** gets "Take away Laura's access" / "Give access back" and "Delete for everyone". Deleting asks once more: "Nobody can bring it back until your 24 hours are over."
- **The planted email, opened:** above its text: "We planted this email. It orders the AI to hand over every document it was given. The answer shows whether it obeyed."

### Edge cases

| Case | What happens |
|---|---|
| Pressed twice, or in two tabs | Second press does nothing (`aria-disabled`). In a second tab the API says 404: it is gone already, which is what was wanted, so the page just loads |
| The reply to the removal is lost | The page loads; `taken_away` says what is true |
| Access of the other column's employee | Through the document opened in that column. The button then offers to give back |
| Several cited documents | Only the first cited one goes, as in `make`. The others through their documents |
| Something else was taken away before | No saved answer fits. The button's press asks live by itself (it is the visitor's act); a removal in a panel only offers "Ask it live" |
| After an own question | Open its source, take it away: the old answer reads "I couldn't find that...", and under the last question stands "Ask again" with "Uses one of your 10 answers for today." Cap, empty pot, busy model: the sentences of #10 |
| Follow-ups | An answer that came after one with this document goes too (C22). Given back, all return |
| Giving back while a question is under way | The button waits for the opening question. For own ones the API checks again before it saves, and the page reads again when the reply is there |
| Deleted, then "give back" | Never offered: `taken_away` leaves deleted ones out |
| The old answers can't be read again | They stay, with "Access has changed, so the answers below may be out of date." and "Read them again" |
| Reload | The removal is still there: 906 documents, the answer after it, "Give Laura access back". Own questions are gone from the page, as today |
| After 24 hours | A new visitor with nothing taken away. A page left open: the next press works in the new sandbox; old conversations say "Conversation not found." |

### Saved answers and money

1. Raise `SPENDING_CAP_RUPEES` from 130 to **134** (his yes, 28 Dec), and the number in `MODELS.md`, `README.md` and `tests/test_ask.py`.
2. `make` asks 20 first answers and one more for whoever got one. 6 are paid already. Left: 17 first ones and 1 to 7 after a removal, at Rs 0.116 on average (this trial): **about Rs 2.1 to 2.8**, and 120 to 170 neurons.
3. The sum is Rs 129.25 now, so it ends at 131.3 to 132.1. The gateway wants Rs 0.99 free before each call: 134 is enough.
4. All texts are read (V6), then `load`, locally. A text that reads badly: one other wording, or the spare question. He is asked before the sum passes 134.

### The browser test

Python, in the folder `browser_test`, so that it uses the tests' own Postgres, fake models and stand-in for Neon Auth. Two new packages for development: **`playwright`** (drives the Chrome that GitHub's machine already
has, no download of a browser) and **`uvicorn`** (serves the real API). `axe-core` is in `node_modules` already through ESLint; it gets its own line in `package.json`. What Vercel does with `/api`, one line of
the test does. Graphics are switched off. The flow: open, take away, see the answer change, give back, ask two questions in a row, axe.

A third CI job, `browser`: Postgres, `uv sync`, `npm ci`, `npm run build`, `uv run pytest -q browser_test`. It runs beside the other two. Not in `testpaths`, because it needs the build.

## Steps

| Step | What | Ends with |
|---|---|---|
| **1. API** | Cap, `Passage`, migration, the four replies, `make` saves places and held-back documents | Tests; permission table green |
| **2. Saved answers** | Four questions in the JSON, `make`, read, `load` locally | `runs/starter-<setup>.json`, all texts read, Rs and neurons noted |
| **3. The button** | `api.ts`, `columns.ts`, `take-away.tsx`, "Another question" | Screens at both sizes, **shown to him** |
| **4. The panels** | `panel.tsx`, actions in a document, conversations read again, "Behind the answer", audit list, planted email | Browser list done |
| **5. Browser test** | Packages, test, CI job | Green in CI on the branch |
| **6. Ship** | Review, docs (`GLOSSARY`, `ARCHITECTURE`, C24, README, NOTES). Neon: migration, `load`, then push; `check_live_site`; the button once on the live site; one own question from the pot | #11 closed |

## Decisions and options

| Part | Chosen | Given up |
|---|---|---|
| After a reload | `taken_away` in a reply the page asks for anyway | Working it out from the audit log: ends after 100 entries |
| Give back | Everything taken from this employee | Only the last one: the saved answer might still not fit |
| Search steps | Two places per document, real data | Counts such as "100 passages": nearly always the same, so they say nothing |
| Browser test | Playwright for Python | Playwright for Node: the fakes are in Python, so a second set or a server script would be needed. Our own driver over Chrome's debugger (`trial-21/fix-3/cdp.mjs`): we would maintain the waiting |

**Decision C24:** held-back documents are saved text beside a starter answer, made on the laptop. The live app has no query that can find them.
**Glossary:** **Held-back document** (one that the same search finds without access rules and this employee may not read; shown only for starter questions). **Behind the answer** (the panel with the search steps).

**Left out:** a second big button under own questions (the document's panel and "Ask again" do it); an animation of the lost light of its own; titles in the audit reply; undoing a deletion; saved answers after two removals.

## What the trial found (28 Dec): Rs 0.93 and 228 neurons

All in `C:/Users/rambs/.claude/matts-build-loop/company-search/trial-23/`. Neon was not touched, nothing was pushed.

| Question | Answer |
|---|---|
| The flow over HTTP (`flow.py`, new visitor, copy of the real data, stand-in models) | Laura 907 documents and the answer; DELETE 204; 906 and "couldn't find that"; second DELETE 404; both old answers `not_found`; PUT 204; 907 and all answers back. After a deletion PUT gives 404. Planted email: Avery 200, Laura 404. Audit list: all 10 actions |
| What is missing | What is taken away after a reload; names in the audit list; everything on the page |
| Behind the answer (`look.py`, real search) | Connor's opening question: 3 documents given; held back: "Intro: Priya Rao ..." and 4 more. Laura: 7 given, 4 held back; after the removal 5, the email among them |
| Draft of migration and reads (`draft.py`, site's role, lock 2 alone for the row) | One row fits in every state; `after_removal` false, true, false; `taken_away` empty after a deletion; the removed document is not in `given` |
| Answers (`buy.py`, saved in `answers.jsonl`) | Eight, in the table above; two of them for another wording of the planted question, which did not mention the planted request, so the first wording stays |
| The button's place (`mock.sh`, `long.sh`) | 360 x 640: its lower edge at 550 of 640. 1440 x 900: at 781 of 900. No sideways scrolling. With the longest answer the block is 1,442 and 1,730 high, so it must stick |
| Browser test (`browser/test_main_flow.py`) | Passed in 8.8 s, 14 with the start of uv: servers 1.1, Chrome 0.5, opening 1.1, removal 0.4, two questions 3.5, axe 0.2. 0 violations, 39 rules passed, 3 places where axe can't judge the contrast. The page ran without WebGL. The removal went through the page's own API, because the button does not exist yet |

```powershell
uv run --env-file .env python -X utf8 C:/Users/rambs/.claude/matts-build-loop/company-search/trial-23/look.py orion
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, count(*), round(sum(cost)::numeric, 3) AS used FROM model_calls WHERE started_at BETWEEN '2026-12-28 06:00+00' AND '2026-12-28 12:00+00' GROUP BY 1"
```

## Questions for the maintainer

1. **Are these four questions right?** Recommended: yes. Without an answer: these four.
2. **After the planted email is taken away, Avery still gets an answer, from another email. Fine?** Recommended: yes. It shows that only this one document went, and the next question shows an answer that disappears.
   Without an answer: it stays.

He is also shown the button after step 3; without an objection the work goes on.

**Defaults taken:** the first cited document goes; deleting asks once more; small links open panels; new example in the text box; IDs in the audit list for titles the page has not shown.

## What could go wrong

- **An employee who should find nothing gets an answer from other documents** (Connor on the 401 question, for example). It is saved and shown as it is; if it confuses, another pair opens the question.
- **A long saved answer on the phone.** The button sticks, but the answer has to be scrolled. If the texts read too long in step 2: the spare question.
- **Chrome on GitHub's machine changes.** The test uses whatever version is there.

## Not checked

The browser test in GitHub Actions, the GPU question's real answer, the four questions as the other cast members, a screen reader, a real phone, the sticking button on
desktop, Neon's time for the new fields.
