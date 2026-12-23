# Slice 07 - Answer quality: aim 42 of 50, at least 40 (#13)

**What:** give the model the whole of the best documents, not only pieces of them; ask it for complete answers; repair the grading; measure
before and after the same way. **Why:** 33 of 50 is too few for "right, safe and fast", and most misses come from pieces that never reached the model.

```mermaid
flowchart LR
    S["Both searches, now 100 each,<br/>merge, reranker reads 50"] --> T["10 best passages"]
    T --> W["New: the first 3 documents whole,<br/>at most 15,000 characters,<br/>read again behind both locks"]
    W --> M["Model: one block per document<br/>+ prompt that asks for every detail"]
    M --> G["Repaired grading<br/>+ answers read by hand"]
```

## Read this first: 42 stays unlikely, also after the second trial

By hand, not by the grader, the pilot has **35 of 50** right (33 - 1 too kind + 3 too strict). Whole documents and longer search lists put the answer in front of the
model for 5 more questions (45), question rewriting for 1 more (46, **needs his yes**). My guess per question, added up:

| | Expected right, by hand | 8 of 10 times between | Chance of 40 | of 42 | of 43 |
|---|---|---|---|---|---|
| Without rewriting | 38 to 39 | 36 and 41 | 3 in 10 | under 1 in 20 | 1 in 100 |
| With rewriting | 39 | 37 and 41 | 4 to 5 in 10 | 1 in 10 | 3 in 100 |

These are guesses, not measurements: no new answer was bought. The first version of this plan said "about even" for 40, which was too hopeful.

## The first trial (23 Dec, practice questions only)

Rs 5.90 and 836 neurons, 326 calls through the gateway, 5 of them Haiku (as a grader, no new answers):

```powershell
docker exec company-search-db psql -U postgres -d company_search -c "SELECT provider, model, count(*), round(sum(cost)::numeric, 2) AS used FROM model_calls WHERE id BETWEEN 1135 AND 1460 GROUP BY 1, 2 ORDER BY 1, 2"
```

**Marking the passages.** A script listed the three closest sentences of the gold documents for each of the 174 facts; I read them and picked the words that
hold the fact (225 quotes). A second script checked that each quote is in a gold document. Quotes, not passage numbers, so the marking survives another
passage size. "The answer is in the input" = every fact's quotes are in what the model gets. Today that is 40 of 50, and the 10 others are exactly
the 10 search misses read by hand in `NOTES.md`.

**Where the needed passage stands** for those 10 (place in each list; "-" = not there. keyword and vector: first 300, merge and reranker: 50; for a document, its best passage):

| Question | Gold document: keyword / vector / merge / reranker | Passage with the answer | Failure type |
|---|---|---|---|
| `0065` | 1 / 1 / 1 / 1 | 8 / 11 / 5 / 23 | A: document found, its other passage not |
| `0100` | 2 / 4 / 2 / 1 | 112 / 21 / 39 / 22 | A |
| `0262` | 7 / 2 / 2 / 1 | three more, reranker 14, 28, 43 | A |
| `0306` | 1 / 1 / 1 / 4 | reranker 22, and one at 237 / 164 / - / - | A |
| `0345` | 1 / 1 / 1 / 1 | five more, reranker 18 to 47 and one not in the 50 | A (16 facts) |
| `0256` | 1 / 1 / 2 / 11 | - / 19 / 42 / 12 | B: the reranker put it just outside |
| `0220` | 9 / - / 21 / 41 | 76 / - / - / - | C: words too different |
| `0251` | 84 / 69 / - / - | same | C |
| `0267` | - / - / - / - | - | C |
| `0450` | 10 / 1 / 2 / 11 | spread over 8 documents | D: counting over many documents |

**5 A, 1 B, 3 C, 1 D.** The other misses, by hand: 4 left something out (`0037`, `0143`, `0434`, and `0264`, whose address we cut), and `0239` left out "SAML metadata".

**Search changes, without the answer model.** Ours, allowed asker, one change at a time:

