# Domain Docs

How the engineering skills should consume Company Search's domain documentation. Single context: one glossary, one
decision log, both under `learn/` (not the skills' default root `GLOSSARY.md` and `docs/adr/`).

## Before exploring, read these

- **`learn/GLOSSARY.md`**: domain terms, each with an example. This is the glossary; there is no root `GLOSSARY.md`.
- **`learn/DECISIONS.md`**: decisions `C1`, `C2`, ... (short forms of portfolio decisions D68-D72 in
  `C:\My-Portfolio\DECISIONS.md`). This is the ADR log; there is no `docs/adr/`. Read the decisions that touch the
  area you're about to work in.

When `/domain-modeling` (or a skill that calls it) adds a term or records a decision, write it into these files in
their existing format: a table row in `learn/GLOSSARY.md`, the next `## Cn - ...` entry (Chosen / Given up /
Interview) in `learn/DECISIONS.md`. Don't create `GLOSSARY.md` or `docs/adr/`.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the
term as defined in `learn/GLOSSARY.md` (e.g. "leak", "wrongly blocked", "gold document", "prompt-only version").
Don't drift to synonyms the glossary avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project
doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag decision conflicts

If your output contradicts a decision in `learn/DECISIONS.md`, surface it explicitly rather than silently overriding:

> _Contradicts C1 (permissions follow the source), but worth reopening because..._
