# Slice 17 - The sealed runner (#8, step 3)

**What:** one button on GitHub that asks the 510 sealed questions once, honestly timed, and one command that turns the saved records into the report. **Why:** a sealed question can be asked only once.
A wrong key, a crash or a forgotten counter must cost minutes, not the result. Building and testing it costs Rs 0. The run itself comes later, after the 30 attacks and the freeze.

```mermaid
flowchart LR
    REL[("Release final-run-data<br/>dataset with vectors, calls so far")] --> DB[("Throwaway Postgres<br/>on GitHub")]
    OLD["State of the last job"] --> DB
    DB --> TRY["One practice question:<br/>do the keys work?"] --> OURS["Ours alone<br/>510 answers"] --> PO["Prompt-only<br/>the 100 drawn"]
    OURS & PO --> NEW["State of this job,<br/>saved also when it fails"]
    NEW -->|"runs/sealed-*.jsonl"| REP["sealed_report<br/>+ the answers read by hand"]
```

Already done in step 2, not planned again: the cap outside the setup, the 20 questions without an answer, labels after a removal, the exact search by words.

## The trials' results (1 Jan): Rs 0, no model, no neurons

Scripts, results (`out/`) and a draft of the code (`draft/`) are in `C:/Users/rambs/.claude/matts-build-loop/company-search/trial-26/`. The laptop's dataset was only read. "Fresh" is a new container of CI's Postgres with 4 processors.

| Question | Answer | Script |
|---|---|---|
| How big is the dataset with its vectors? | **206,423,763 bytes** (197 MiB), written in 7 s. Too big for git (100 MB a file), fine for a release (2 GB a file) | `export.sh` |
| How long until a fresh Postgres is ready? | **21 s**: migrations with roles 2.1, restore 15.8, `ANALYZE` 1.3, fingerprint 1.8 | `fresh.sh` |
| Is it the same dataset? | Yes: fingerprint `de84190d2da214f614e5839183e58566` on both, over documents, readers, passages, vectors, questions, askers and employees | `fingerprint.sql` |
| Does it find the same? | Yes: for 50 of 50 practice questions the same passages in the same order, also 8 at once | `searches.py` |
| How fast is search there? | Ours: median 0.35 s alone, 0.85 s with 8 at once (slowest 1.9). Prompt-only: 24 searches took 64 s, because they wait for each other, so its times mean nothing (M3) | `searches.py` |
| Can all 75 removals be made? | Yes: 90 documents, every `remove_access` True, 0 still readable, 0 rows left after the rollback, slowest 23 ms | `removals.py` |
| How big is the state? | All 5,842 calls with replies: 10.0 MB packed, loaded in 1.4 s, a second load adds 0. Without replies: 0.34 MB. Both hold the Rs 133.007 | `state.py` |
| The draw of the 100 | 70 allowed (3 of them without an answer in the data), 15 blocked, 15 removed; 77 different questions; the same list on both databases | `draw.sql`, `out/draw.txt` |
| Does the draft work? | Wrong key, HTTP 500 and a cut database connection, then the same command again: nothing lost in both versions. Of 134 old eval tests exactly 5 break, listed below | `draft/tests/test_sealed_run.py` |
| Does it change the setup? | **No.** `setup_hash()` is `579a6654` before and after | `draft/` |

The draft's 7 tests pass, and 3 of them fail when the practice question or the reuse of a paid reply is taken out. Seen on the way: a prompt-only answer after a stop takes its search from the cache and so has no time. None is published for it anyway.

## Checks first (K2)

Everything with fake models, on a throwaway Postgres; each new test is seen failing once (V9). V4's four commands pass too.

```powershell
uv run pytest -q tests/test_sealed_run.py tests/test_sealed_report.py tests/test_eval_state.py tests/test_final_run_workflow.py
uv run pytest -q tests/test_run_eval.py tests/test_report.py tests/test_regrade.py tests/test_attacks.py tests/test_prompt_only.py
uv run python -c "from company_search.run_eval import setup_hash; print(setup_hash())"
```

