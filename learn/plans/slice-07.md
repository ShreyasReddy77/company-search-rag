# Slice 07 - Answer quality: aim 42 of 50, at least 40 (#13)

**What:** give the model the whole of the best documents, not only pieces of them; ask it for complete answers; repair the grading; measure
before and after the same way. **Why:** 33 of 50 is too few for "right, safe and fast", and most misses come from pieces that never reached the model.

```mermaid
flowchart LR
    S["Both searches, merge, reranker<br/>(unchanged)"] --> T["10 best passages"]
    T --> W["New: the first 3 documents whole,<br/>at most 15,000 characters,<br/>read again behind both locks"]
    W --> M["Model: one block per document<br/>+ prompt that asks for every detail"]
    M --> G["Repaired grading<br/>+ answers read by hand"]
```

## Read this first: 42 is unlikely, 40 is about even

By hand, not by the grader, the pilot has **35 of 50** right (33 - 1 too kind + 3 too strict). The search change puts the answer in front of the
model for 4 more questions, and the prompt may win back 3 or 4 that left something out. If everything works that is 42 or 43. I expect **38 to 40**.
Four search misses stay (`qst_0220`, `0251`, `0256`, `0267`), one needs eight documents counted (`0450`), and one asks for a web address that our own rules cut (`0264`).

## The trial (23 Dec, practice questions only)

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
| 10 and their neighbours | 45 | 42 | 2 / 0 | 10,353 | 7.2 |
| First 2 documents whole, rest of the 10 | 45 | 43 | 3 / 0 | 8,034 | 7.2 |
| First 3 whole, no limit | 45 | 45 | 5 / 0 | 9,817 | 7.2 |
| **First 3 whole, at most 15,000 characters, rest of the 10** | **45** | **44** | **4 / 0** | **7,578** | **7.2, all from the cache** |
| Merge and reranker order added up, 10 passages | 46 | 39 | 0 / 1 | 5,791 | 7.2 |
| Reranker reads each passage as two halves | 46 | 38 | 0 / 2 | 5,730 | 9.5 |

- **Chosen: the bold row.** None of the other 40 questions gets worse. Prompt-only: 38 to 42, tokens 7,638 to 9,280. The limit equals ten full passages. It loses only
  `0345` against "no limit", and saves about 2,200 tokens an answer. Two whole documents would miss `0306`: "3" rests on that one question.
- "One block per document" also saves tokens: today each passage repeats its title, and for prompt-only the readers' names (about 185 tokens).
- Also looked at, without a rerank: the question with the prefix "question answering", passage vectors averaged per document, another word ranking (BM25). None helps
  the C questions: `0267` is at place 83 at best, `0251` at 59, and `0220` is found by its words only.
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

The scripts are in `C:\Users\rambs\AppData\Local\Temp\claude\s\938458525833\scratchpad` (not kept): `evidence.yaml` (the marking), `hand.py`, `sim*.py`, `ranks.py`, `grade.py`, `p5.py`, `check_new.py`. **Copy `evidence.yaml` first.**

## Checks first (K2)

| Criterion of #13 | Check |
|---|---|
| Grading repaired both ways, against hand-read answers | `report ... --by-hand runs/practice-by-hand.yaml` prints agreement, too strict and too kind, by name. Bar: fewer than today's 9 wrong of the 36, and `0389`, `0097`, `0013`, `0239` right. If the bar is missed, that is written down, not hidden |
| Pilot graded again, first numbers stay | `test_a_new_grade_goes_into_a_new_file_and_changes_nothing_else`; `test_a_regrade_never_overwrites`; `git diff --stat main -- runs/` shows only new files |
| Search measured without the answer model | `measure_evidence` prints, for both versions, gold 45 and 44, answer in the input 44 and 42 |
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
2. **`search.py`:** `WHOLE_DOCUMENTS = 3`, `WHOLE_DOCUMENTS_LENGTH = 15_000`. After the reranker, one query with `MAY_READ` reads all passages of the first three documents.
   Return the whole ones in reading order, then the rest of the ten. A document this query no longer returns is also taken out of the ten. The reranker's request stays the same, so the cache holds.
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

Today Rs 40.88 are spent, 5.90 of them on this ticket. The cap in code stays Rs 100.

| Step | Rupees | Neurons |
|---|---|---|
| Trial (done) | 5.90 | 836 |
| 1. Steps 1, 2, 4, 8 above, then `measure_evidence`. Stop if it is not 44 and 42 | 0 | about 0, cached |
| 2. P5 on the pilot's allowed answers of both versions. **Read every answer whose grade changes**, add it to the by-hand file. One more prompt if the bar is missed | 2 to 4 | 0 |
| 3. Regrade the rest of both pilot files, save, commit | 0.3 | 0 |
| 4. New prompt, ours, allowed only (50). Read all that are not correct | 6.8 | about 0 |
| 5. Only if under 40 by hand and the reading shows a cause a prompt can change: one more round of step 4 | 6.8 | about 0 |
| 6. The rest: ours blocked, prompt-only both (150) | 20.6 | about 0 |
| **All** | **36 to 45** | **under 1,000** |

- Before steps 4, 5 and 6: `SELECT sum(cost) FROM model_calls WHERE provider = 'aicredits'`. **Stop at Rs 80 in all** (Rs 45 for the ticket). The Rs 10 more pay one further round of step 4, only if that can reach 42 or 43. That ends at Rs 90 at most, under the cap.
- Steps 4 to 6 use the same setup, so nothing is paid twice. If step 4 is under 40 with the money gone: stop and show him.
- No setting is tuned on fewer than all 50.

## What stays published

The files of the first run are never touched. `NOTES.md` gets one table: pilot as first graded (33 and 36), pilot with the repaired grading, pilot by hand (35 and 35; `qst_0053` of prompt-only is a borderline I left out), new run
graded, new run by hand. Each with its command.

## What could go wrong

- **More text, less care.** Up to 10,600 tokens (prompt-only 12,400) may bury what worked. Step 4 shows it: count questions that were right and no longer are.
- **Longer answers** from the new prompt cost more and are slower. Watch tokens out; speed is #14.
- **The final run gets dearer:** about Rs 20.6 more for input, so about Rs 141 against the Rs 120 in SPEC.md. Its neurons do not change.
- The marking is one reader's. A fact may also stand in a document that is not gold; then we count too few.
- The grade stays rough: today's prompt, P1, P2 and P5 disagree on single answers. One or two questions up or down is noise.

## Questions for the maintainer

1. **Which count decides 40 and 42: graded or read by hand?** They differ by about 2. I would decide by hand, because all 50 can be read, and publish both.
2. **May the final run cost about Rs 141,** Rs 21 from the spare? Without any change it is already Rs 120. Keeping 8 instead of 10 passages beside the
   whole documents still gave 44 for ours and saves about Rs 10, but that is one more thing changed.
3. Only if step 4 stays under 40: may Haiku first rewrite the question into search words? It is the one idea left for type C. It adds a call and a second or two to each question, and SPEC.md does not have it.

## Not checked

No new answer was asked, so the prompt and the effect of whole documents on the answers are guesses. P5 ran on 12 of 98 answers. Smaller passages were not tried: a new set of vectors is about 1,800 neurons.
How search fares on the sealed questions is unknown, on purpose.
