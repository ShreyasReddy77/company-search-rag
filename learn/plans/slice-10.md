# Slice 10 - Main screen: one question already answered for two employees (#10)

**What:** the site opens as **Waterline**: the name stands in painted water, scrolling dives into calm dark water, and there one question is already answered for two employees side by side.
Below it the visitor types their own question. **Why:** a visitor sees the point in seconds, without a sign-up and without a model call.

```mermaid
flowchart LR
    V["Page opens"] --> C["GET /cast, alone<br/>brings the one visitor cookie"] --> S1["Sign in as Laura"] & S2["Sign in as Connor"]
    S1 --> A1["Saved answer + number of readable documents"]
    S2 --> A2["Saved answer + number of readable documents"]
    A1 & A2 --> L["Lights and answers on screen: no model"]
    Q["Own question"] --> B1["POST /ask with Laura's token"] & B2["POST /ask with Connor's token"]
```

## Read this first

1. **The two people of the sample can't be used.** Marissa Cole and Yuki Sato are in the directory, but not in the cast, and SPEC.md lets visitors sign in only as the cast. The same question works with
   **Laura Bennett** (CFO, on that email) and **Connor O'Brien** (engineer, not on it). Bought and read in the trial: right for Laura, "couldn't find that" for Connor (question 1).
2. **The sample runs in Next.js under our real content security policy**, with no change to `proxy.ts`, no new package and no outside address. It is plain WebGL 2, no three.js.
3. **Stop after step 1.** He approves the first real screen on desktop and phone before any other UI is built.

## Checks first (K2)

Groups: `uv run pytest -q tests/test_starter_answers.py` (new, API on a real Postgres with the fake models) and `cd web; npm test` (new: `node --import ./test/tsx.mjs --test`, no package). Both: all passed.
In a browser: `agent-browser` against `next build` + `next start`, never `next dev`, whose policy is looser.

| # | Criterion | Check |
|---|---|---|
| 1 | Design grill written down; first screen approved | The result is `docs/DESIGN-REFS.md` (his picks of 23 Dec) and this plan. Step 1 ends with his "yes" to the screens, noted in `PROGRESS.md` |
| 2 | Opens on one answered question, no sign-up, no model | `test_a_starter_question_is_answered_without_a_model`: the fakes got 0 requests, `answer_counts` and `model_calls` stay empty |
| 3 | Saved per question, employee, readable sources | `test_a_starter_answer_is_shown_only_while_every_used_document_is_readable`: base; after the one removal the other saved answer; back after a restore; after any other removal 404. With both locks, lock 1 alone, lock 2 alone. `test_starter_answers_work_when_the_cap_is_reached_the_pot_is_empty_or_a_model_is_down` (three cases). `test_making_starter_answers_asks_once_per_employee_and_state`, `test_loading_replaces_the_starter_answers`. Web: `without a saved answer the question can be asked live` |
| 4 | Own question below; follow-ups; choose the two | Web, with a fake `fetch`: `a follow-up goes to each employee's own conversation`; `choosing another employee starts a new conversation for both`. Server side: the tests of #9 stay green |
| 5 | Own request, own token; one cookie | Web: `each column asks with its own employee's token` (no name or role in the body); `nothing is asked before the first reply has brought the visitor cookie`: `/cast` is held back, 0 other requests are out. API: `test_two_first_requests_after_the_cast_are_one_visitor` |
| 6 | Citations | Web: `a citation opens its document`, also `[D1, D3]` |
| 7 | Scores hidden | Web: `there is no place for scores without a report`: the page's HTML has no scores heading and no number |
| 8 | Usage notice | Web: `the usage notice stands under the question box`: all its parts |
| 9 | All states clear | Web: `every state has its own words`: loading, empty, no reply, stopped, cap, pot. `ask again is offered only when it can help`: `Retry-After` of 10 yes, of 40,000 (cap) no, none (pot) no, no reply at all yes |
| 10 | Policy blocks outside images | Exists (`default-src 'self'`). In the browser, with a real address: `new Image().src = "https://www.python.org/favicon.ico"` gives a policy error in the console. `check_live_site` checks the header |
| 11 | Keyboard, reduced motion, sizes, light and dark | Browser list below, screenshots in the trial folder |
| - | Note: plain text | Web: `an answer is shown as plain text`: `<iframe>`, an unclosed `<img onerror` and an address come out as text. ESLint `react/no-danger` = error. **Already seen passing in the trial** |
| - | Note: [D2] is the second document | Web: `D2 opens the second document`: citations are matched by `name`, never by their place in the list. The API side is tested since #9 |