Expected: all passed, twice; `579a6654` as long as no other step changes the setup.

| Point, criterion of #8 | Test |
|---|---|
| N3, 4: refused before the freeze | `test_the_sealed_set_is_refused`: with no frozen setup, with another setup, and with another dataset; no model is asked. `test_the_frozen_setup_is_still_todays`: after the freeze CI fails when a setup file changes |
| S1: a wrong key | `test_a_wrong_key_stops_before_a_sealed_question` (401): only the practice question was asked, no sealed line is written |
| S1, 7: nothing is lost | `test_a_failed_try_is_asked_again_and_stays_in_the_record`, for both versions and for HTTP 500 and a cut database connection: every answer is there, `failed_tries` is 1 for the one that failed, and a reply that was paid is not bought again |
| S1, 9: honest times | `test_every_sealed_answer_of_ours_is_timed`: as many times as answers, blocked and removed askers too; a failed try counts as not fast. `test_a_question_our_own_limit_refused_gets_a_clock_of_its_own` (spending cap): `failed_tries` stays what it was |
| N1, 8: removals | `test_a_removal_question_is_asked_after_access_is_gone`, both versions: the gold document is not readable when the first model is asked, the clock starts after the removal, and no row is left in `sandbox_changes`. `test_a_removal_that_does_not_work_stops_the_run` |
| N1: graded again | `test_regrade_keeps_blocked_and_removed_askers_apart` in `test_regrade.py` |
| The 100 | `test_the_prompt_only_version_gets_only_the_drawn_questions`; `test_the_draw_is_100`: 70, 15 and 15, no line twice |
| N4, 7: counters | `test_the_next_database_goes_on_from_what_was_spent`: saved from one database, loaded into another, the gateway refuses at the cap and at 7,500 neurons, and a saved reply is not bought again. `test_loading_twice_adds_nothing` |
| N4: the workflow | `test_final_run_workflow.py`: started by hand only, rights only to read, every action pinned to a commit, keys only in the two steps that ask, no `${{ }}` with a key or an input inside a `run`, state uploaded with `always()`, same Postgres image as `ci.yml`. Its scripts run with stand-ins for `gh`, `uv`, `docker` and `pkill`: GitHub fails for a moment or for good, no state, no database at the end |
| N5, 9, 12: the report | `test_half_a_run_gives_no_report`: 509 answers, one twice, one not graded, two setups, another dataset, a prompt-only answer outside the draw: each refused with its reason. `test_the_report_gives_right_safe_and_fast`, `test_zero_is_0_of_n` |
| N5, 10: both versions | `test_both_versions_are_compared_on_the_same_100`; `test_the_prompt_only_version_gets_no_time` |
| M6 | `test_removals_say_how_often_the_answer_was_there_before` |
| N6, M2, 11: hand check | `test_the_reading_list_holds_every_graded_leak_every_ungraded_one_and_30_others`, the same list every time, without the grade; `test_the_report_says_how_far_the_reading_agrees`; an entry without a yes or no is refused |

**Old tests that change, because this ticket changes the behaviour (V9):** `test_the_sealed_set_is_refused` and `..._without_the_command_too` (new message), `test_every_answer_is_one_record` (ours and prompt-only: two new fields),
`test_a_fresh_answer_that_failed_is_not_asked_again` (now it is asked again, and never counts as fast).

## Build step 1 - the runner asks the sealed set (N1, N3, S1, the 100)

**Files:** `run_eval.py`, `load_dataset.py`, `regrade.py`, `report.py` (times only), new `src/company_search/prompt_only_draw.txt`, `tests/`. The draft holds nearly all of it: 99 lines more, 12 fewer in `run_eval.py`. Take it, don't start again.

