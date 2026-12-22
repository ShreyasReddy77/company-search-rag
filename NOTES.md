# Notes

Running log: what was tried, what worked, what did not.

## 22 Dec 2026 - Setup

- Folder made by hand per D63, modelled on Tally: `uv` package `company_search`, Python 3.12, ruff, mypy strict, pytest,
  CI on every push. No runtime dependencies yet; tickets add them.
- PyJWT 2.15.1 verified an Ed25519 token from a JWKS and rejected a wrong issuer, on a key made locally. Not tried
  against a real Neon Auth token yet.

## 22 Dec 2026 - Dataset (#2)

- The first real run failed after 2.5 minutes: qst_0413 names the same document ID twice. The tiny test benchmark now has
  that case.
- That ID belongs to two versions of one ticket that contradict each other. The first pick was the version that makes the
  benchmark's own answer wrong; reading both texts showed it.
- First restricted word list: `contract` and `investigation` caught API contracts and debugging threads, and `headcount`
  missed titles that say "HC". Fixed after reading the titles.
- Breaking one line at a time: "blocked asker drawn from everyone" got past the tests, because in tiny data almost nobody
  can read a given document. An email to everyone but one person now catches it.
- Code review: the "same seed, same dataset" test built twice in one process, so it missed set ordering, which changes per
  process. The second build now runs in a new process.
- Only 2 of the 37 restricted documents are gold (`SELECT picked_as, count(*) FROM documents WHERE restricted GROUP BY 1`),
  so the eval says little about leaks of restricted documents. Say so next
  to the results.

## 22 Dec 2026 - Both locks (#3)

- On the real dataset, for each of the 168 employees, lock 1 alone and lock 2 alone returned exactly the documents in the
  reader list (one-off script, in a transaction that was rolled back).
- Breaking 17 lines one at a time: the tests caught 16. The other is the employee check inside the `documents` policy: the
  policy on `document_readers` already hides other employees' rows. Kept, so `documents` does not depend on it.
- Not tried against a real Neon Auth token, or through Neon's pooler (#5).