**In the browser**, at 1440 x 900 and 360 x 640, light and dark: Tab reaches everything in reading order with a visible ring; Enter sends; Escape closes a document and the focus goes back; no sideways scrolling; no
console errors; reduced motion shows two still pictures; without WebGL (init script `trial-21/nogl.js`) all text is there; text over the brightest water has a contrast of at least 4.5.

V4's four commands, `npm run lint`, `npm run typecheck` and `npm run build` pass. Each new test is seen failing once (V9). The generated table of endpoints and employees (P7) gets both new endpoints.

## What gets built

### Two endpoints, signed in, `private, no-store`

| Call | Reply |
|---|---|
| `GET /starter-answers/{question_id}` | `{question, outcome, text, citations}`, the same shape as an answer. `404 "There is no saved answer for this now."` when no saved one fits what this employee may read now, and for an unknown ID |
| `GET /readable-documents` | `{"count": 907}`: what this employee may read in this sandbox. It draws the lights. 23 ms on the laptop |

`POST /ask` stays as it is. No audit entry for a starter answer: nobody asked, and each page view would add two.

**When no saved answer fits** (the visitor took away another document), the column says so and offers **"Ask it live"**. Opening the page never buys an answer by itself: with a table left empty by mistake,
every page view would use up the pot. In #11 the press on "take away access" is the visitor's own act, so there it runs by itself.

### Migration `0007_starter_answers.sql` (tried: `trial-21/draft.sql`, `test_draft.py`, 3 passed)

`starter_answers`: question ID, employee, `removed_document_ids` (empty, or the one that was taken away), question, text (`NULL` = nothing found), `used_document_ids`, `cited_numbers`. The primary key is the first three.
The site's role may only read it.

**A row fits when every used document is readable and every removed one is not.** "Used" is C22's word: all that the model was given, cited or not. That sentence is the whole rule, and it stands twice:

- **Lock 1:** in the query, through `MAY_READ` (`_all_readable` of `conversations.py`, made public).
- **Lock 2:** a policy on the table: own employee, and Postgres itself finds the used documents readable and the removed ones not. The table joins `require_lock_2` and `PROTECTED_TABLES` in `conftest.py`
  (without it the test with lock 1 alone fails, seen in the trial).

At most one row fits, because the document that was removed is a used one of the first row.

### From the model to Neon

