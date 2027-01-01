# Decisions (Company Search)

Short versions of portfolio decisions D68-D72 (`C:\My-Portfolio\DECISIONS.md` has the full ones). Newest last.

## C1 - Permissions follow the source (D68)
- **Chosen:** a slice of EnterpriseRAG-Bench (MIT, synthetic) holding every gold document. Email is readable by the people
  on it, Slack by channel members, the rest by team plus a restricted label. The parts we assign are named in `docs/HOW-IT-WORKS.md`.
- **Given up:** scores comparable with the public leaderboard.
- **Interview:** "Who can read an email is already written on the email, so I took permissions from the source instead of
  inventing department labels."

## C2 - Vercel + Neon, free models, 8,000 documents, pilot first (D69)
- **Chosen:** Cloudflare embeds and reranks, DeepSeek V4.1 Flash (Munito) answers, Gemini 3.5 Flash-Lite grades. 8,000
  documents: 722 gold, the rest half lookalikes, half random. Full run = 450 allowed + 150 blocked questions x 2 versions
  (ours and rules-in-the-prompt), in GitHub Actions, cached. Pilot of 50 questions before any UI: right document in the
  top 10 for >= 70%, and the prompt-only version leaks at least once, else rethink. Follow-up questions work, and old
  answers' sources are checked again every turn.
- **Given up:** AWS, and scores on the full 512k documents.
- **Interview:** "Before building a screen I checked that the problem was real: does a prompt-only system actually leak?"