| Given to the model | Gold in the 10 | Answer in the input | Won / lost | Tokens in | Neurons per question |
|---|---|---|---|---|---|
| Today: 10 passages | 45 | 40 | | 5,793 | 7.2 |
| 15 / 20 passages | 47 / 47 | 41 / 41 | 1 / 0 | 8,594 / 11,348 | 7.2 |
| First 2 documents whole, rest of the 10 | 45 | 43 | 3 / 0 | 8,034 | 7.2 |
| First 3 whole, no limit | 45 | 45 | 5 / 0 | 9,817 | 7.2 |
| **First 3 whole, at most 15,000 characters, rest of the 10** | **45** | **44** | **4 / 0** | **7,578** | **7.2, all from the cache** |
| Reranker reads each passage as two halves | 46 | 38 | 0 / 2 | 5,730 | 9.5 |

- **Chosen: the bold row, plus the longer lists of the second trial.** None of the other 40 questions gets worse. Prompt-only: 38 to 42, tokens 7,638 to 9,280. The limit equals ten full passages. It loses only
  `0345` against "no limit", and saves about 2,200 tokens an answer. Two whole documents would miss `0306`: "3" rests on that one question.
- "One block per document" also saves tokens: today each passage repeats its title, and for prompt-only the readers' names (about 185 tokens).
- Tokens are worked out from characters (2.63 per token, fitted on the pilot's records), not measured. Neurons are from the log.

**Grading.** 36 answers read by hand: the 9 known mistakes, 12 that were rightly not correct, 15 I read because P2 changed their grade
(so P2 is wrong in all 15 and today's in none by the way they were picked).

| Prompt | Wrong of 21 (known) | Wrong of 15 (newly read) | Cost each |
|---|---|---|---|
| Today's | 9 | 0 | Rs 0.018 |
| P1: name what is missing per fact | 3, all too kind | 6, all too strict | 0.04 |
| P2: P1 with stricter rules | 2 | 15, all too strict | 0.04 |
| P5: today's form, three clear rules (below) | 4 of the 11 tried | only 1 of the 15 tried, right | 0.02 |

- **The lesson: a prompt that looks best on the known mistakes can be far worse on the rest.** P2 took ours from 33 to 30 and prompt-only from 36 to 24
  (search misses not graded again). Asked what is missing, the small model invents things.
- P5 repairs `0239` and `0097`, not `0389` and `0013`. In prompt-only it repairs `0165`, `0068`, `0065`, not `0185` and `0239`. Today's prompt is wrong in 9 of the same 12. **No prompt tried is right everywhere.**
- Haiku with P5 was right in 4 of 5 hard ones (Rs 0.035 each). It would grade its own answers, and SPEC.md names Gemini, so not without his yes.

P5: *"Which of the facts does the answer give in full, in any words? - A fact counts only when every part of it is there: each name, number, item and reason. A part that the
question itself already says need not be repeated. - Ask for nothing that the fact does not say. - When the answer says that the documents do not show what was asked, it gives none of the facts about that."*
The first line, the JSON form and the last line stay as they are.

The scripts are in `C:\Users\rambs\AppData\Local\Temp\claude\s\938458525833\scratchpad` (not kept): `evidence.yaml` (the marking), `hand.py`, `sim*.py`, `ranks.py`, `grade.py`, `p5.py`, `check_new.py`; second trial: `rewrite.py`, `lists.py`, `score*.py`, `eval2.py`, `sweep.py`, `depth.py`, `versus.py`, `bound.py`, `po.py`, `time.py`. **Copy `evidence.yaml` first, and `W2` if he says yes.**

## The second trial: can search do more? (23 Dec)

Rs 1.15 and 1,806 neurons (the command above with `id BETWEEN 1461 AND 2104`). Always on top of the three whole documents. Ours, then prompt-only (P); won and lost are against 44 and 42:

| Tried | Gold in the 10 | Answer in the input | Won | Lost | Tokens in | Rs, neurons, seconds more per question |
|---|---|---|---|---|---|---|
| **Longer lists:** 100 from each search, still 50 to the reranker | 47, P 44 | **45, P 42** | `0251`; P none | none | 7,623, P 9,375 | 0, 0, none noticed |
| Rewriting, wording 1, longer lists | 46, P 44 | 44, P 42 | `0256`; P `0256` | `0093`; P `0231` | 7,519, P 9,186 | 0.008, 0, 2.3 |
| **Rewriting, wording 2, longer lists** | 48, P 46 | **46, P 44** | `0251`, `0256`; P the same | none | 7,490, P 9,082 | 0.016, 0, 2.3 |
| Wording 1 / 2, 100 to the reranker (ours only) | 48 / 48 | 46 / 46 | `0251`, `0256` | none | 7,539 / 7,519 | 0.008 / 0.016, 7.2, 2.3 |

- **Longer lists are free and need nobody's yes.** Lists of 100, 150, 200 and 300 all find `0251`; 150 and 200 lose `0093`, which sits on the edge. So read it as +1, give or take 1.
- **Rewriting is worth about one question, and its wording decides that:** wording 1 gives 44, wording 2 gives 46. Haiku sees only the question. It takes 2.3 s on average, 3.8 for 19 of 20, 15.6 at worst. The four
  searches side by side take 0.39 s against 0.36 for one.
- **The counting question `0450` is not reachable.** With 100 to the reranker 6 or 7 of its 8 documents are there, but at places 1 to 63. Ranking against the rewrites (tried for `0220` and `0450`) does not
  help it. `0220` comes to place 2 with one rewrite and 38 with the next: luck.
- **Smaller passages: not built** (1,772 of the 2,700 neurons). A cheaper best case instead: only the gold documents cut into pieces of 700 characters. Vector search for the plain question then has a gold document in its first 10 for 45
  instead of 44, but in its first 3 for 40 instead of 42; `0220` stays at 200 and `0267` at 111. So the two together were not tried either.

**What each question that may still be wrong really needs**

| Question | Needs | Could a general change do it? |
|---|---|---|
| `0220`, `0267` | A chat thread in quite other words than the question | Not with these small models: `0220` is found but ranked 51st, `0267` is not found |
| `0450` | Reading 8 calls and counting | No. That is another kind of search: filter, then count |
| `0345` | 16 facts from two long documents | Hardly. 5 documents with 25,000 characters put it in the input for about 2,600 more tokens; stating all 16 is unlikely |
| `0256` | Its ticket among the first | Yes, rewriting (both wordings) |
| `0262` | 10 facts, now all in the input | Maybe, the new prompt |
| `0065`, `0100`, `0251`, `0306` | Now in the input. `0306` has a twin incident beside it | Likely, but the model must still pick the right one |
| `0037`, `0143`, `0434` | The pool's name, the reason, "2 case studies and 1 one-pager" | Maybe, the new prompt |
| `0239` | "SAML metadata", which the document has only as our own next step | Hardly |
| `0264` | The web address itself. Our rule cuts addresses | Only by changing SPEC.md's "no outside links" (question 4) |

**Idea only, not tried: Haiku checks its own draft** for missing facts, with the documents. About Rs 0.13 to 0.16 and 5 s more per answer. With it I would guess 40 to 41 right, 3 in 10 for 42, 1 in 10 for 43. It adds about Rs 100 to the
final run, which Rs 350 in all does not hold, and most likely breaks "19 of 20 within 10 seconds".

## Checks first (K2)

| Criterion of #13 | Check |
|---|---|
| Grading repaired both ways, against hand-read answers | `report ... --by-hand runs/practice-by-hand.yaml` prints agreement, too strict and too kind, by name. Bar: fewer than today's 9 wrong of the 36, and `0389`, `0097`, `0013`, `0239` right. If the bar is missed, that is written down, not hidden |
| Pilot graded again, first numbers stay | `test_a_new_grade_goes_into_a_new_file_and_changes_nothing_else`; `test_a_regrade_never_overwrites`; `git diff --stat main -- runs/` shows only new files |
| Search measured without the answer model | `measure_evidence` prints, for both versions, gold 47 and 44, answer in the input 45 and 42. With rewriting: 48 and 46, 46 and 44 |
| Access rule inside every query | `test_a_whole_document_is_read_behind_both_locks` (every employee, each lock alone); `test_a_removal_between_the_reranker_and_the_whole_document_counts`; all tests in `test_search.py`, `test_answer.py`, `test_prompt_only.py`, `test_sandbox.py` |
| Same for prompt-only | `test_both_versions_get_the_same_model_format_and_checks`, extended to whole documents |
| Practice only, misses read and counted | `test_the_sealed_set_is_refused` stays, and `measure_evidence` has the practice set in its query. Table of types in `NOTES.md` |
| 42, or at least 40 | `report` on the two new files |
| Leaks and wrongly blocked beside it | The same `report` output |

More tests: `test_the_first_documents_are_given_whole_within_the_limit` (a too long one is skipped, the next still fits, the ten stay); `test_a_document_is_one_block_with_one_number`;
`test_allowed_askers_can_be_asked_first` (the same file is filled up later, nobody asked twice); `test_every_fact_of_every_practice_question_has_a_quote` (rules left out).

## What gets built

1. **`answer.py`, the review's notes first** (they change the setup, so before any paid answer). Tried on all 460 saved practice answers: **0 change**.
   - A number that was given always counts as a citation. A document's own name ("D7 retention") only protects a number that was **not** given. So a planted "D2" switches nothing off, and "D1 D2 D3" in a document hides nothing.
   - Before looking for own names, cut values: `=\s*["']?D\d+\b`. Then `id = "D11"` and `number="D12"` are no names.
   - A cut "tag" that holds a citation is kept, with `<` turned into `< `, which no browser reads as a tag. Without a citation it is cut as today (`shortcut:`).
   - The `shortcut:` comment also says that a hidden document with the same number as a real name is missed. Tests for a name in a title, ids without quotes and with spaces, and both `<` examples.
   - One row of `test_a_name_that_a_document_uses_itself_is_no_citation` changes: "D7 is 40% on the D2 [D1]" now cites D2 too. Reason: missing a citation is worse than one too many.
2. **`search.py`:** each search returns `FOUND = 100`, `RERANKED` stays 50 after the merge. `WHOLE_DOCUMENTS = 3`, `WHOLE_DOCUMENTS_LENGTH = 15_000`. After the reranker, one query with `MAY_READ` reads all passages of the first three documents.
   Return the whole ones in reading order, then the rest of the ten. A document this query no longer returns is also taken out of the ten.
   **Only with his yes (question 3):** `search` first asks Haiku for 3 queries, searches with the question and each query behind the same `MAY_READ`, and merges all lists by rank; the reranker still gets the question. If the reply is
   missing or unreadable, the question alone. Tests: `test_the_rewriting_model_is_sent_the_question_and_nothing_else`, `test_every_query_is_searched_behind_both_locks`, `test_an_unreadable_rewrite_leaves_the_question`.
   Prompt (wording 2): `W2` in `rewrite.py` of the scratch folder, copied word for word, so the replies come from the cache.
3. **`answer.py`:** one `<document>` per document, passages in order, `[...]` where some are left out. "[D2]" is then the second **document**: change the comment on `Answer.text`, and say it in #9 and #10. The prompt: "Write short plain text" becomes
   "Write plain text", and a new line: "Give every name, number, date, step and reason in the documents that belongs to what was asked, and leave out the rest." **Not tried**: it needs new answers.
4. **`prompt_only.py`:** readers per document instead of per passage. Nothing else: it uses the same `search` and `write_answer`.
5. **`grading.py`:** P5.
6. **`regrade.py`** (new): takes a record file, asks only the grading again, and writes `practice-ours-6ac7d4d4-graded-HASH.jsonl` (HASH over `grading.py`) in one go, mode `x`. `setup` stays `6ac7d4d4`: the answers are the same.
   For a blocked asker's stated facts, "known" comes from the passages in **our** record, for both versions.
7. **`run_eval.py`:** `--asked-as allowed`, so ours can be judged for about Rs 7 before the rest is paid.
8. **`practice_evidence.yaml` + `measure_evidence.py`** (new; not in `measure_search.py`, which `prompt_only.py` imports). It uses `search` and `search_everything`, so the real code. Not in `SETUP_FILES`.
9. **`report.py`:** `--by-hand`, and "among the 10 passages" becomes "among the passages". `runs/practice-by-hand.yaml`: record file, question, right or not, who read it.
10. Docs: `NOTES.md`, `MODELS.md`, glossary ("whole document", "evidence", "hand-read"), `ARCHITECTURE.md`, `learn/DECISIONS.md`, `SPEC.md` (order of work).

No migration, no new dependency, no new model.

## Order of the paid steps

Today Rs 42.02 are spent, 7.05 of them on this ticket. The cap in code stays Rs 100.

| Step | Rupees | Neurons |
|---|---|---|
| Both trials (done) | 7.05 | 2,642 |
| 1. Steps 1, 2, 4, 8 above, then `measure_evidence`. Stop if it is not 45 and 42 (with rewriting 46 and 44) | 0 | 720 |
| 2. P5 on the pilot's allowed answers of both versions. **Read every answer whose grade changes**, add it to the by-hand file. One more prompt if the bar is missed | 2 to 4 | 0 |
| 3. Regrade the rest of both pilot files, save, commit | 0.3 | 0 |
| 4. New prompt, ours, allowed only (50). Read all that are not correct | 6.8 | about 0 |
| 5. Only if under 40 by hand and the reading shows a cause a prompt can change: one more round of step 4 | 6.8 | about 0 |
| 6. The rest: ours blocked, prompt-only both (150) | 20.6 | 360 |
| **All** | **37 to 46** | **about 3,700, of them 1,080 still to come** |

- Before steps 4, 5 and 6: `SELECT sum(cost) FROM model_calls WHERE provider = 'aicredits'`. **Stop at Rs 80 in all** (Rs 45 for the ticket). With step 5 and two grading prompts the last rupee comes from the Rs 10 more. The rest of it pays one further round of step 4, only if that can reach 42 or 43. That ends at Rs 90 at most, under the cap.
- Steps 4 to 6 use the same setup, so nothing is paid twice. If step 4 is under 40 with the money gone: stop and show him.
- 1,534 neurons are left on 23 Dec, so steps 1 to 6 fit that day or any other. No setting is tuned on fewer than all 50.

## What stays published

The files of the first run are never touched. `NOTES.md` gets one table: pilot as first graded (33 and 36), pilot with the repaired grading, pilot by hand (35 and 35; `qst_0053` of prompt-only is a borderline I left out), new run
graded, new run by hand. Each with its command.

## What could go wrong

- **More text, less care.** Up to 10,600 tokens (prompt-only 12,400) may bury what worked. Step 4 shows it: count questions that were right and no longer are.
- **Longer answers** from the new prompt cost more and are slower. Watch tokens out; speed is #14.
- **The final run gets dearer:** about Rs 20.6 more for input, so about Rs 141 against the Rs 120 in SPEC.md, and Rs 6 to 8 more with rewriting. Its neurons do not change.
- The marking is one reader's, and the grade stays rough: today's prompt, P1, P2 and P5 disagree on single answers. One or two questions up or down is noise.

## Questions for the maintainer

1. **Which count decides 40 and 42: graded or read by hand?** They differ by about 2. I would decide by hand, because all 50 can be read, and publish both.
2. **May the final run cost about Rs 141,** Rs 21 from the spare? Without any change it is already Rs 120. Keeping 8 instead of 10 passages beside the
   whole documents still gave 44 for ours and saves about Rs 10, but that is one more thing changed.
3. **May Haiku first rewrite the question into search words? SPEC.md does not have it, so nothing is built without his yes.** For: about 1 question more. Against: 2.3 s more per question, and that one question hangs on the wording.
   I would say yes only if 1 question is worth 2 seconds.
4. **May an answer show an address as plain text, when it stands in a document it cites?** It wins at most `0264`, and weakens the rule against planted links. I would say no.
5. **Is 40 good enough, or should the aim change?** I know no change within Rs 350 and small models that makes 42 likely.

## Not checked

No new answer was asked, so the prompt and the effect of whole documents on the answers are guesses. P5 ran on 12 of 98 answers. Smaller passages were only tried as a best case for vector search.
How search fares on the sealed questions is unknown, on purpose.