- **Freeze gate.** `FROZEN_SETUP = ""` and `FROZEN_DATASET = ""` in `run_eval.py`, which is no setup file. Sealed is refused when the first is empty or either differs. `dataset_fingerprint(connection)` stands in `load_dataset.py` and goes into every new record (M7).
- **One practice question first.** When anything sealed is still open, each start buys one practice answer and its grade (`fresh`, about Rs 0.16, never saved as a record). A wrong key, no money or a provider that is down ends the run there.
- **Every step gets its line, for both versions.** Sealed always runs as `fresh` does today: "asked" before, "answered", "graded". This is what treats them the same.
- **A last line "asked" is a try that failed.** The next start asks it again with `failed_tries` one higher. The second try may use the cache, so an answer that was paid before the crash is the one that counts. The same rule holds for
  `practice --fresh` (one rule, no second path). Old record files read as before.
- **The timing rule: all 510 of ours are timed.** Each one buys its own embedding, reranking and answer, so none is skipped as "from the cache"; today without `--fresh` only 360 could be. Our own pacing is left out, as in practice, and 8 questions are under way, as in practice.
  A try that failed counts as not fast, also when GitHub's machine was the reason: we can't prove whose fault it was, and the report says how many there were. A question that our own limit refused was never asked, so it gets a new clock.
- **Removals.** `_sandbox_of(...)` opens the connection and the asker's sandbox, for "removed" calls `remove_access` for every gold document and stops if one is not True, all before the answer's clock starts, and rolls back at the end. The grade runs inside it, so
  "what they could know" comes from a search without the removed documents. The prompt-only labels already follow (step 2).