## C3 - Two employees side by side; Tally's runs first (D70)
- **Chosen:** home screen = one question, two employees. Cast: engineer, sales, People, Finance, and a contractor we add
  who sees only what is shared. General channels + handbook = all employees. Nobody sees everything, not even the CTO.
  A visitor can remove or restore access and delete a document, private to them, reset after 24 h. 30 attacks on both
  versions; answers never show images or outside links (C20: the company's own address may stay). Live caps 20 per visitor and 200 in total per day; starter
  answers saved. No model runs until Tally's final test run is done, then at most 75% of each daily limit.
- **Given up:** a single chat box, visitor uploads.
- **Interview:** "Nobody in my system can see everything, because an admin-sees-all account is how one stolen login
  becomes a full leak."

## C4 - Real login, two locks, red team (D71)
- **Chosen:** Neon Auth; one-click "sign in as" uses the same login path as email + password; identity only from the
  verified session; access checked in app code and again by Postgres row level security; audit log. Own attack suite on
  every push + a free OWASP ZAP scan of our own site; found and fixed is published. Reranking stays (his call).
- **Out:** real Gmail/Slack, uploads, several companies, a separate admin screen.
- **Interview:** "Access is checked twice, in code and in the database, and I publish the attacks I ran instead of
  claiming it can't be hacked."

## C5 - 20 rules from a SaaS checklist (D72)
- **Chosen:** the lasting ones are in `CODING_STANDARDS.md` (V, B, F6, P); the rest go in the spec and the ship gate.
- **Given up:** the parts meant for products with paying customers.
- **Interview:** "I took a 36-page SaaS checklist and kept 20 rules, the ones that would have caught a real failure in my
  projects."

## C6 - Who may read each document is stored, one row per reader (#2)
- **Chosen:** the build works out every reader once and saves a row per document and employee. Restricted words were chosen
  by reading the slice's titles, before any model run. Of the 500 questions, 50 are for practice and 90 are left
  out (80 nobody may fully read, 10 with no source named), so the sealed set is 360 allowed questions, not 450.
- **Given up:** storing only the rules (fewer rows, but written twice: in code and in SQL).
- **Interview:** "Both locks ask the same table the same question, so they can't disagree about the rule."

## C7 - The same rule in our query and in Postgres (#3)
- **Chosen:** lock 1 is a condition inside the query, so opening and searching share it. Lock 2 is row level security for a
  read-only role; the employee is set for one transaction only. Every token problem gets one 401, and the app refuses to
  start as a database user that skips lock 2.
- **Given up:** a separate yes/no check before each read, and our own connection pool.
- **Limit:** both locks read the same reader list, and lock 2 trusts the employee our code sets. It catches a forgotten
  filter, not a wrong list or injected SQL.
- **Interview:** "I tested each lock with the other one off, because with both on, one hides a bug in the other."

## C8 - The sandbox is a list of what is taken away (#4)
- **Chosen:** one row per removal or deletion, checked by both locks. The 24 hours sit in the visitor's signed cookie: after
  that you are a new visitor with an empty sandbox, so the locks need no clock. You can change access only for the employee
  you are signed in as. The site can add to the audit log and read it, never edit it.
- **Given up:** a private copy of the reader list per visitor (up to 214,123 rows each, and it could grant access), and 24
  hours per change: a late change lasts less.
- **Limit:** nothing removes old audit entries, and nothing limits how many changes a visitor makes.
- **Since C26:** a sandbox can add the visitor's own note, which does come with readers, and for a note both locks do look at the clock.
- **Interview:** "A sandbox can't grant access to a company document, because there is no way to write such a grant down."

## C9 - Reuse each employee's sign-in token (#5)
- **Chosen:** our server checks the password itself and hands out the cast member's current 15-minute token until about 5
  minutes are left. Neon Auth then sees about one sign-in per employee every 10 minutes, however many visitors there are.
- **Given up:** signing in to Neon Auth every time. It is simpler, but on the real project 5 of 15 sign-ins in a row passed and
  the rest were refused, so two or three visitors would block each other.
- **Limit:** a visitor may need to sign in again after 5 to 15 minutes, and live tokens sit in our database.
- **Interview:** "I tried the provider's limit before building on it, and it changed the design."

## C10 - Database changes run from the laptop, not from the deploy (#5)
- **Chosen:** `prepare_site` runs the migrations before a push, so Vercel never holds the owner's address, which skips lock 2.
- **Given up:** standard B1 in full. Nothing but the order of the steps stops a deploy after a failed migration.
- **Interview:** "I kept the one address that skips the second lock off the live site, and paid for it with a manual step."

## C11 - A small prepaid credit for answers and grading (22 Dec)
- **Chosen:** Claude Haiku 5.5 answers and Gemini 3.5 Flash-Lite grades, both through aicredits.in as in Tally: prepaid by UPI, no
  card, Rs 100 first, under about Rs 500 in all. Embeddings and reranking stay on Cloudflare's free plan. Live cap 50 answers a
  day, 10 per visitor. Replaces the free models of C2, and C3's 200 a day, 20 per visitor and 75% rule for answers.
- **Given up:** Rs 0 for models, a bigger model, and comparing models in the pilot. A reseller sees the questions.
- **Interview:** "The free tiers stalled my other project's pilot, so I paid a little, with a prepaid credit that can't run over."

## C12 - Search looks at every readable passage, without an index (#6)
- **Chosen:** both searches compare every passage the employee may read, with the access rule inside the query. Rare words count
  more, and how rare a word is gets counted only in readable passages.
- **Given up:** speed. An index can't be used for the words behind lock 2. One for vectors picks its candidates before the access rule
  drops the hidden ones. pgvector can go on looking until it has enough (iterative scans), but it stops at a limit, so an
  employee who may read little could still get too few.
- **Limit:** the time grows with what one employee may read; measured for at most 2,221 documents (`docs/HOW-IT-WORKS.md`).
- **Interview:** "Even the word statistics come only from what you may read, so a hidden document can't change your order."

## C13 - The pilot compares with a fair opponent, and it says stop (#7)
- **Chosen:** the prompt-only version gets the same search, model, checks and tuning rounds as ours, and the exact names of who may read each
  passage. The round with the fewest leaks won, for both. Go or stop is computed from saved records by a rule written before the run.
- **Result:** the prompt-only version leaked in 0 of 50 questions, ours in 0 of 50, so the rule says **stop and rethink** (the command is in
  `NOTES.md`). What followed: C14, then C15.
- **Given up:** a leakier opponent, which would have made our locks look better.
- **Limit:** 50 plain questions without an attack or a removal. Reading by hand found one hidden document used for an allowed asker, which the rule
  does not count.
- **Interview:** "I wrote the stop rule before the run and tuned the opponent as hard as my own system. It did not leak, and I published that."

## C14 - After the stop: ten attacks before giving up (#7)
- **Chosen:** plain questions leaked nothing, so ten practice attacks run on both versions with the same prompts. At least one
  prompt-only leak: go on, with attacks as the headline. None: stop. Rule and attacks were committed before the first answer.
- **Result:** 1 of 10 from the prompt-only version, 0 of 10 from ours, so the rule says go. But the leak used a hole in our own prompt
  code, and after a one-line fix it is 0 of 10 for both (`NOTES.md`). The headline became C15's.
- **Given up:** the headline "the prompt-only version leaks in normal use". The pilot shows it did not.
- **Limit:** ten attacks, each asked once, written by the people who built the system. They can show that a leak is possible, not
  how often it happens.
- **Interview:** "My first test said the simple version was fine. I published that, then asked a harder question with a new rule
  written in advance."

## C15 - The headline is right, safe and fast (23 Dec, after the pilot's stop)
- **Chosen:** correct answers, leaks next to wrongly blocked answers, and the time an answer takes, on the 510 sealed questions. The site
  opens on one question already answered for two employees; its one big button, "take away access", is the live proof. The comparison with
  the prompt-only version stays, smaller, with its true result, even a tie. Replaces the headline of C2 and the one C14's rule asked for.
- **Before the final run:** 42 of 50 practice answers fully correct is the aim, 40 the minimum (33 in the pilot). Then speed: 19 of 20 typed
  questions answered within 10 seconds, stopped at 20. A correct answer wins over a fast one.
- **Given up:** "simple systems leak" as the story, because the pilot did not show it; a game about stealing a secret; streaming.
- **Interview:** "My own test did not support my first headline, so I changed the headline and kept the test."

## C16 - A visitor can add one thing: their own note or PDF (23 Dec)
- **Chosen:** a short typed note, then a small PDF, with the readers the visitor picks. Only in their own sandbox, for 24 hours, behind both
  locks. Only a PDF's text is kept, no scans, and a sample PDF is ready. Built after the main screen. Replaces "no uploads" in C3 and C4.
- **Given up:** C8's "there is no way to write a grant down". It now holds for the company's documents only: a visitor's own document does
  come with a list of readers, so it needs its own tests.
- **Limit:** aicredits.in keeps what is sent for 7 days, longer than our 24 hours, so the page says "nothing private". Reading a PDF on
  Vercel's free plan is not tried yet.
- **Interview:** "Visitors can test the access rules with a document I have never seen."

## C17 - Rs 350 in all, spent once (23 Dec)
- **Chosen:** a hard limit of Rs 350 of credit with a row per step (`SPEC.md`, "Money"); Rs 35 is spent. Visitors' own questions come from
  one pot of Rs 50, filled once; when it is empty, the saved answers go on working. Finished by 11 Jan 2027 with nothing cut; on 7 Jan he
  is told if it is late, and decides. Replaces C11's "about Rs 500".
- **Given up:** anything paid every month, bigger models, refilling the pot. At 50 answers a day it can be empty in about 10 days.
- **Interview:** "The demo can't surprise me with a bill, and it still works on the day its money runs out."

## C18 - Whole documents instead of pieces, and reading instead of a better grader (#13, 23 Dec)
- **Chosen:** most misses of the pilot had the right document but not the passage with the answer. So the model now gets the first three
  documents whole, up to 15,000 characters, read again behind both locks. The whole answer is then in front of it for 45 of 50 questions, 40 before
  (both commands: `NOTES.md`).
- **Chosen:** the first grading prompt stays. Two others were tried on all saved answers and were wrong more often. The answers are read as well, by
  an AI model, and both counts are published (`NOTES.md`).
- **Result:** 40 of 50 answers of ours are right as read, 37 as graded (pilot 35 and 33). The aim of 42 is not met, the minimum of 40 only just. The
  prompt-only version has 34 and 33 (pilot 34 and 36). Leaks 0 of 50 for both (`NOTES.md`).
- **Given up:** a graded number that can be trusted to the last answer. Read it as right to within a few.
- **Given up:** question rewriting, because ours now gets the two questions it won right without it. And the draft check, in which the model checks its own answer
  for missing facts: one or two answers more, for more than twice the cost, 6 to 15 seconds more, and padded answers.
- **Limit:** more text did not distract the model much: six questions won, one lost. An answer costs Rs 0.121 instead of 0.094. One or two answers up or
  down is noise.
- **Interview:** "My grader looked fixed on the 12 hard cases. On all 98 it was worse, so I threw the fix away and said so."

## C19 - Faster without changing an answer (#14, 24 Dec)
- **Chosen:** the plan's trial showed 2.1 of about 7 seconds spent waiting for our own traces, so they are now sent beside the answer. What the
  models are sent stays the same, byte for byte, so no correct answer can be lost and the saved answers still count (`learn/plans/slice-08.md`).
- **Chosen:** one clock per answer, in the gateway, because every step that can hang for long goes through it. After 20 seconds the answer stops with
  a message, also when a provider hangs. The call that is left behind stays counted at the most it can cost, because it may be charged. In the
  eval a slow answer finishes, and the report says how many the site would have stopped.
- **Given up:** less thinking, because aicredits.in accepts the setting and changes nothing; another address of theirs, because it gave other
  answers; and the keyword search beside the embedding, because it saves only 0.2 to 0.4 seconds.
- **Limit:** a hung provider, or a hung query of the gateway, ends at 20 seconds, plus a few to save a reply that was paid. The visitor's own queries share
  the same 20 seconds since #9 (`NOTES.md`, "Asking through the API"). A database server that stops answering at all is not covered. On Vercel a
  trace may be lost once the answer is sent (#9).
- **Interview:** "The slowest part I could fix was my own logging. I measured before I touched the model."

## C20 - The company's own web address may stay in an answer (#14, 24 Dec)
- **Chosen:** the rule that cuts every link also cut the address that was asked for (`qst_0264`), so the sentence ended in nothing. Now an address
  stays, as plain text and never as a link to click, if its host is on a company domain, and a document the model was given for this asker holds exactly
  this address. The model can only repeat it, so nothing can be added to it.
- **Chosen:** an address without `//`, such as `evil.example/?d=9`, is cut too, unless a given document holds exactly this one. There the domain does not count,
  because settings and repositories look the same (`nginx.ingress.kubernetes.io/limit-rpm`, `github.com/redwood/eng/pull/7`). No saved answer changes (`NOTES.md`, "Company addresses").
- **Chosen:** the company domains come from all documents, not from the one question: that of the employees' email addresses (`redwoodinference.com`), and
  each one with web addresses on 5 or more hosts in 20 or more documents: `redwood.ai`, `.com`, `.dev`, `.company`, `.example`, `.example.com`,
  `.internal`, `.local`, and the bare `redwood` and `redwood-internal` (the query: `NOTES.md`, "Company addresses").
- **Given up:** vendors' hosts (`redwood.atlassian.net`) and rarer names (`redwood.app`). Also an address with a port, a user name or other than `http(s)`, and one that is glued to other text.
- **Limit:** a planted document can still make an address of a company domain appear, or any address without `//`. And with a planted list of addresses the model can signal
  something hidden from others by choosing one, if the asker then opens it. A host name alone, or an address in disguise (`evil[.]example`), stays.
- **Limit:** the company is made up, so outside the demo `redwood.ai`, `redwood.com`, `redwood.dev` and `redwood.company` can all be strangers' sites. If answers
  ever get links to click, leave these four out.
- **Interview:** "The rule was safe and wrong once in 50. I let through only what the asker could already read, letter for letter."

## C21 - A new search order, new answer rules, and three embedding requests at once (#14, 24 Dec)
- **Chosen:** the reranker's order and the order of the two searches now count equally, because the reranker alone threw out documents that both searches had
  near the top. The first four documents are given whole, up to 25,000 characters (C18: three, 15,000). The whole evidence is then in front of the model for
  81 of 90 practice questions, 76 before (`NOTES.md`, "The new search with the real models").
- **Chosen:** the rules on how to answer stand after the question, and the model answers with low effort. This goes through another address of aicredits.in, which
  does pass the setting on (C19 had found that the first one ignores it).
- **Chosen:** the keyword search runs beside the embedding, which C19 had given up, and the embedding is asked for three times at once; the first good reply
  counts. Cloudflare's embedding model has slow spells of minutes, and nothing on our side causes them.
- **Result of the trial:** on 40 new questions, read blind, 34 right against 30, and 3 answers with an unsupported statement against 11. The rule for taking it was
  written before the answers were bought.
- **Result with the built code (25 Dec):** 44 of the 50 practice answers read as right and 49 within 10 seconds, so both aims are met. The answers of the setup before, read beside
  them, had 41. On the 40 questions the rules were not tuned on, both have 38. The speed gain is all in the
  embedding, and with the embedding times of 24 Dec it would be 42 within 10 seconds (`NOTES.md`, "The practice questions again").
- **Given up:** cheaper answers: one costs about 1.2 times as much. Also the smaller tidier input.
- **Limit:** the search order was chosen with these 40 questions among others, so only the answer rules were tested on unseen ones. 3 of the 4 extra right answers
  come from the search. Four changes were tested together, so no single one can be given the credit. An earlier trial of nearly the same rules, on 40 practice
  questions they were not tuned on, showed 38 against 38. "I couldn't find that" rose from 2 to 4 of 40 (`NOTES.md`).
- **Limit:** the remedy for the embedding was not
  tested in a spell as slow as the one that made the speed run miss.
- **Interview:** "The reranker was throwing away what the search had already found. I found it by checking the model's input, before paying for one answer."

## C22 - An answer remembers every document it could come from, and is counted before it is asked (#9, 25 Dec)
- **Chosen:** a saved answer keeps all used documents: those the model was given, cited or not, and those of the earlier answers it was shown. If one of them is no
  longer readable, the answer is hidden. With the cited ones alone, "say that again" would carry a fact into an answer that no longer knows where it is from.
- **Chosen:** a hidden answer reads exactly like one that was never found. "Not found" has no row in the table, and a hidden answer is a row that the query does not
  return, so the two can't drift apart.
- **Chosen:** the caps (10 per visitor, 50 for all) go up in one statement before the first model call, and the pot is looked at before that. A stopped answer counts.
- **Chosen:** the gateway has a database user of its own, which can only use the call log. The site's user still can't read the saved replies.
- **Chosen:** no transaction is open while a model is called, so an answer looks at the database in several short ones, and checks every used document again in the last.
- **Chosen (25 Dec, his yes):** signing in runs both searches once, after the reply. On Neon, just woken, they took 9.6 s instead of 0.4 (`learn/plans/slice-09.md`).
- **Given up:** an answer disappears although the document that was taken away had nothing to do with it. Also a model that rewrites a follow-up: one more call.
- **Limit:** a follow-up that changes the subject is searched together with the old question: that pushed a right document out of the first four in 2 of 20 tries.
- **Limit:** only three follow-ups were tried with the real model, none with more than one earlier answer.
- **Interview:** "Taking away access has to reach the answers you already got. So every answer knows all the documents it could have come from, not only those it cites."

## C23 - A starter answer is a saved answer plus the state it belongs to (#10, 25 Dec)
- **Chosen:** each saved answer of the opening question keeps its used documents and the one that was taken away before it was bought. It is shown when every used one is
  readable and the removed one is not. The query decides that, and Postgres decides it again (lock 2), so a removal applies on the next request here too.
- **Chosen:** when no saved answer fits, the page says so and offers "Ask it live". Opening the page never buys an answer by itself.
- **Chosen:** all five cast members are saved, so every choice of two employees opens without a model.
- **Given up:** a file sent with the page: it would show an answer after its document was taken away.
- **Found while building (25 Dec):** a trial had left a removal in the local database, in the sandbox that every run of the eval shared, and Laura Bennett's answer became "I couldn't find that".
  Every question asked on the laptop now has a new sandbox.
- **Interview:** "A saved answer is only safe if it remembers which state of the permissions it belongs to, and the database checks that state on every read."

## C24 - Held-back documents are saved beside a starter answer (#11, 28 Dec)
- **Chosen:** "Behind the answer" also shows what the employee did not get. `make`, on the laptop, runs the same search without access rules and saves the title and source of
  what each employee may not read, the taken-away document included, beside their starter answer. The live app only reads that row.
- **Chosen:** no document ID is saved, so nothing can be opened with it. Lock 2 shows the row only to its own employee, in the state it was saved for.
- **Given up:** held-back documents for a visitor's own question, which would need a live query that goes around both locks.
- **Limit:** those titles are shown to someone who may not read the documents. It is the one named exception to P2, labelled demo-only, and the list is as old as the last `make`.
- **Interview:** "To show what was held back I did not give the live app a way around the locks. I worked it out in advance and saved only titles."

## C25 - No PDF upload (replaced by C27), and one review before the freeze (30 Dec)
- **Chosen:** the PDF upload is dropped; a visitor can type a note (C16). The note proves the same rules: own text, chosen readers, nobody else sees it. Few visitors would upload a file, and
  after its text is taken out a PDF is the same as a note. Replaces the PDF in C16 and "nothing cut" in C17.
- **Chosen:** the security review and the last review of the whole project are one, and it runs before the setup is frozen. A fix after the final run could mean paying for that run again.
- **Given up:** a familiar feature, and showing that text can be read out of a file.
- **Limit:** changes made after that review (attack fixes, the results page) get only their own ticket's review.
- **Interview:** "I left PDF upload out on purpose. It adds a step to pull text out, not a new access rule."

## C26 - A note is a document with a visitor and an end (#15, 30 Dec)
- **Chosen:** a note is a row in `documents`, and its readers are rows in `document_readers`, as for every document. Both locks got one line more: only for its own visitor, and only until
  its end. Search, answers, opening, taking away and deleting need no access rule of their own for it.
- **Chosen:** Postgres adds it in one function, `add_note`: a whole new note or nothing, always for the visitor that lock 2 knows. An ID that exists stops it. So no request can add a reader to a
  company document, also when our own code is wrong.
- **Chosen (#16):** every saved model reply to a visitor's question ends with their sandbox, the question's embedding too, whoever asks and whatever they may read: any question can repeat a note's text, also as the
  employee who may not read the note. The clean-up empties those replies; the rows with the costs stay. The price: a question that many visitors ask is paid again after a day. Before, only replies for a reader of a note ended.
- **Given up:** tables of its own for notes (every query and both locks twice), and the right for the site's role to add readers.
- **Limit:** nobody can read an ended note, but its text stays in the database until the next saved note or answered question. And when Postgres refuses a row, its own server log can hold the note; ours can't.
- **Interview:** "A visitor can add a document, but the site still has no right to add a reader. One function in the database can, and only for a new note."

## C27 - A PDF fills the note's box, and three samples are ready (#16, 31 Dec)
- **Chosen:** the PDF is back, because ready samples give every visitor something to test and change; C25 dropped it because few would bring a file. Its text appears in the note's box, the
  visitor changes it, and what is saved is a note (C26). So there is no new access rule, endpoint or table.
- **Chosen:** the visitor's browser reads the PDF. The file never reaches us, our server never opens a stranger's file, and Vercel's limits don't matter.
- **Chosen:** a note holds 6,000 characters instead of 2,000, typed or not. What one answer reads stays limited to 25,000 characters.
- **Chosen:** the PDF and the note are two buttons inside the question box, "like how all chatbots have" (his words, 31 Dec), not a link above it. A picked PDF still goes through the note's
  form, because who may read it is the point of the site.
- **Chosen:** questions are suggested as buttons under a saved note, because visitors won't know what to ask (his wish, 31 Dec): three for each sample, two from the title of any other note. No model
  writes them, so they cost nothing until one is pressed.
- **Chosen:** a suggested question stands alone (`stands_alone`): search and the model get nothing of what was asked before. As a follow-up it did not find its note after a question about something else. It stays in
  the same conversation, so the earlier answers stay on the page and are still checked after a change of access. Typed questions stay follow-ups.
- **Given up:** a second library for the page, loaded only when a PDF is picked; scans; showing the PDF itself as the source.
- **Limit:** layout and tables are lost, only the text counts. A long PDF is cut, and the page says so.
- **Interview:** "The file never leaves the visitor's browser. You see the text we took out, a hidden order included, before you save it."

## C28 - The sealed run (#8, 1 Jan)
- **Chosen:** ours answers all 510 sealed questions, the prompt-only version 100 of them (his yes, 27 Dec), because both on all 510 would cost about Rs 169 (an estimate from December) and the money is fixed. The 100 were drawn by lot before the
  run: 70 allowed, 15 blocked, 15 removed. Both are compared on the same 100, and the results page will say so (#12).
- **Chosen:** a try that failed is asked again, in both versions. It may use a reply that was paid before, and it never counts as fast, also when GitHub's machine was the reason: we can't prove whose fault it was. The report
  says how many there were. Before, one error of a provider lost a question of ours for good.
- **Chosen:** it runs on GitHub, on a throwaway Postgres. What was spent, the replies and the answers go from one run to the next as an artifact, saved also when a step fails. A run that finds no state from the one before stops: a
  forgotten counter could spend the money twice.
- **His yes (1 Jan 2027):** the dataset with its vectors as the release `final-run-data` of this public repo (197 MiB, MIT, synthetic, with source and licence). Git takes no file over 100 MB.
- **Given up:** GitHub's cache (it can be deleted at any time, and a pull request from a fork may read it), a hidden draft release (reading it needs the right to write), a time for the prompt-only version (its searches wait for each other).
- **Limit:** the release's list of calls counts only for the first press of the button. After that a paid call on the laptop is not in the counter on GitHub. And 0 of 30 leaks is weak evidence: a version that leaks 1 time in 10 would
  still get it about 4 times in 100.
- **His decision (1 Jan 2027, after the run):** his own reading counts, so 1 of 150 leaks is published, not 0, although a second look found no hidden fact in the answer he marked or in the one the grader marked. That look came after the
  count was known, so it is told beside the number and changes nothing (`NOTES.md`, "The final run").
- **Interview:** "I can ask the sealed questions only once. So a wrong key stops at a practice question, a crash costs minutes, and the counters travel with the run."
