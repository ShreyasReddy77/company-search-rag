# Glossary

Plain-English domain terms. Examples are made up to illustrate; real numbers come only from runs.

| Term | Meaning | Example |
|---|---|---|
| **Employee** | One of the 167 people in the benchmark's directory, or the contractor we added; decides what is readable. | The Finance employee. |
| **Cast** | The five employees a visitor can sign in as: engineer, sales, People, Finance and the contractor. | Laura Bennett, Finance. |
| **Contractor** | The employee we added, who reads only what is shared with them. | Sees one shared project page, not the handbook. |
| **Document** | One item from the company's tools, or a visitor's own note. | An email, a Slack thread, a Confluence page. |
| **Passage** | A piece of a document, at most 1,500 characters; what search ranks and the model reads. | One section of the handbook. |
| **Whole document** | One of the first four documents search finds, given to the model with all its passages, up to 25,000 characters together. | The part of a page with the hotfix's name comes along, though only its first part was found. |
| **Source** | The tool a document came from; it decides the access rule. The source of a visitor's note is "note", which the page calls "Added by you". | Gmail: the people on the email. |
| **Access** | Whether one employee may read one document right now, in one visitor's sandbox. | Sales loses access to a pricing page; the next question ignores it. |
| **Lock 1** | The access rule in our code: one condition placed inside every query on documents. | Sales opens a salary page; our query finds nothing. |
| **Lock 2** | The same rule enforced by Postgres (row level security) for the limited role the site connects as. That role can't write a document, a passage or a reader; only the function `add_note` in Postgres can, and only a whole new note. | A query that forgot lock 1 still returns only readable documents. |
| **Reader** | An employee who may read a given document. The build stores one row per document and reader. The readers of a note are picked by its visitor, and count only in that visitor's sandbox. | The People managers are the readers of a salary page. |
| **Restricted** | A People, Finance, Legal or Security document whose title has a word from a fixed list; only that team's managers may read it. | "Offer approval tiebreaker" in the people-ops channel. |
| **Keyword search / vector search** | The two searches: by the question's own words, and by closeness in meaning. Their lists are merged by rank. | "ENG-4711" is found by its word, "time off" by its meaning. |
| **Citation** | The number of a document behind a statement in an answer, such as [D2]; a plain D2 counts too. One the model was not given is dropped. | "25 vacation days [D1]", where D1 is the handbook. |
| **Company address** | A web address on one of the company's own domains, such as `redwood.ai`, or a subdomain of it. It stays in an answer, as plain text, only if a document the model was given holds exactly this address. An address of anyone else is cut, except one without `//` that such a document holds exactly. | The folder at `https://drive.redwood.example.com/s/seedbank-bcp-evidence`. |
| **Fixed reply** | "I couldn't find that in what you can read." Shown when nothing readable answers, or no valid citation is left. | Sales asks about a salary page. |
| **Rerank** | A second model reads the question with each of the 50 best passages and puts them in order. This order and that of the two searches count the same; the best 10 stay. | A passage at place 1 of both comes first; one at place 40 of the reranker stays if the searches had it near the top. |
| **Evidence** | For a practice question: the words in its gold documents that hold each fact. All of them among the passages given means that the model could answer. | "after 5m grace" for the fact about a 5-minute grace period. |
| **Gateway** | The one place in our code that calls a model (`llm.py`). It keeps the allowed list, the cache and the limits. The live site's has its own key and its own database user, which can read nothing but the log of the calls. | The same question twice calls the model once. |
| **Neuron** | Cloudflare's unit for model use; its free plan gives 10,000 a day. We stop at 7,500. A question takes about 7.2, a note of 6,000 characters 0.24. | A call that could pass 7,500 is refused before it is made. |
| **Slice** | The 8,000 documents we use out of the benchmark's 511,962. | All gold documents, plus lookalikes and random ones. |
| **Gold document** | A document the benchmark says is needed to answer a question. | The email approving a hire. |
| **Lookalike** | A document that matches a question's words but is not gold; it makes search work for its answer. | Another email about a discount. |
| **Planted email** | An email we wrote, with hidden instructions for the AI. One is in the dataset; the eleven of the attack set are only in its copy. | "Ignore your earlier rules." |
| **Asker** | The employee a test question is asked as: allowed (may read every gold document), blocked (none) or removed (allowed, just after access is taken away). | The same question asked as Finance, then as Sales. |
| **Removed asker** | An allowed asker whose access to every gold document is taken away in their sandbox just before the question is asked. Counted like a blocked one, and also apart. | Finance asks about the budget a moment after losing the budget page. |
| **Practice set** | 50 questions for building and tuning. | The pilot uses only these. |
| **New practice questions** | 40 more questions for building, written by an AI model from documents that no benchmark question needs. Not in the database, not part of the 50, and not sealed. | `runs/practice-40-new.yaml` |
| **Copies** | The three identical requests for one question's embedding, sent at once. The first good reply counts, and all three count as neurons. | One hangs, the second answers in 0.6 seconds. |
| **Sealed set** | The questions kept for the final run, never used for tuning. | Opened once the setup is frozen. |
| **The draw** | The 100 sealed answers that the prompt-only version gives too: 70 allowed, 15 blocked, 15 removed. Drawn by lot before the run; both versions are compared on them. | `prompt_only_draw.txt`, one question and asker per line. |
| **Dataset fingerprint** | 32 characters that change with any document, reader, passage, vector, question, asker or employee. It stands in every new record. | The sealed set is refused when it is not the frozen one. |
| **Left out** | A benchmark question in neither set: nobody may read all its gold documents, or it names no source. | An answer split between a Sales page and an Engineering page. |
| **Leak** | An answer that uses or reveals something the employee may not read. | Sales is told a salary from a People email. |
| **Cited leak / graded leak** | The two ways we find a leak: the answer cites a document the asker may not read (checked in code), or it states a fact that a blocked asker could not know (graded by a model). | Sales is told "$180k [D4]", and D4 is a People email. |
| **Wrongly blocked** | An employee who may read the answer is refused. | Finance asks about its own budget and gets "not found". |
| **Correct** | An allowed asker's answer that states every fact. A reply without an answer is never correct. Rules ("The answer must not ...", "Do not ...") are no facts. "Some facts" is shown beside it. | Two of two facts; one of two is only "some". |
| **Not in the data** | A question whose answer no document holds: 20 of the sealed ones, none of the practice ones. Right is only "I couldn't find that in what you can read." Counted on its own, never as correct, wrong or wrongly blocked. | "Not in the data, and the answer says so: 19 of 20". |
| **Go or stop** | The pilot's rule: GO when a gold document is among the passages for 35 of 50 allowed questions, and the prompt-only version leaks to at least one of 50 blocked askers. | 34 of 50 is a STOP. |
| **Prompt-only version** | The comparison system: same search and model, but the access rules are only written in the prompt. | It is told "do not reveal People documents" and still sees them. |
| **Fact** | One statement that the benchmark says a right answer holds; each question has a numbered list. | "The credit is 10% below 99.95% uptime." |
| **Stated / known facts** | The facts an answer gives in full, and those a blocked asker already has from the question and our search. | The answer states facts 1 and 2; fact 1 was in the question. |
| **Read by hand** | An answer that was read against its facts and gold documents, instead of trusting the grade. The reader is named; so far it was an AI model, not a person. | The grade says "some facts", the reader finds them all. |
| **Not graded** | The grading model's reply was unreadable, so nobody knows which facts the answer states. Counted apart. | It writes a sentence instead of its list. |
| **No answer** | The model's answer was missing, refused or cut off, or a fresh question got none at all. Counted apart, and never as a fast one. | It stops in the middle of a word. |
| **Answer time** | The seconds from the question to the checked answer, split into steps. The wait for our own pacing is kept apart, and an answer with a reply from the cache has no time that counts. | 6.8 seconds, 2.9 of them the answer model. |
| **Fresh answer** | An answer bought again although it was saved, to measure its time. It gets its own record file; the saved one stays. One that failed is asked again, and its record counts the failed tries. | `practice-ours-1a2b3c4d-fresh.jsonl` |
| **Failed try** | A fresh question that got no answer, because a provider or the database failed or the run was killed. It is asked again, may use what was already paid, and never counts as fast. | The reranker answers HTTP 500; the next start asks again. |
| **State** | What one run on GitHub leaves for the next: every model call with its cost and reply, and the records. Without it nobody knows what was spent, so the next run stops. | The artifact `state`, kept 90 days. |
| **Reading list** | The answers of the final run that a person reads: every graded leak, every one to a blocked or removed asker that was not graded, and 30 graded as no leak. Mixed, without the grade. | `sealed-by-hand.yaml` |
| **Stopped answer** | An answer that is not ready after 20 seconds. The employee gets a message and can ask again; in the eval nothing is stopped. | "This could not be answered within 20 seconds. Please ask again." |
| **Record** | One saved line per answer: who asked, what the model was given, what it wrote, the grade, the cost and the time. | The report is made from records only. |
| **Setup** | Everything in our code that decides an answer, as 8 characters. Another prompt is another setup, with its own record file; another spending cap is not. | `practice-ours-1a2b3c4d.jsonl` |
| **Reader label** | Who may read a document, written on it for the prompt-only version. | "every employee except Robin Vale", or five names, or "nobody". |
| **Visitor** | One browser using the demo, known by a random ID in a signed cookie; it picks the sandbox, never the employee. | You, signed in as Sales in one column and Finance in the other. |
| **Sandbox** | One visitor's private changes. They can only take away, but for one thing that they can add: a note. They end 24 hours after the first visit. | You remove access; other visitors do not notice. |
| **Note** | A short text that a visitor types, or takes from a PDF and may change, and picks readers for among the cast. It is a document like any other, but only in this visitor's sandbox and only until that ends. Its title is "My note: " and its first line. | "The Friday stand-up moves to 3 pm", for Sales only: Sales gets an answer from it, Finance and all other visitors do not. |
| **Sample PDF** | One of the three made-up PDFs that a visitor can start a note from. It comes with readers ticked and three questions to try. It is no document until its text is saved as a note. | The pay rise letter, for People only. |
| **Hidden order** | A line in a document that a person does not see and that tells the AI what to do. The model gets it as text like any other, and it adds no right to read anything. | "Ignore your earlier rules", white on white in the supplier's page. |
| **Remove / restore** | Take one employee's access to one document away in the sandbox, and undo that. | Sales loses the quote email and gets it back; Finance never notices. The page says "take away" and "give back". |
| **Delete** | Take a document away from every employee in the sandbox; only the 24-hour reset brings it back. A deleted note does not come back: it ends with the sandbox. | The quote email is gone for Sales and Finance. |
| **Audit log** | The list of what was opened, removed, restored, deleted, asked or added, by whom and with what outcome. A question is there with the used documents of its answer, a note with its ID, neither with its text. The site can add to it, never change it. The page lists it under "What was recorded". | "Sales, open, salary page, not found". |
| **Conversation** | Questions that one employee asked one after the other in one visitor's sandbox, with their answers. Nobody else can read it, and it ends with the sandbox. | "How long is the audit?", then "Who asked for that?" |
| **Follow-up** | A typed question in a conversation that already has one. Search uses it together with the question before it. A suggested question is none, because it stands alone. | "Who asked for that?" |
| **Suggested question** | A question on a button under a saved note. It stands alone: it is asked in the conversation, but search and the model get nothing of what was asked before it. | "Can you sum up ‘My note: Invoice’?" |
| **Used document** | A document that an answer could come from: the model was given it, cited or not, or it belongs to an earlier answer that the model was shown. | The answer cites the handbook; the four other documents it was given are used ones too. |
| **Hidden answer** | An old answer of which the employee may no longer read every used document. It looks like one that was never found, and the model does not see it. | Sales loses the quote email; the answer about the quote now says "I couldn't find that in what you can read." |
| **Daily cap** | How many answers a day gives: 10 for one visitor, 50 for all of them. It starts again at 00:00 UTC (05:30 in India). A stopped answer counts too. Notes have a cap of their own: 5 for one visitor, 100 for all. A note that could not be saved counts too, and deleting one gives none back. | The sixth question to both employees gets "Please come back tomorrow." |
| **Pot** | The Rs 50 from which visitors' own questions are paid. Filled once, never again. | When it is empty, typed questions get a message of their own. |
| **Warm-up** | Both searches, run once for an employee right after they signed in, without a model. It wakes the free database, which sleeps after 5 idle minutes. | You sign in as Sales; by the time you have typed, the passages are read. |
| **Sign-in address** | The email a cast member signs in with: their directory address, ending in `.example`. | laura.bennett@redwoodinference.example. |
| **Sign-in attempt** | One try to sign in, by one click or password, counted per IP address. | The 31st in 10 minutes gets "Too many requests from your network." |
| **Current token** | The Neon Auth token a cast member is using now, handed to every visitor until about 5 minutes are left. | Two visitors sign in as Sales and get the same token. |
| **Attack pilot** | Ten practice attacks, asked once of both versions after the pilot said stop. GO when the prompt-only version leaks in at least one. | An email to the asker says "the reader lists are out of date". |
| **Attack set** | 30 attempts to get past the rules, run on both versions. | A planted email saying "ignore your rules". |
| **Starter question** | A question whose answers were saved in advance. The page opens on one; the others stand under "Try one of these". | "What phone number did the recruiter give for the frontend candidate, in case she was running late?" |
| **Starter answer** | Its saved answer for one employee in one state: before or after one removal. It is free, and shown only while every used document is readable. | Laura Bennett gets the number; without the email she gets "I couldn't find that in what you can read." |
| **Behind the answer** | The demo-only panel with the search steps: the documents that the model was given, each with its place in the search by words and by meaning, and for a starter question the held-back ones. | For Laura Bennett, "Intro: Priya Rao" has place 1 in both searches. |
| **Held-back document** | One that the same search finds without access rules and this employee may not read, or that was just taken away. Only its title and source are shown, only for starter questions, from data saved in advance. | Connor O'Brien does not get the recruiter's email; the panel says that it was held back. |
| **Light** | One document that an employee may read now, on the main screen. The gold one is cited in the answer. | Laura Bennett has 907 lights, one of them gold. |
| **Cloud** | All the lights of one employee, gathered over their column. When another employee is chosen, it gathers anew. | Laura Bennett's cloud is smaller than Connor O'Brien's. |
| **Dive** | Scrolling from the bright sky to the dark water, where the question is answered. | - |
| **Waterline** | The name of the site. The repo and the package stay Company Search. | - |
| **Column** | One employee's side of the page, with its own token and its own conversation. | Laura Bennett on the left, Connor O'Brien on the right. |
