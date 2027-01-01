# Company Search

Portfolio project 04: search with AI answers over a fictional company's email, chat and documents (EnterpriseRAG-Bench,
MIT, synthetic), where each employee gets answers only from what they may read. Headline: right, safe and fast on 510 questions,
with "take away access" as the live proof. The same system with the rules only in the prompt is a smaller comparison (C15).

## Hard rules

1. Money: only prepaid aicredits.in credit, at most Rs 350 in all, spent once (C17): no card, no auto top-up, nothing paid every
   month. Small models only: Claude Haiku 5.5 answers. Everything else stays Rs 0. Ask before anything else costs money.
2. Real model calls only within the rows of SPEC.md's money table; ask before passing any row. On Cloudflare's free plan, at most
   75% of the daily limit.
3. Real numbers only: every number comes from a saved run and the command that produced it. Wrongly blocked answers are
   published next to leaks. Never claim "unhackable".
4. No feature outside `SPEC.md`. If the spec looks wrong, say so and wait.
5. No laptop run over ~10 minutes; long runs go to GitHub Actions (P10).
6. Never copy code from codeforstartups or redwood-clearance (neither has a licence).
7. Update `PROGRESS.md` after every finished step, before replying.

## Map

| File | What's in it | Read when | Don't load unless |
|---|---|---|---|
| `PROGRESS.md` | Where the work is, open questions, next step (private, gitignored) | `resume`, every session start | - |
| `SPEC.md` | What to build (GitHub issue #1 mirrors it; edit here first) | Planning or building any ticket | - |
| `CODING_STANDARDS.md` | How code is written and proven; permission rules in section P | Before writing or reviewing code | - |
| `docs/HOW-IT-WORKS.md` | The long description: the data and who may read what, how to build it, each part, the pilots, the final run, the tests (was the README until #12) | How a part works, or a change to what it describes | Otherwise |
| `docs/RESEARCH.md` | Checked facts: dataset, permissions data, limits, Munito terms, Neon Auth tokens | `/to-spec`, data, login or model work | Otherwise |
| `docs/REVIEW.md` | The review before the freeze: findings, and where each was fixed | Security questions, the results page | Otherwise |
| `docs/DESIGN-REFS.md` | His two style references and the agreed direction | The design ticket | Not touching the UI |
| `MODELS.md` | Models, free limits, measured numbers | Touching `llm.py` or any model call | Not touching models |
| `SETUP.md` | Steps only he does: keys, accounts, repo | He is setting something up | Building code |
| `NOTES.md` | Running log: what was tried, what did not work | Writing up results | Routine coding |
| `learn/DECISIONS.md` | Decisions C1.. (short forms of portfolio D68-D72) | Making or explaining a choice | - |
| `learn/GLOSSARY.md` | Domain terms with examples | Naming anything (L1) | - |
| `learn/ARCHITECTURE.md` | One Mermaid diagram of the system | Ticket plans, adding a part | Small fixes |
| `learn/plans/` | Saved slice plans | Writing the next plan | Otherwise |
| `learn/LEARNING.md`, `INTERVIEW.md` | Quiz answers; likely interview questions | Ship gate, `drill` | Building |
| `C:\My-Portfolio\CLAUDE.md` | Portfolio-wide rules: learning loop, ship gate, data ethics, schedule | Slice steps, ship gate | Routine coding |
| `C:\My-Portfolio\DECISIONS.md` D68-D72 | Full grill decisions | A short form in `learn/DECISIONS.md` is unclear | Otherwise |

## Agent skills

### Issue tracker

GitHub Issues on `ShreyasReddy77/company-search-rag`, via `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context, living in `learn/GLOSSARY.md` and `learn/DECISIONS.md` (no root `GLOSSARY.md` or `docs/adr/`). See `docs/agents/domain.md`.