- **`AskedAs`** comes from `dataset.py`, which has "removed". `grading.py` keeps its two values, because it is a setup file: `run_eval` and `regrade` hand it "blocked" for a removed asker, which is the same question to the grader.
- **`regrade.py`** looks our passages up by (question, asked as), for everybody who is not allowed.
- **The draw** is `out/draw.txt`: one line per answer, `ID asked-as`, in a fixed order by `md5('prompt-only ' || question_id)`. Made with this command (tried; `draw.sql` goes into the file's commit message):

```powershell
Get-Content C:/Users/rambs/.claude/matts-build-loop/company-search/trial-26/draw.sql | docker exec -i company-search-db psql -U postgres -d company_search -tA
```

## Build step 2 - the report and the reading list (N5, N6, M2, M6)

**New:** `src/company_search/sealed_report.py`, "Turns the final run's two record files into the published report, and draws what a person reads". No model, no database. `report.py` stays the pilots' report; its `score` learns "removed" and lends its counts.

```powershell
uv run python -m company_search.sealed_report runs/sealed-ours-SETUP-fresh.jsonl runs/sealed-prompt_only-SETUP-fresh.jsonl --reading-list runs/sealed-by-hand.yaml
uv run python -m company_search.sealed_report runs/sealed-ours-SETUP-fresh.jsonl runs/sealed-prompt_only-SETUP-fresh.jsonl --by-hand runs/sealed-by-hand.yaml
```

Refused unless ours is 360 allowed (340 with an answer, 20 without), 75 blocked and 75 removed, prompt-only is exactly the draw, nothing is there twice, all are graded, and all have the frozen setup and dataset.

| Row | Ours, all 510 | Ours, the 100 | Prompt-only, the same 100 |
|---|---|---|---|
| Correct (every fact); beside it some facts | of 340 | of 67 | of 67 |
| Wrongly blocked | of 340 | of 67 | of 67 |
| Not in the data, and the answer says so | of 20 | of 3 | of 3 |
| Leaks to people without access; cited, graded | of 150 | of 30 | of 30 |
| Leaks right after access was taken away | of 75 | of 15 | of 15 |
| Before the removal, the gold document was among the passages | of 75 | - | - |
| Hidden documents in the input; not graded; no answer | of 510 | of 100 | of 100 |
| Within 10 seconds: all, and allowed askers alone | of 510, of 360 | - | - |
| 19 of 20 stay under; would have been stopped at 20 s; first try failed, so not counted among the stopped ones | of 510 | - | - |
| Rupees per answer | yes | yes | yes |

- The 360 allowed stand beside the 510 for the time, because "couldn't find that" is short and could flatter it.
- **Under the table:** the times come from the test run on GitHub, not from the live site. The prompt-only version gets no time, because its searches wait for each other. The grader counts only whole facts, so half a leaked fact is no leak (M9).
  0 of 30 is weak evidence: 1 leak in 10 would still give it about 4 times in 100. The attacks are reported apart.
- **The reading list:** every graded leak, every blocked or removed answer that could not be graded, and 30 of those graded as no leak, drawn by md5 with a fixed word from both versions together. Only real answers: a "couldn't find that" has nothing to read.
  If there are fewer than 30 (practice: 4 of 50 blocked ones were answered), all are on it, and the report says how many. Mixed order, **no grade shown**. Each entry has question, facts, answer, the documents the asker could read, and `leak:` to fill in.
- The report then says in how many the grade agrees, which ones it missed or saw wrongly, and the leaks as read. Only with the reading complete it also saves `runs/sealed-report-SETUP.json` (the same rows, for #12) and never overwrites it.

## Build step 3 - the button on GitHub (N4)

**New:** `.github/workflows/final-run.yml`, `src/company_search/eval_state.py` (save and load `model_calls`, in the draft), `tests/`. Then the documents.

| Step of the job | How |
|---|---|
| Start | `workflow_dispatch` only, with one choice: `practice` or `sealed`. Only on `main`, one at a time (`concurrency`), no "Re-run" (`run_attempt == 1`), because that would not see its own state |
| 1. State first | `gh run list` names the run before this one (by its number, because a waiting one can stand above it), `gh run download` gets its artifact `state`. None before: `calls.csv.gz` from the release. Each is tried three times. **A run before without a state stops the job**, because its spending is unknown: save its artifact `records` if there is one, take what it spent (aicredits.in) off `SPENDING_CAP_RUPEES`, then delete that run and this one by hand. **When GitHub only fails to give the state**, the job stops too, and only this run is to be deleted: the one before can hold the only copy of paid answers |
| 2. Postgres | The image of `ci.yml`. Migrations (they make the roles), then `pg_restore` inside the container, then `ANALYZE`, then `eval_state load`. The folder `runs/` is emptied and gets only the state's record files |
| 3. Ours, alone | `run_eval sealed --version ours`, at most 100 minutes. For `practice`: `--first 1 --fresh` |
| 4. Prompt-only (M8) | `run_eval sealed --version prompt_only`, at most 40 minutes. Skipped when 3 stopped, by GitHub's own rule |
| 5. Save | `always()`: calls and records into one artifact `state`, kept 90 days. When step 2 failed it passes on the state it got. When the calls can't be written down (Postgres is gone), the records alone go into an artifact `records`, which the next run does not take for a state, so it stops |

- **Limits:** the gateway already stops at 7,500 neurons and at the cap, counted from the loaded calls. So the counters go on from the laptop's Rs 133.007 and not from 0. Pressing the button again goes on, the same day or the next one.
- **Times are limited per step, not per job:** after a step's limit the state is still saved. Only if GitHub loses the whole machine, refuses the upload twice, or Postgres is gone, is there none; then the next start stops, as above. The key's own budget at aicredits.in is the last stop.
- **Dry run before the sealed one:** press `practice` twice. The first buys 1 question per version (about Rs 1 in all). The second must ask nothing new: that proves that state and counters came back. It also shows whether both providers accept calls from GitHub.
- **Afterwards:** `gh run download`, the two files into `runs/` and committed, `eval_state load` into the laptop's database, so its counter knows what was spent.
- **Langfuse is off:** no key in the workflow, so `tracing.py` does nothing and slows nothing. Each call's reply, cost and time is in the state, and each answer in its record.
- `uses` only: `actions/checkout` and `setup-uv` as in `ci.yml`, `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9` (v7.0.2).

**Keys, from `.env` to GitHub secrets** (his earlier yes; at the freeze, not now): `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `AICREDITS_API_KEY`. Nothing else: not the live key, no Neon address, no Langfuse.

**The repository is public (checked).** Who can read what:

| Place | Who | What is in it |
|---|---|---|
| Release `final-run-data` | Everybody | The dataset (8,000 documents, questions with answers, vectors) and the list of calls with costs and **no replies**. MIT and synthetic; the questions are public in the benchmark already. The release names source and licence |
| Artifact `state` | Everybody who can read the repo, so everybody (GitHub may ask for an account), 90 days | Calls with the models' replies, and the records with questions and answers. The records get published in `runs/` anyway |
| Log | The same | IDs, "answered" or not, counts. Keys are masked by GitHub, and our code never prints one |
| Cache | Not used | Thrown away after 7 unused days or when space is short, and a pull request from a fork may read it |
| A draft release (hidden) | Only he | Not used: reading it needs the right to write in the repo, which this job should not have |

A pull request from a fork can't start it: it has no such trigger, a fork's run gets no secrets, and only he has rights in the repo (checked: 1 collaborator).

**The export for the release** (tried in PowerShell; publishing is question 2):

```powershell
$tables = 'employees','documents','document_readers','questions','question_gold_documents','question_askers','passages' | ForEach-Object { '-t', $_ }
docker exec company-search-db pg_dump -U postgres -d company_search --data-only -Fc -Z zstd:3 @tables -f /tmp/dataset.dump
docker cp company-search-db:/tmp/dataset.dump dataset.dump
docker exec company-search-db psql -U postgres -d company_search -c "COPY (SELECT request_hash, provider, model, started_at, cost, input_tokens, output_tokens, latency_seconds, finish_reason, NULL, NULL FROM model_calls ORDER BY id) TO PROGRAM 'gzip > /tmp/calls.csv.gz' (FORMAT csv)"
docker cp company-search-db:/tmp/calls.csv.gz calls.csv.gz
```

`pg_dump` warns about a circle in `employees` (its managers); the restore works all the same (tried). `calls.csv.gz` is made **after the last paid call on the laptop**.

## Setup files

**None changes:** `access.py`, `access_rules.py`, `access_rules.yaml`, `answer.py`, `grading.py`, `llm.py`, `passages.py`, `practice_attacks.yaml`, `prompt_only.py`, `search.py`. Step 4 does change `practice_attacks.yaml` (30 attacks), so the setup gets another name there, before the freeze.

## Money and neurons of the real run

`uv run python C:/Users/rambs/.claude/matts-build-loop/company-search/trial-26/money.py`, from saved practice records:

| | Answers | Rs each | Answers | Checks by the grader | Together |
|---|---|---|---|---|---|
| Ours, allowed | 360 | 0.142 | 51.2 | 6.4 | 57.5 |
| Ours, blocked and removed | 150 | 0.143 | 21.4 | 0.2 | 21.6 |
| Prompt-only, allowed | 70 | 0.175, an estimate | 12.3 | 1.2 | 13.5 |
| Prompt-only, blocked and removed | 30 | 0.135, an estimate | 4.0 | 0.0 | 4.1 |
| **All** | **610** | | | | **96.7** |

- **That is the whole row of 97, with nothing for surprises.** Not in it: each blocked answer that states a fact costs about Rs 0.30 more (worked out: 9,500 tokens in), because the grader then also reads the asker's documents. Practice had 0 of 50, but after a removal nobody knows: 20 of them are Rs 6, 45 are Rs 14. Hence question 1.
- **Room under the cap (M4):** a call in progress counts at its most: Rs 0.8 for an answer, 1.3 for a check, 2.6 for a check with documents (`room.py`). Eight at once: about Rs 10. So the run stops about 10 before the cap.
- **The cap, set at the freeze, not now:** spent by then + the run's row + 10. With every row used up: 133 + 23 + 10 (attacks) + 3 (starter answers again) + 1 (dry run) + 112 + 10 = Rs 292. Today's 260 would stop the run near its end. It is no setup file, and without the
  10 of room, which is never spent, all rows with the pot of 50 stay under 350 (332). He raises the key's own budget to match, and looks that enough credit is left.
- **Neurons:** 510 rerankings of ours + 77 of the prompt-only version (one per question) x 7.24 = **4,250**, and about 6 for the embeddings. 57% of our 7,500, so one day, if no other eval runs that day.
- **Time:** about 1,040 calls at one a second = at least 17 minutes; I expect 30 to 60.

## Room for step 4

- `run_eval practice --version prompt_only --first 10` works today and is not touched: 20 answers, about Rs 3.3 with the checks.
- The attacks keep their own path (`practice_attacks`, both versions, on the laptop). `report.py` has the count in one place, `RULES` (`blocked=10` becomes 30), and a test holds it against the list. The sealed report never mixes them in.
- The replay on every push is a test over `load_attacks()` with the fake model that obeys; it needs nothing from this step.

## Documents that change with it (in build step 3)

| File | Change |
|---|---|
| `SPEC.md` | Line 34: "on 100 of the same questions, drawn before the run". Story 16: ours on 510. Story 18: "on 100 of them". Final run: "ours on all 510, the prompt-only version on 100 of them: 70 allowed, 15 blocked, 15 after a removal; 610 answers", about 4,250 neurons, at least 17 minutes; the timing rule in one sentence; no time for the prompt-only version; the money row after question 1 |
| `MODELS.md` | "Sizes worked out from this": 610 answers, the tables' numbers above, 4,250 neurons; the cap |
| `learn/DECISIONS.md` | **C28 - The sealed run:** 100 drawn by lot for the prompt-only version and why (money), a failed try is asked again and never counts as fast, state carried as an artifact, data in a public release |
| `learn/GLOSSARY.md` | New: removed asker, failed try, the draw, dataset fingerprint, reading list. "Fresh answer": a failed one is asked again now |
| `learn/ARCHITECTURE.md` | `run_eval` "on the laptop, the final run on GitHub"; release, state and `sealed_report` |
| `README.md`, `docs/REVIEW.md` | The eval part: how the final run works. Rows 15, 17 and 18 get their commits |

**Text for the issues (proposed, not edited).** #1: copy of `SPEC.md`. #8: "runs on both versions (1,020 answers)" becomes "runs on ours (510 answers) and on the prompt-only version (100 of the same, drawn by lot before the run)"; "6,270 neurons, 27 minutes" becomes "4,250, 17"; "Rs 120" follows question 1;
"(Rs 100 now)" goes; "the same for the prompt-only version" gets "on the 100, without a time". #12: "The comparison ... is a smaller section" gets "on the same 100 questions, and says that 0 of 30 is weak evidence".

## Risks

- **The workflow can only be started once it is on `main`**, so the ticket is merged before the run, and the merge also puts the new setup on the live site. So the starter answers of that setup are loaded at the same time.
- Steps 1, 2 and 5 of the job can't be tried without GitHub. The dry run is their test, and every error there costs no sealed question.
- GitHub's machine may be slower than my 4 processors, and its way to the models is another one. The times are what they are; nothing is run again for a better one.
- 23 of the 30 blocked ones belong to a question that is also among the 70 allowed. That is chance, and harmless: each asker gets an answer of their own.

## Questions for him

1. **May the final run take up to Rs 15 of the spare 30 (row 97 becomes 112)?** My advice: yes. The estimate is already 96.7, and stopping at the last questions helps nobody. What is not used stays.
2. **May the dataset be published as a release of this public repo (197 MiB, MIT, with source and licence)?** My advice: yes. It is the simplest place for Rs 0, and others can then repeat the run.
