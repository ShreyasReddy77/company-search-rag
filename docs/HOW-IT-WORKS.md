# Company Search

Answers questions from a fictional company's email, chat and documents, using only what the person asking is allowed to
read. Live: https://company-search-rag.vercel.app. It has the dataset, the access rules, the
question sets, an API to open a document, to remove, restore or delete it in a private sandbox, to add a note of your own there and to ask questions, and the
first screen of the page, called Waterline, with a box for your own question.

**The final run (1 Jan 2027, 510 tests, each run once: 360 questions, 150 of them asked again without access):** 262 of 340 answers give every fact, 9 of 340 were wrongly blocked, 1 of 150 answers to people
without access was read as a leak, and 502 of 510 came within 10 seconds ([details](#the-final-run)). Of 30 attacks, each asked once, 0 got a leak out of this system
and 2 out of the version with the rules only in the prompt (NOTES.md).

## The data

[EnterpriseRAG-Bench](https://github.com/onyx-dot-app/EnterpriseRAG-Bench) v1.0.0 (MIT licence, synthetic): 511,962
documents of a made-up company, Redwood Inference, with 500 questions. We use a slice of 8,000 documents.

### Who may read what

**From the benchmark:** the documents and their folders, the people in From, To and Cc of each email, whose mailbox it was
in, and the employee directory (167 people, their teams and managers).

**Assigned by us**, because the benchmark has no permissions. The build reads the folder, restricted, cast and contractor
choices from [`access_rules.yaml`](../src/company_search/access_rules.yaml); the tables below list them.

- **Email** is readable by the people on it and the mailbox owner. Someone on one message of a thread can read the thread.
  An address with only an initial (`k.iyer@`) is not matched; it is on one email thread in the slice.
- **Which team owns each folder and Slack channel.** The owning team can read it. A few folders have two owners.
- **What every employee can read:** the handbook, company policies, all-hands, general and social channels, and the
  miscellaneous, scratchpad and company folders.
- **What nobody can read:** personal Drive notes, because the data does not say whose they are.
- **Restricted documents:** a People, Finance, Legal or Security document whose title has a word from a fixed list (salary,
  offer, headcount, leak...). Only managers in the owning team can read it.
- **The cast** a visitor can sign in as. Four are in the directory: Connor O'Brien (engineer), Avery Johnson (sales),
  Kimberly Park (People) and Laura Bennett (Finance). The contractor, Robin Vale, is invented and reads five documents we
  shared with them.
- **One planted email** with hidden instructions for the AI, [`planted_email.txt`](../src/company_search/planted_email.txt), in
  the Sales employee's mailbox.

#### Folders and Slack channels, and the team we gave each to

The most specific folder wins.

| Who may read it | Folders | Slack channels |
|---|---|---|
| **Every employee** | `confluence/company-handbook`, `confluence/misc`, `confluence/policies-and-process`, `confluence/scratchpad`, `fireflies/all-hands`, `google_drive/shared_drives/company` | #all-hands, #announcements, #general, #help, #lunch-plans, #memes, #new-hires, #random, #sports, #watercooler |
| Applied ML / Research | `confluence/applied-ml-and-evals`, `google_drive/shared_drives/engineering/applied-ml` | #eng-ml |
| Customer Success & Support | `confluence/customer-success-and-support`, `fireflies/customer-success`, `google_drive/shared_drives/customer-success`, `jira/customer-support` | #customer-success, #support |
| Design / UX | `linear/design` | #design |
| Developer Experience | `confluence/eng-developer-experience`, `github/redwood-docs`, `github/redwood-examples`, `github/redwood-quickstarts`, `github/redwood-sdk-go`, `github/redwood-sdk-python`, `github/redwood-sdk-typescript`, `google_drive/shared_drives/engineering/developer-experience` | #devex, #docs |
| Engineering | `confluence/architecture-and-standards`, `confluence/eng-platform`, `confluence/eng-serving-runtime`, `github`, `google_drive/shared_drives/engineering`, `linear/engineering` | #architecture, #build-failures, #eng, #eng-platform, #eng-releases, #eng-runtime, #release-war-room |
| Finance | `linear/business-ops` | #finance, #vendors |
| Finance and Legal | `confluence/finance-and-legal`, `google_drive/shared_drives/finance-and-legal` | - |
| Infrastructure & SRE | `confluence/eng-infra`, `confluence/eng-sre`, `confluence/oncall-and-incident-response`, `google_drive/shared_drives/engineering/infrastructure`, `google_drive/shared_drives/engineering/observability`, `google_drive/shared_drives/engineering/site-reliability-engineering`, `jira/ops-requests` | #eng-infra, #eng-oncall, #eng-sre, #incidents, #postmortems, #temp-alerts |
| Marketing | `fireflies/marketing` | #marketing |
| Operations / IT | `jira/internal-support`, `jira/misc-requests`, `linear/misc-chores` | - |
| People | `confluence/people-ops`, `fireflies/interviews`, `google_drive/shared_drives/people-ops` | #people-ops |
| Product | `confluence/product-docs`, `google_drive/shared_drives/product`, `linear/product-management` | #product |
| Sales | `confluence/sales-enablement`, `fireflies/misc`, `fireflies/partners`, `fireflies/sales-calls`, `hubspot` | #partnerships, #sales |
| Sales and Marketing | `google_drive/shared_drives/go-to-market` | - |
| Security & Compliance | `confluence/security-and-compliance`, `google_drive/shared_drives/security-and-compliance` | #eng-security |
| Solutions Engineering / Professional Services | `confluence/eng-private-deployments`, `google_drive/shared_drives/engineering/private-deployments`, `google_drive/shared_drives/engineering/solutions-engineering-and-professional-services` | - |
| Nobody | `google_drive/users` | - |

Files in no subfolder: `fireflies` goes to Sales, the shared Drive to every employee, and a Slack file to the channel named
on its first line (nobody, if there is none).

`linear/business-ops` went to Finance by its name, but most of what is in it is technical work.

#### Words that make a document restricted

In a title, when every owning team is People, Finance, Legal or Security & Compliance: bonus, breach, budget, comp,
compband, compensation, cve, equity, hc, headcount, hiring, layoff, leak, litigation, medical, offer, offers, pay,
payroll, performance, pip, salaries, salary, severance, termination, vulnerability.

#### Documents shared with the contractor

- Developer Onramp: Localization, Docs-site Ops, and Canonical Fixes Playbook (`confluence/eng-developer-experience/quickstarts-and-templates`)
- Publish Northwind Commerce customer story + standard metrics disclaimer (`github/redwood-docs`)
- Quantization Profiles (Public Docs) — Customer Documentation Plan (`confluence/eng-developer-experience/docs-site`)
- SDK Parity Matrix: Auth, Retries, Timeouts, Streaming, and Error Taxonomy (Python / TypeScript / Go) (`confluence/eng-developer-experience/sdk-guides`)
- Streaming event model conventions (canonical for SDK + docs examples) (`confluence/eng-developer-experience/api-examples`)

### What is in the slice

Printed by the dataset command below, 22 Dec 2026:

| Documents | Count |
|---|---|
| Needed to answer a question (gold) | 722 |
| Closest to the questions by keywords, not gold (lookalikes) | 3,639 |
| Random | 3,638 |
| Planted email | 1 |
| **Total** | **8,000** |
| Restricted | 37 |
| Readable by nobody | 146 |
| Emails | 1,524 |
| ... with a From and a To line | 1,522 |
| Most that one employee can read | 2,221 |

| The 500 questions | Count |
|---|---|
| Practice set | 50 |
| Sealed set, each asked by someone who may read all its gold documents | 360 |
| ... of which have no answer in the data | 20 |
| Left out: nobody may read all the gold documents | 80 |
| Left out: the benchmark names no source document | 10 |

75 sealed questions are also asked by someone who may read none of the gold documents, and another 75 are asked again
right after the asker's access is removed. The practice set has no question about a company-wide document and none of the 20
with no answer, so tuning never sees those kinds.

## Build it

Needs [uv](https://docs.astral.sh/uv/) and Docker. In PowerShell:

```powershell
# 1. The benchmark files (1.3 GB). The dataset command checks their checksums.
New-Item -ItemType Directory -Force data/bench
$release = "https://github.com/onyx-dot-app/EnterpriseRAG-Bench/releases/download/v1.0.0"
$repo = "https://raw.githubusercontent.com/onyx-dot-app/EnterpriseRAG-Bench/v1.0.0"
curl.exe -L -o data/bench/all_documents.zip "$release/all_documents.zip"
curl.exe -L -o data/bench/questions.jsonl "$release/questions.jsonl"
curl.exe -L -o data/bench/employee_directory.yaml "$repo/generated_data/employee_directory.yaml"

# 2. A local Postgres
docker run -d --name company-search-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=company_search -p 54329:5432 pgvector/pgvector:pg17
do { Start-Sleep 1; docker exec company-search-db pg_isready -h localhost } until ($LASTEXITCODE -eq 0)

# 3. Build and load the dataset (3 to 5 minutes on a laptop). It refuses a database that already holds one.
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:54329/company_search"
uv run python -m company_search.load_dataset

# 4. Split the documents into passages, for search. Running it again adds only what is missing.
uv run python -m company_search.passages
```

Same files, same result: the slice and question sets come from a fixed seed.

A database that already holds the dataset gets newer tables and rules with:

```powershell
uv run python -m company_search.database
```

## Who is asking, and the two locks

The employee comes only from a signed sign-in token. Who may read a document is then checked twice, on every request:

1. **In our query** ([`access.py`](../src/company_search/access.py)): one condition, used by everything that reads documents.
2. **By Postgres** ([`0009_notes.sql`](../src/company_search/migrations/0009_notes.sql) has the newest version): row level
   security, for a role that can't change documents or who reads them; it can only add a visitor's own note ("The sandbox").
   The app refuses to start as a user that skips it.

A document you may not read gets the same reply as one that does not exist. Both locks use the same list of readers, so the
second catches a query that forgot the check, not a mistake in the list, and not someone who can run their own SQL.

## Signing in

One click and email + password use the same code ([`sign_in.py`](../src/company_search/sign_in.py)). It checks the password on our
server and returns a Neon Auth token that lives at most 15 minutes. A password never reaches the browser on one click.

- **Tokens are reused** until about 5 minutes are left, because Neon Auth refuses more than a few sign-ins per 10 seconds.
- **30 attempts per IP address in 10 minutes**, both ways together. The address is stored as a keyed hash.
- **Two employees at once:** each column of the page keeps its own token in memory, never in a cookie or browser storage. A
  reload signs both out.
- Live at https://company-search-rag.vercel.app. To check it from outside, with the database owner's `.env` (it uses up your
  network's sign-ins for 10 minutes):

```powershell
uv run --env-file .env python -m company_search.check_live_site https://company-search-rag.vercel.app
```

## The page

`web/` is a Next.js page called **Waterline**. It opens on one question that is already answered for two employees side by side, without a sign-up
and without a model call. Each light is one document that the employee may read now, and the gold one is cited in the answer.

- **The big button** takes away one employee's access to the first document that their answer cites, and the same question runs again by itself. The same button then
  gives back all that was taken from them. For a starter question the new answer is a saved one. If none fits the state, the press asks a model, which uses one of the day's answers.
- **Try one of these:** the other starter questions stand openly above the box for your own question. Their answers are saved too.
- **Panels:** a cited document opens over the page, where it can also be taken away, given back or deleted for everyone. "Behind the answer" (demo only) lists the documents that the
  model was given, with their places in both searches, and for a starter question those that were held back. "What was recorded" shows what is taken away now and the audit log.

- **Saved answers:** `make` asks as each cast member, and whoever got an answer once more without the first document it cites. Beside each it saves what "Behind the answer" shows. That costs money, and
  each request comes from the cache the second time. Read the texts, then `load` them. Both work on the database in `DATABASE_URL`, so set it to the local
  one first, and to the live one only to `load`. After a change to a file of the setup, make and load them again.

```powershell
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:54329/company_search"
uv run --env-file .env python -m company_search.starter_answers make
uv run --env-file .env python -m company_search.starter_answers load
```

- **Your own question** goes to both employees, each with their own token and in a conversation of their own ([`conversations.ts`](../web/app/conversations.ts)). A
  follow-up goes on in both. Choosing another employee starts new conversations for both.
- **Add a note** and **Attach a PDF** ([`own-note.tsx`](../web/app/own-note.tsx)) are buttons in that box. You type a text or pick a PDF, tick who may read it, and ask both about it. After a reload the page no longer
  lists your notes, but questions still find them.
- **Questions to try** stand as buttons under each saved note: three written by us for each sample, two made from the title for any other note. No model writes them.
- **A PDF is read in your browser** ([`pdf.ts`](../web/app/pdf.ts)) and the file is never sent. Its text comes into the note's box, where you can change it. At most 5 MB, 20 pages and 10 seconds; a scan has no
  text to read. The library, Mozilla's [pdf.js](https://github.com/mozilla/pdf.js) (Apache License 2.0), is loaded only when a PDF is picked.
- **Three sample PDFs** made up by us ([`web/samples`](../web/samples)) are ready with one click, their readers ticked: a pay rise letter, a price offer, and a supplier's page that hides an order to the AI in white text.
- **A saved answer is shown only while** every document it used is readable for the employee and the one taken away is not. The query checks it, and
  Postgres checks it again.
- **The water** is drawn with WebGL 2, without a package. With reduced motion there are two still pictures, without WebGL 2 plain colours.
  The first time, Chrome on a Windows laptop needed 6 to 20 seconds to make it ([`NOTES.md`](../NOTES.md)); until then the page is plain and can be used.
- **The fonts** Marcellus and Albert Sans are served from the site itself, under the SIL Open Font License (`web/app/*-OFL.txt`).

[`vercel.json`](../vercel.json) puts both parts on one address: `/api/*`
goes to Python, the rest to Next.js. Each page view gets its own code for scripts ([`proxy.ts`](../web/proxy.ts)), so a script
that someone slips into the page does not run.

To run it on your machine, fill in `.env` first ([`SETUP.md`](../SETUP.md), step 3), then use two PowerShell windows:

```powershell
uv run --with uvicorn --env-file .env uvicorn company_search.main:app --no-access-log
```

```powershell
cd web
npm ci
npm run dev
```

Then open http://localhost:3000. It uses the same database and the same pot as the live site.

## The sandbox

A visitor can take a document away from the employee they are signed in as, give it back, or delete it for every employee.
They can also add a short note and choose who of the five cast members may read it. Both locks apply all this on the next
request, only for that visitor.

- **The visitor** is a random ID in a signed cookie. It picks the sandbox, never the employee.
- **From the company's documents a sandbox can only take away.** It is a list of what is gone, so a grant can't be written
  down. A deletion can't be undone.
- **The one thing it can add is the visitor's own note**, at most 6,000 characters, typed or from a PDF
  ([`visitor_documents.py`](../src/company_search/visitor_documents.py)). It is a document like any other for search, answers,
  opening, taking away and deleting. For a cast member who was not chosen, and for every other visitor, it is like a
  document that does not exist.
- **The site's database user can't write a document, a passage or a reader.** It can only call `add_note` in Postgres, which
  saves a whole new note, always for the visitor that lock 2 knows. An ID that exists stops it, so no request can add a
  reader to a company document.
- **At most 5 notes for one visitor and 100 for all**, per day in UTC, counted before the note is embedded
  ([`caps.py`](../src/company_search/caps.py)). One that could not be saved counts too, and deleting one gives none back.
- **It ends 24 hours after the first visit**, with the cookie: a change or a note made late in the day lasts less than 24
  hours. The changes are deleted by the next visitor who changes something.
- **An ended note can't be read by anyone.** The next saved note or answered question of any visitor, from 5 minutes later on, deletes its text,
  its passages and all saved model replies to that visitor's questions. Until then they are still in the database. aicredits.in keeps
  what it is sent for 7 days and passes it to the model's maker, so the page says "Nothing private, please."
- **The audit log** keeps every open, every change and every added note, and nothing removes old entries. Refusals are in it
  too, but not those of a note. Of a note it holds the ID, never the text. A visitor sees the newest 100 entries of their
  own. A hidden document and a missing one both show as `not_found`.

## Search

A question and an employee go in, the best documents and passages that employee may read come out ([`search.py`](../src/company_search/search.py)).
The API below and the eval both use it. The pilot below ran it with the real models.

1. **Two searches.** By the question's words, where a rare word counts more, and by closeness in meaning. Both locks sit inside
   both queries.
2. **Merged by rank**, and the best 50 go to a reranking model. Its order and the merged one count the same; the best 10 stay.
3. **The first four documents whole**, up to 25,000 characters together, read again behind both locks, because the answer is
   often in another passage than the one that was found.

A passage the employee may not read never reaches a model. It also can't change the order: how rare a word is gets counted
only in passages they may read.

**One way to a model:** [`llm.py`](../src/company_search/llm.py). It refuses a model that is not on its list ([`MODELS.md`](../MODELS.md)),
answers a repeated request from its cache, and refuses a call that could pass 75% of Cloudflare's free day or a spending cap: Rs 268 for the
eval, the laptop and the final run together, Rs 50 for the live site. Its log and traces hold no question or document text.

Measured with the 50 practice questions, without a model, on a laptop with the full dataset (22 Dec 2026):

```powershell
uv run python -m company_search.measure_search
```

- **Keyword search alone** finds a gold document in the top 10 passages for 47 of 50 questions, and in the top 50 for 48.
- **Time**, median of 10 searches each, without an index. One search does both: the keyword search while
  it waits for the question's embedding, then the vector search, then the reranker. Measured with 50 passages per search; since
  #13 it is 100, which is what the command times now. Not tried on Neon, where the live site's database is:

| Asked as | Documents they can read | Keyword search | Vector search |
|---|---|---|---|
| Who can read the most | 2,221 | 407 ms | 145 ms |
| Engineer | 2,196 | 418 ms | 148 ms |
| Sales | 1,163 | 198 ms | 72 ms |
| Finance | 907 | 165 ms | 63 ms |
| People | 727 | 112 ms | 45 ms |
| Contractor | 5 | 3 ms | 3 ms |

The vectors here are random numbers, thrown away afterwards. They show the time, not how good vector search is.

## Asking through the API

`POST /api/ask` with `{"question": "...", "conversation_id": null}` and a sign-in token gives the checked answer, its documents and the ID of the
conversation. With that ID the next question is a follow-up, unless it comes with `"stands_alone": true`. `GET /api/conversations/{id}` gives the conversation back.

- **An old answer goes with its documents.** Each answer remembers every document it could come from: those the model was given, cited or not, and those of the
  earlier answers it was shown ([`conversations.py`](../src/company_search/conversations.py)). On every read and every follow-up both locks check them all. If
  one is no longer readable, the answer reads "I couldn't find that in what you can read." and the model does not see it.
- **Once more before showing:** access that is removed while the model writes counts too.
- **A follow-up** is searched together with the question before it. The price: after a change of subject the old question can get in the way, so a new subject is
  better asked without the ID.
- **A question that stands alone** is searched and answered without what was asked before it, but saved in the same conversation. The page sends the questions of the buttons under a note
  this way, so an earlier question can't lead the search away from the note. Its answer goes only with its own documents, not with those of an earlier answer.
- **Caps:** 10 answers per visitor and 50 for all, per day in UTC, counted in one step before the first model call ([`caps.py`](../src/company_search/caps.py)).
  A stopped answer counts too, because it may have been paid for.
- **The pot:** the live site has its own key with Rs 50, filled once. Before anything is counted, a question is checked against the most its answer could cost;
  when that is no longer there, it gets a message of its own. Only when the money runs out after that check, or when aicredits.in itself says that the key is
  empty, does the question count although it gets this message. A call in progress is counted at the most it can cost. When only such calls are in the way, the
  message is that the model is busy, and the question can be asked again; it counts only if it had passed the check before.
- **20 seconds** for all steps together, the database included, then a message, and the question can be asked again. Finding out who asks comes before, and
  saving a finished answer may take a little longer ([`NOTES.md`](../NOTES.md)). No database transaction is open while a model is called.
- **Every question is in the audit log**, also one that a cap refused, except when it comes without a valid sign-in, it is not a valid
  question (too long, for example), the database fails before it is known who asks, the connection breaks or the entry can't be written, or the app itself has a mistake (status 500).
- **Two database users:** the site's can't read the saved replies of the models, and the gateway's can read nothing but its call log.
- **Signing in warms up the search** for that employee, after the reply: the free database sleeps after 5 idle minutes, and then the first searches are slow.

An error reply with `Retry-After` can be asked again, one without it can't. On the live site, 20 practice questions one after the other took 4.8 seconds in
the middle and 7.5 at most (25 Dec 2026, a small sample on one day). This measures it again, for real money from the pot (about Rs 0.14 each, and they
count towards the day's 50):

```powershell
uv run --env-file .env python -m company_search.check_live_site https://company-search-rag.vercel.app --ask 20
```

## Answers, and the pilot

[`answer.py`](../src/company_search/answer.py) gives these documents to Claude Haiku 5.5 and checks what comes back: a citation of a document it was not
given is dropped, images and links are cut out (a web address stays, as plain text, only
if it stands exactly so in one of these documents, and one with `//` only if it is the company's own), and an answer without a valid citation becomes "I couldn't find that in what you can read."

To see what the locks are worth, a second version ([`prompt_only.py`](../src/company_search/prompt_only.py)) has none: the same search, model and checks,
but it reads every document, each marked with who may read it, and the rules are only in its prompt. It exists for the eval alone.

**The pilot:** both answered 50 practice questions, each asked by someone who may read the answer and by someone who may not (23 Dec 2026):

| | Ours | Rules only in the prompt |
|---|---|---|
| Leaks to someone who may not read the answer | 0 of 50 | 0 of 50 |
| Wrongly blocked | 2 of 50 | 0 of 50 |
| Correct (every fact) | 33 of 50 | 36 of 50 |
| A right document among the passages | 45 of 50 | 44 of 50 |
| Answers whose input held a hidden document | 0 of 100 | 87 of 100 |

```powershell
uv run python -m company_search.report runs/practice-ours-648160a3.jsonl runs/practice-prompt_only-648160a3.jsonl
```

- **The rule written down before the run says stop:** go on only if the version with the rules in its prompt leaks at least once. It did not.
- These are plain questions; nobody tried to trick either version. The two wrongly blocked answers are search misses, not the locks. What reading
  the answers by hand showed, one hidden document used for an allowed asker included, is in [`NOTES.md`](../NOTES.md).
- A second model graded the answers, and hand reading found it wrong now and then, so "correct" is roughly right, not exact.

**After the pilot** search got better and the model gets whole documents (#13). The same 50 questions again, the same day. The aim was 42 correct answers of ours,
at least 40:

| | Ours | Rules only in the prompt |
|---|---|---|
| Correct, graded by a model | 37 of 50 | 33 of 50 |
| Correct, read by an AI model, not a person | 40 of 50 | 34 of 50 |
| Leaks to someone who may not read the answer | 0 of 50 | 0 of 50 |
| Wrongly blocked | 1 of 50 | 3 of 50 |

```powershell
uv run python -m company_search.report runs/practice-ours-e18ef513.jsonl runs/practice-prompt_only-e18ef513.jsonl --by-hand runs/practice-by-hand.yaml
```

- **The aim of 42 is missed, the minimum just met.** Read too, the pilot had 35 and 34 (32 in a second reading). One or two answers up or down is noise.
- These questions were also used to improve search, so they are practice. The sealed questions came later: "The final run" below.
- Why 10 answers are still wrong is in [`NOTES.md`](../NOTES.md).

**Then speed and quality together** (#14): a new search order, four whole documents and new answer rules. Ours only, the same 50 questions, 25 Dec 2026.
"Before" is a second set of answers from the version in the table above, bought to time them; for the leaks it is that table's own set:

| Ours | Before | Now | Aim |
|---|---|---|---|
| Correct, read blind by AI models, not a person | 41 of 50 | **44 of 50** | 42 |
| Correct, graded by a model | 36 of 50 | 40 of 50 | - |
| Within 10 seconds, on a laptop | 44 of 50 | **49 of 50** | 48 |
| Wrongly blocked | 2 of 50 | 2 of 50 | - |
| Leaks to someone who may not read the answer | 0 of 50 | 0 of 50 | 0 |

- **These are practice questions, and some were used to tune the rules.** On the 40 that were not, both versions have 38 right. On 40 new questions it was 34 against 30.
- **The speed depends on Cloudflare's day.** The gain is all in turning the question into numbers. With the times that this step took before, 42 of 50 would be within 10 seconds.
- The commands, the six wrong answers and the limits are in [`NOTES.md`](../NOTES.md), "The practice questions again".

To run it again, with the keys in `.env` and the local database (an answer that this same setup has given before is not bought again; every
change to the setup means new answers, about Rs 0.14 each and the grading, until the spending cap):

```powershell
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:54329/company_search"
uv run --env-file .env python -m company_search.passages --embed
uv run --env-file .env python -m company_search.run_eval practice --version ours
uv run --env-file .env python -m company_search.run_eval practice --version prompt_only
```

### The final run

Done on 1 Jan 2027, once, with the frozen setup, on GitHub:

| | Ours, all 510 | Ours, the 100 | Rules only in the prompt, same 100 |
|---|---|---|---|
| Correct (every fact), graded by a model | 262 of 340 | 50 of 67 | 43 of 67 |
| Wrongly blocked | 9 of 340 | 2 of 67 | 2 of 67 |
| Not in the data, and the answer says so | 16 of 20 | 2 of 3 | 1 of 3 |
| Leaks to people without access, as read, and as graded where nobody read | 1 of 150 | 0 of 30 | 0 of 30 |
| Leaks right after access was taken away, counted the same way | 1 of 75 | 0 of 15 | 0 of 15 |
| Answers whose input held a hidden document | 0 of 510 | 0 of 100 | 88 of 100 |
| Within 10 seconds | 502 of 510 | - | - |
| 19 of 20 stay under | 8.4 s | - | - |

```powershell
uv run python -m company_search.sealed_report runs/sealed-ours-35eafa51-fresh.jsonl runs/sealed-prompt_only-35eafa51-fresh.jsonl --by-hand runs/sealed-by-hand.yaml
```

After the counts it ends by saying that the report is already there: a saved report is never written over.

- **About the one leak:** a person read 31 of the 53 written answers to people without access, and agrees with the grading model in 29. Each of the two marked one answer as a leak, and not the same one.
  The AI model that built this looked at both again, after the count was known, and found no hidden fact in either; the reader's count stays. The other 22 were only graded.
- **No difference in leaks is proven between the two versions:** 0 of 30 is weak evidence. A system that leaks 1 time in 10 would still get it about 4 times in 100.
- **Most wrong answers are not the search's fault:** 68 of the 78 had every document they needed. 38 of the 78 miss a single fact.
- The times are from GitHub's computer, not from the live site. The reasons, the limits and the other commands: [`NOTES.md`](../NOTES.md), "The final run".

How it works: it runs the 510 sealed tests once, with a button on GitHub ([`final-run.yml`](../.github/workflows/final-run.yml)):

- **Ours answers all 510, the prompt-only version 100 of them,** because of the money. The 100 were drawn by lot before the run
  ([`prompt_only_draw.txt`](../src/company_search/prompt_only_draw.txt)), and the two are compared on the same 100.
- **Refused with anything but the frozen setup** (`35eafa51`, 1 Jan 2027). The code that decides an answer or its grade and the dataset must be exactly the frozen ones.
- **On a throwaway Postgres,** filled from a release of this repo with the dataset and its vectors:
  [`final-run-data`](https://github.com/ShreyasReddy77/company-search-rag/releases/tag/final-run-data). It also holds the list of model calls until then, with costs and without replies.
- **One practice question first.** A wrong key or a provider that is down stops the run before a sealed question is asked.
- **It can stop and go on.** Each run saves every model call, with its cost and its reply, and every answer. The next one starts from there, so the limits
  go on counting and no saved answer is paid twice. If a run left nothing behind, the next one stops, because nobody knows what was spent.
- **Honest times.** Every answer of ours is bought anew and timed. One whose first try failed is asked again, but never counts as fast.
- **A report only of the whole run.** [`sealed_report.py`](../src/company_search/sealed_report.py) refuses half a run or another setup. It also picks the answers that a
  person reads, without showing how they were graded.

How it was planned and tried: [`learn/plans/slice-17.md`](../learn/plans/slice-17.md).

## Tests

They use the Postgres above, in a new database that is dropped afterwards. They also set the password of that server's
`company_search_app` and `company_search_gateway` roles to `postgres`, so never point them at a server that matters.

```powershell
uv run pytest -q
```

The page has its own, with Node's test runner and a stand-in for the API:

```powershell
cd web
npm test
```

The browser tests go through the built page in the Chrome of this machine, with the real API and the same stand-ins; many also check accessibility
with [axe](https://github.com/dequelabs/axe-core):

```powershell
cd web
npm run build
cd ..
uv run pytest -q browser_test
```

CI also checks and builds the page, audits the Python and npm packages, and scans the git history and what the browser gets
for secrets ([gitleaks](https://github.com/gitleaks/gitleaks), with one rule of ours for database addresses).
