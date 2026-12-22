# Slice 01 - The dataset: documents, access rules, question sets (#2)

**What:** one command turns the benchmark's zip into 8,000 documents, a list of who may read each one, and the practice
and sealed question sets, loaded into Postgres. Same seed, same result. No model is called.
**Why:** every leak number later is only as good as this list of who may read what.

```mermaid
flowchart LR
    Z["Benchmark v1.0.0<br/>zip, checksum pinned"] --> P["Read documents<br/>source, folder, email people"]
    D["Employee directory<br/>167 people, 15 teams"] --> A
    R["access_rules.yaml<br/>everything WE assigned"] --> A["Who may read it"]
    P --> A
    P --> S["Slice: 722 gold + 3,639 lookalikes<br/>+ 3,638 random + 1 planted = 8,000"]
    A --> Q["Practice 50, sealed set"]
    S --> DB[("Postgres")]
    A --> DB
    Q --> DB
```

## The three checks (trial scripts, 22 Dec; the build recomputes them)

| Check | Result |
|---|---|
| Emails list From, To, Cc | Yes: From and To on 58 of 58 gold emails and 4,990 of 5,000 random ones, once literal `\n` text is turned into line breaks (without that, 22% look like they have no To). Addresses vary, so people are matched by name |
| Folder paths | Yes, in the release zip. Exception: personal Drive notes (`users/`) do not say whose they are |
| Questions nobody may fully read | 80 of 500: 61 need documents from several teams, 19 need a single document, a personal Drive note |

**What it does to the counts:** 500 = 390 usable + 80 nobody may read + 20 with no answer in the data + 10 "high level" with
no source document named. Minus 50 for practice, the allowed set is about **360, not 450**. The 150 blocked stay.
Restricted labels may lower it a little more.

## Options

| Part | Option | Good | Bad | Chosen? |
|---|---|---|---|---|
| Store access | One row per document and employee who may read it | Both locks ask one simple question | A few hundred thousand rows (estimate) | Yes |
| | Store the rules, work it out in each query | Fewer rows | The rule is written twice, in code and in SQL | |
| Find lookalikes | SQLite full-text search (in Python already) | Real BM25, no new dependency | Big temporary index; time not measured | Yes |
| | A BM25 package | Faster to query | A dependency for one step | |
| Database changes | Numbered `.sql` files and a short runner | Readable | No automatic undo | Yes |
| | Alembic | Standard tool | Needs SQLAlchemy, which we don't use | |
| Test database | Docker `pgvector`, same image in CI | Real Postgres (V2) | Docker must be running | Yes |

New dependencies: `psycopg` (talks to Postgres), `pyyaml` (reads the directory), `pydantic` (checks the files' shape).

## Assumptions: say if any is wrong

1. **One owning team per folder**, except finance-and-legal (both teams) and go-to-market (Sales and Marketing).
   Letting the four technical teams share everything would save only 9 questions and make access less strict.
2. **Personal Drive notes are readable by nobody**, because the data does not name an owner. They stay in the slice:
   the prompt-only version can still leak them.
3. **The mailbox owner can read an email** even when not in its From, To or Cc (3 of 58 gold emails). Anyone on one message
   of a thread can read the whole thread, because the file is one document.
4. **The 10 "high level" questions are left out:** with no source document we can't say who may read the answer.
5. **Restricted** = owned by People, Finance, Legal or Security and the title has a word from a fixed list (pay, offer,
   salary, headcount, termination, budget, breach...). The list is settled in the build, before any model runs.
6. **Cast:** engineer Connor O'Brien, sales Avery Johnson, People Kimberly Park, Finance Laura Bennett, plus the
   contractor. The first four are real directory names with mailboxes. On the hiring-freeze email only Laura is a reader;
   on the competitor-discount email Avery and Connor are.
7. **Four document IDs appear twice** in different folders. Only one is gold (`dsid_6df52fdb...`): we use its
   `misc-requests` copy, the one that has the benchmark's answer (corrected in the build; the plan said
   `internal-support`); IT owns both, so access is the same. The other three IDs are never picked.

## Checks first (K2)

- `test_same_seed_gives_same_slice`, `test_slice_has_all_gold_and_8000_documents`, `test_planted_email_is_in_slice`
- `test_email_readable_only_by_people_on_it_and_mailbox_owner` (escaped line breaks and first-name addresses included)
- `test_slack_and_folders_follow_owning_team`, `test_handbook_and_general_channels_readable_by_all_employees`
- `test_restricted_only_owning_team_managers`, `test_contractor_reads_only_shared_not_handbook`, `test_nobody_reads_everything`
- `test_practice_and_sealed_share_no_question`, `test_allowed_asker_reads_all_gold`, `test_blocked_asker_reads_no_gold`,
  `test_unreadable_questions_are_counted`
- Tests use a tiny hand-made benchmark; the real build prints the same counts and they go in the README.