1. `web/app/starter-questions.json` is the one place of the opening question: ID, text, the two employees it opens with. The page has the question at once; #11 adds more here.
2. `python -m company_search.starter_answers make` (laptop, eval's gateway, `asking_as` as in the eval, both locks on): asks as each of the five cast members; whoever got an answer is asked again with its first cited document
   taken away. Saves `runs/starter-<setup>.json`, never over an existing file. All five, so that every choice of two employees opens without a model.
3. He or Claude reads all texts (V6).
4. `... starter_answers load` with the owner's address: puts the file of the **current** setup into the table, all or nothing. No such file: it stops and says so. For Neon through `neon.py`, which gets an option.
5. Order: migration, load, then push. When the setup is frozen (#8): make and load again. Unchanged requests come from the cache for Rs 0.

`access.py` is one of the files behind the setup's hash. So `require_lock_2` changes **before** `make`, or the file gets an old name.

### The page

| File in `web/app` | What it hides |
|---|---|
| `sea.ts`, `shaders.ts` | The water, the word in it and the lights. `startSea(parts)` gives `show`, `still`, `stop`, or null without WebGL. Shaders are the sample's, word for word, as strings |
| `fonts.ts`, two `.woff2`, two licence files | Marcellus and Albert Sans, served from our own address (46 KB). Both under the SIL Open Font License, so the licence text goes beside them |
| `api.ts` | Calls. New: `asEmployee(role)`: waits for the one first `/cast`, keeps the token in memory, signs in once more after a 401 (a token can have only 5 minutes left) and repeats the call. `ApiError.canAskAgain`. `role` becomes a closed set |
| `home.tsx` | Who the two employees are; puts the parts together |
| `opening.tsx`, `own-question.tsx` | The answered question; the box, the conversation and its states |
| `answer-text.tsx`, `opened-document.tsx` | Answer as text with citation buttons; a document in the browser's own `<dialog>` |
| `globals.css`, `layout.tsx`, `page.tsx`, `icon.svg` | Colours as tokens, the name, the missing tab icon |

`demo.tsx` and `column.tsx` go. With them the forms for an email and password and for a document ID leave the screen; both ways in stay in the API and its tests.

**Colours (F1), from the sample:** sky `#eef4f0`, ink `#164b5e`, word `#1d7f98`, foam `#f1f7f2`, soft foam `#bcd9dc`, deep `#07303f`, panel `#0b3f51`, edge `#6fa9b5`, lamp `#f6dfa6`. The shaders keep their own.

**The visitor cookie.** Two first requests at the same moment get two visitors. Smallest fix: one shared promise in `api.ts`, "the first reply is here", that every other call waits for. The page did this by luck of its
layout; now it is in the one place all calls go through, with a test. Not covered: a page left open for over 24 hours. Then the sandbox is over anyway, and "Conversation not found." offers a new conversation.

### Top to bottom

```text
DESKTOP 1440 x 900                                                    PHONE 360 x 640
+--------------------------------------------------------------+     +----------------------+
| Ask a company's email, chat and        See it happen         |     | Ask a company's ...  |
| documents anything. Every person ...   Still the water       |     | See it   Still water |
|                                          (pale sky)          |     |                      |
|          W a t e r l i n e                                   |     |   Waterline          |
| ~~~~~~~~~~~~ painted moving water ~~~~~~~~~~~~~~~~~~~~~~~~~~ |     | ~~~~~~~~~~~~~~~~~~~~ |
+------------------------- scroll = dive ----------------------+     +----------------------+
|   What phone number did the recruiter give for the           |     | What phone number .. |
|   frontend candidate, in case she was running late?          |     |  .:*:.      .:.:.    |
|        . : * : .                      . : . : .              |     | [Laura v]  [Connor v]|
|     [ Laura Bennett v ]            [ Connor O'Brien v ]      |     | CFO, 907   Eng 2,196 |
|  CFO, may read 907 documents    Engineer, may read 2,196     |     | Laura: ... 555-0123 1|
|  ... +1 (415) 555-0123 (1)      I couldn't find that in      |     |  Email: Intro: Priya |
|  Email: Intro: Priya Rao ...    what you can read.           |     | Connor: I couldn't . |
|              (place of #11's button; empty in #10)           |     | (#11's button)       |
+--------------------------------------------------------------+     +----------------------+
|                 Ask your own question                        |     | Ask your own question|
|  [ typed question, 500 characters ................ ]         |     | [..................] |
|  ( Ask both )   New conversation                             |     | (Ask both) New conv. |
|  Usage notice                                                |     | Usage notice         |
|  Question 1                                                  |     | Question 1           |
|  Laura: answer, sources   | Connor: answer, sources          |     | Laura ...            |
|  Question 2 (follow-up) ...                                  |     | Connor ...           |
+--------------------------------------------------------------+     +----------------------+
|  (scores: nothing at all until #12 brings the report)        |
```

On the phone the two heads stand side by side and the answers below each other. In the trial, with everything stacked, Connor was under the edge of the screen, and his "couldn't find that" is half of the point.

- **Choosing employees:** the name is a normal `<select>`; whoever is in the other column can't be picked. It applies to the opening and to the box, and starts a new conversation for both.
- **Sources:** `[D1]` becomes a small round 1 in the text, and under the answer stand tool and title. Both open the document. A `[D1]` without a citation stays text.
- **Own question:** Enter sends, Shift + Enter makes a new line. Each column has its own conversation. "New conversation" empties both. While one column waits, "Ask both" is off.
- **Usage notice:** "Answers are written by AI. Enter nothing personal or unlawful, and don't use the answers for decisions about people." (Until 30 Dec it also said how long aicredits.in keeps questions; that stands in the README now.)

| State | On screen |
|---|---|
| Opening loads | Question and names stand there; the lights gather when the numbers come; "Loading..." where the answer will be. The dive hides most of it |
| Opening fails | The API's sentence and "Try again" |
| No saved answer fits | "There is no saved answer for this now." and "Ask it live" |
| Box, nothing asked | An example in the box; no empty columns |
| Column waits | "Searching and reading. Usually under 10 seconds, stopped after 20." (measured on the live site: 20 of 20 under 10) |
| Stopped, model or database busy, no network | The API's sentence and "Ask again", only for that column |
| Cap or Cloudflare's day used up | The API's sentence, no button, and "The question at the top still works." |
| Pot empty | The same, with the pot's sentence |
| Too long, empty | The box stops at 500; "Ask both" is off while it is empty |

### How it stays easy on the eyes

- **Text only on calm places:** ink on sky 8.6 to 1, foam on the dark water 7.2. **One place failed in the trial:** on the phone the light beam runs behind the text (`#2a7888`), where the soft foam has only about 3.4. There the beam must end at the lamps.
- **Light and dark look the same**, because he picked the white sky as the only one, and one dive goes from light to dark. Form parts and scroll bar use the dark style.
- **"Still the water"** stops the movement; the dive goes on, because the visitor's own scrolling makes it.
- **Reduced motion:** no dive at all. The page draws two still pictures, bright water and dark water with the lights, and scrolls like any page. Tried, works.
- **No WebGL 2, or only a slow stand-in for a graphics chip:** the word in one colour on the sky, the rest on plain dark water. Tried. CI's browser test in #11 will get this one, so it needs no graphics.
- **Slow device:** more than 30 slow pictures in a row draw a quarter fewer pixels each way, again down to about 0.4. Tried on a 2560 x 1440 window: one step, then 57 to 65 a second.

## Three steps

| Step | What | Ends with |
|---|---|---|
| **1. The first real screen** | Migration, two endpoints, `starter_answers` make and load on the laptop, `sea.ts`, fonts, `api.ts`, sky, dive and answered question with its choice of employees; loading and error. The old page goes | **STOP.** Screenshots and a short film at both sizes, on the real page with real saved answers. He says yes, or says what to change |
| **2. Asking** | Box, follow-ups, new conversation, all states, opened document, notice, no scores | Browser list done at both sizes |
| **3. Ship** | Review, SPEC.md and docs, `check_live_site` reads the saved answers as all five; migration and load on Neon, push, one real question on the live site | #10 closed |

To look at it: `trial-20/walk.py` already starts the real API with stand-ins for Neon Auth and the models; the page needs a small forwarder of `/api` in front of `next start`. Both stay outside the repo.
Start from `trial-21/site/app`: it is this screen in rough form, not clean code (its numbers are typed in, and it has no API).

## Decisions and options

| Part | Chosen | Given up |
|---|---|---|
| Drawing | The sample's own WebGL 2 | three.js: a new package for one triangle and some points |
| Saved answers | A table with both locks | A file sent with the page: it would show an answer after its document was taken away |
| Where live asking starts | A button | By itself on opening: the risk above |
| Web tests | Node's own test runner and TypeScript, both here already (12 lines, tried) | vitest or jsdom: packages. The full browser test is #11's |
| Pictures in the page | `drawImage` into a second canvas | A saved photo of the water: another file per screen size |

**Decision C23** (for `learn/DECISIONS.md`): a starter answer is a saved answer plus the state it belongs to, and Postgres decides again whether that state is the visitor's.

**Glossary:** **Starter question** (a question whose answers were saved in advance; the page opens on one). **Starter answer** (its saved answer for one employee in one state: before or after one removal; free, and shown only
while every used document is readable). **Light** (one document that an employee may read now, on the main screen; the gold one is cited in the answer). **Dive** (scrolling from the sky to the dark water).
**Waterline** (the site's name; repo and package stay Company Search). **Column** (one employee's side of the page, with its own token and conversation).

## SPEC.md: changed lines (his yes, 25 Dec)

| Line | Now | Proposed |
|---|---|---|
| 21 | "Company Search answers a question using only ..." | "Company Search (the site is called **Waterline**) answers a question using only ..." |
| 249 | "otherwise the question runs live." | "otherwise the question can be asked live, with one press. Opening the page never calls a model." |
| 267-268 | "..., starter questions, published report." | "..., starter answers, the number of readable documents, published report." |
| 386 | "Pages: home, document, results and method." | "Pages: home, results and method. A document opens in a panel on the home page." |
| 393-395 | "Style follows the agreed direction in the design references: calm gradient, text-character art ... nothing visual is settled before it." | "Style follows `docs/DESIGN-REFS.md`: the name stands in painted, slowly moving water under a pale off-white sky, and scrolling dives into calm dark water, where the question is answered for the two employees. One light is one document that the employee may read now; the gold one holds the answer. When access is taken away, its light goes out. The look is the same in light and dark mode. "Still the water" stops the movement; with reduced motion there are two still pictures and no dive." |

Issue #1 gets the same lines after his yes. Texts to rename: page title, heading, README's first line and "The page". Repo, package and `CLAUDE.md` keep their name.

## What the trial found (25 Dec): Rs 0.395 and 43 neurons

All in `C:/Users/rambs/.claude/matts-build-loop/company-search/trial-21/`, pictures in `shots/`. Chrome 157, laptop with a built-in AMD graphics chip.

| Question | Answer |
|---|---|
| The sample itself (`shot.sh`, `fps.js`) | 82 KB in one file, WebGL 2, no console errors. 1440 x 900: 63 to 93 pictures a second. The question is answered at the end of the dive; 360 x 640 needs a short scroll to the button |
| Under our policy, `next build` + `next start -p 3110` | Works. The header is `proxy.ts` unchanged; 0 console errors, 0 policy errors. The page may not carry `style="..."` in its HTML, so moving styles are set by script |
| Frames there | 1440 x 900: 85 to 98 (one run on the sky had a single long stop at the start: 32). 360 x 640 at three times the pixels: 62 to 78, 19 of 20 pictures within 33 to 40 ms. **A real phone was not tried** |
| Size | All scripts 182 KB compressed (Next.js and React are most of it), fonts 46 KB |
| Two traps | The dive needs an empty block after the stuck part, `padding` does nothing. The browser's letter mask must use the font name that Next.js makes up |
| Who may be shown? (SQL on `questions`, `document_readers`) | Of the practice questions, 28 have a cast member who may read all gold documents and one who may read none. qst_0284: only Finance. No sealed question is used (M1) |
| Saved answers | `runs/` has qst_0284 only as Marissa and Yuki, under setup `75c4341b`; the code is `fedddb9d` since #9. None for a cast member. So they must be made |
| Search for the five (`starter.py look`) | Laura: the email is document 1 of 6. After taking it away: gone, 8 others. The other four never get it |
| Answers (`starter.py buy`, current setup, saved in `starter-answers.json`) | Laura: "Hannah Patel provided the phone number +1 (415) 555-0123 for Priya Rao [D1]. ..." (right). Laura without the email: "couldn't find that". Connor: the same |
| Two visitors (`test_first_visit.py`, tests' own app) | Two first requests at once: **2** visitors. With one request before them: **1** |
| Plain text (`site/screen.test.tsx`) | Passed: 1.7 s with Node's own runner |

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, count(*), round(sum(cost)::numeric, 3) AS used FROM model_calls WHERE started_at BETWEEN '2026-12-25 11:30+00' AND '2026-12-25 13:30+00' GROUP BY 1"
```

## Money and neurons

| For | Rs | Neurons |
|---|---|---|
| Spent by this trial | 0.40 | 43 |
| Six starter answers with the sample's shorter wording (five employees, Laura twice), at most 0.15 each | about 0.85 | about 45 |
| One spare round if a text reads badly | about 0.85 | about 45 |
| One question as both on the live site, from the pot | about 0.30 | about 15 |

The eval's sum is 127.13 of the code's 130, so it ends at about 128 to 129: **no higher cap for #10**. #11's other starter questions will need one (four more questions are about 24 answers, Rs 3.5).

## Questions for the maintainer (answered 25 Dec: yes to both; first screen shown, no change asked)

1. **The sample showed Marissa and Yuki. Visitors can't sign in as them. May the page open with Laura Bennett (finance chief) and Connor O'Brien (engineer)?** Same question, same email, same answer. Recommended: yes.
2. **May the lines of SPEC.md above change?** Recommended: yes. The old ones still ask for the character picture he refused.

He is also shown the first screen after step 1; that is a yes or no by eye, not a question now.

**Defaults taken:** the sample's shorter wording of the question (if its answers read worse, the benchmark's); all five employees saved; "Ask it live" as a button; documents open in a panel; no password form on the screen; same look in light and dark;
two still pictures with reduced motion; the wait text; no audit entry for starter answers; the limit of 30 sign-ins per network stays.

## What could go wrong

- **A slow phone.** Only a window of a phone's size was tried. The page then draws fewer pixels, but the first real test is his own phone at the stop after step 1.
- **Many visitors behind one address.** Opening the page signs in twice, so the 16th opening within 10 minutes from one office gets "Too many requests from your network." Raise the limit if it happens.
- **The first visitor after a pause** waits for the database and perhaps Neon Auth. The question and the water are there meanwhile. Not timed yet: step 3 does.
- **Neon Auth down for long:** no token, so no saved answer either. Saved answers need no model, but they need a sign-in.
- **A longer saved answer than the sample's.** Real ones have three sentences, the sample one. The phone layout above is not tried yet; step 1 shows it.

## Not checked

A real phone, Safari and Firefox, a screen reader, the live site, Neon's time for the two new calls, the shorter wording of the question, and a film of the whole page for him.

## Step 1, as built (25 Dec)

- **On the phone** the two employees with their lights come first, then the question, then both answers. The plan had the question on top; there the light would run behind it.
- **The shaders** are the sample's with four changes: the light ends at the lamps, it is weaker behind the question, the gold light covers the water instead of adding to it (it was white), and the coral
  and green patches no longer begin along a straight line.
- **The lights** of a column gather anew when its employee changes.
- **An opened document** is in a panel already, because the sources under the answer need it. "Ask it live" works too.
- **`_setup_hash`** became `setup_hash`, and `asking_as` gives each question a new sandbox (C23).
- **The shorter wording stays.** Its first round read badly, because of a removal that the trial had left in the local database, not because of the wording.

## Step 2, as built (25 Dec)

- **`conversations.ts`** (not in the plan's table) holds who the two employees are and what they were asked. Because it is one place, another choice can't keep an old conversation. **`reply.tsx`** shows
  one reply in all its states, for the opening question and for own ones.
- **"Ask again" stands only under the last question.** Asked again after a later one, it would land behind that one in the conversation.
- **"The question at the top still works."** stands there only while that employee's saved answer is really on the page. It also follows "Please ask in other words.": the API sends that and "the pot is empty"
  alike, a 503 without `Retry-After`.
- **"Conversation not found."** has the button "New conversation" in its column.
- **A call without any reply ends after 40 seconds** as "The site can't be reached."; before, a lost connection could have left "Ask both" off for minutes.
- **Added on the screen:** "It is asked as Laura Bennett and as Connor O'Brien." above the box, because on a phone the names are out of sight there; "Ask a follow-up" under the last answer, which leads back to the
  box; "500 characters at most." when the box is full.
- **The example in the box** is practice question qst_0435: Connor may read its documents and Laura may not, the other way round from the opening question.
- **Reduced motion:** the picture of the deep water fades out at its lower edge, because the box follows on plain dark water.
- **Not in a test:** new browsers return a promise from `scrollIntoView`, and an effect that passed it on to React broke the whole page at the second question. Only the browser showed it. #11's browser test
  should ask two questions in a row.

## Review round 1, as fixed (27 Dec)

- **The water held the page for 5 to 19 seconds** in a browser that had never drawn it: `getAttribLocation` waits until Direct3D has made the program. Now the page asks each picture whether it is done
  (`KHR_parallel_shader_compile`), stays plain and usable until then, and stays plain for good when the program can't be made. The longest stop is now 0.1 to 0.25
  seconds (measured again on 27 Dec, `NOTES.md`).
- **When the water comes late**, the dive makes the page longer. Who has scrolled by then stays at the same text.
- **`columns.ts`** (new, moved out of `home.tsx`) holds what the page knows about each employee for the opening question, and loads each one once.
- **"Ask again"** also after an error of the API itself and after too many sign-ins, which end within 10 minutes.
- **"The next question was asked without this one."** stands under a question that got no answer once another one was asked. The conversation itself goes on; if it was the first question, the next one begins it.
- **An opened document that is gone** has no "Try again".

## Review round 2, as fixed (27 Dec)

- **The address with `#question`** showed only water when the water was there at once: the browser scrolls to where the question was on the plain page. Now the page goes on from there to its new place. The same
  holds for "See it happen", pressed while the water comes.
- **Fewer pixels on a slow device** are set before a picture is drawn; after it, that picture was black. 0.42 is now the lowest, as the plan has it; it was 0.32.
- **When the graphics are taken away**, or the still pictures come late, the visitor stays at the same text, as with the late water. Still pictures are no longer drawn at every scroll.
- **"You have used your 10 answers for today. A question to both employees uses two."** The old words spoke of 10 questions; the limit itself is the same.
- **"The next question was asked without this one."** stands there only when the API itself refused the question and the next one has an answer. After a lost reply nobody knows.
- **"Too many requests from your network. Try again in 10 minutes."** instead of "Too many sign-ins": the page signs in by itself.
- **After "Try again", "Ask again" and "Ask it live"** the focus stays in the column. "Try again" loads both columns when both failed.

## Review round 3, as fixed (27 Dec)

- **"See it happen", pressed while the water comes:** a turn of the wheel at that moment left the visitor in water without the question. Now the page goes to the question at once when the water comes within a
  second of the press, or of opening the address with `#question`, and never moves on its own after that.
- **The focus goes to what is around a button only when that button is pressed.** So an opened document starts at "Close" again, and a click on an answer does not scroll the page. With the keyboard one
  sees where the focus is.
- **"The database is busy or not working."** without "Please try again.", because the button under it says so.
- **"Redwood Inference and its people are made up."** stands under the two answers (his yes, 27 Dec).
