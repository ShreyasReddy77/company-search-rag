# The review before the freeze (31 Dec 2026)

One review of the whole project and its security, before the 30 attacks and the final run. The findings were written down and committed
first. The fixes came after, and the last column says where each one is.

- **Reviewed:** commit `1424bd1`, the code that was live on that day.
- **By whom:** AI reviewers (Claude), not people and not a security company. Three of them, each with one task: attack it, compare it with
  [`SPEC.md`](../SPEC.md), compare it with [`CODING_STANDARDS.md`](../CODING_STANDARDS.md).
- **How:** they read the code, attacked the API on a laptop with stand-ins for the models, ran the tests, and repeated what they claimed
  with small scripts where they could. No paid model call, and nothing was sent to the live site or its database.

**Result:** no way was found to read a hidden document, another visitor's notes or changes, or a secret. That is what these reviewers
found, not a proof. One fault can hold up the site for seconds (1). Most of the others would have made the numbers of the final run wrong
or unfair.

## Findings

Medium: can hold up or stop the site, or make a published number wrong. Low: small, or needs something unlikely.

| | Finding | How bad | Fixed in |
|---|---|---|---|
| 1 | **Checking an answer can take far too long.** False citations inside each other are taken out layer by layer. A made-up reply of 8,008 characters took 21 seconds, past the promised stop at 20, and other visitors waited up to 2.7 seconds meanwhile. Not shown: that the real model can be brought to write such a reply | Medium | `342ec5f`, and `28fb0ef` after it, because the check of the fixes found a second text that stayed slow: a reply that is longer than 12,000 characters, or still changes after 3 rounds, becomes "couldn't find that" |
| 2 | **The audit log has no size limit.** Requests that no daily cap counts add rows, and no row is ever deleted, so somebody patient could fill the free database. Then nothing that writes would work | Medium | Open: filling what is free takes about a million requests. Planned, not done yet: a rate limit in Vercel's firewall, which would hold back one address, but not many at once |
| 3 | **A note is limited in characters, not in bytes.** With rare characters the most that one answer could cost doubles, from Rs 0.56 to Rs 1.14 by our own upper estimate. The cap on all the money holds | Low | Open: a limit in bytes also changes the page and what it promises |
| 4 | **The build steps on GitHub are named by version, not by exact commit,** and the file does not say that it only needs to read | Low | `e2177d0` |
| 5 | **No test looks at the page's own content security policy.** By hand it was right | Low | `7406554` |
| 6 | **The labels of the prompt-only version don't know that access was taken away.** They would tell the model that the asker may still read the document, and its answer would count as a leak: unfair to the version we compare with | Medium | `1d94479` |
| 7 | **The spending cap of the test runs is part of the frozen setup.** Raising it in the middle of the final run would count as a new setup, and paid answers would be bought again | Medium | `803ac66` |
| 8 | **Questions without an answer in the data count as wrong and as wrongly blocked** when they are rightly answered with "couldn't find that". Up to 20 in the final run. No published number is touched: the practice questions have none | Medium | `2d84a1a` |
| 9 | **The search by words is not always the same.** Two passages with equal scores can swap places from one run to the next | Low | `a3b6886` |
| 10 | **An answer without any text can count as correct,** if a question's facts were all rules such as "The answer must not ...". No question in the data is like that, so no published number is touched | Low | `2d84a1a` |
| 11 | **Two helpers that decide who asks and how an answer is graded are not in the list of frozen files,** so a change there would not show | Low | `97fc836` |
| 12 | **A test depends on the clock.** It counts the readers of all notes, and an older test's note may be cleaned up in between | Low | `6bd47af` |
| 13 | **Two wrong numbers in the documents:** the number of browser tests in the README, and a cost query in the notes that has no end date | Low | `b372242` |
| 14 | **Limits are written twice,** in the page and in the server, and no test compares them | Low | `01dbec0`: a test compares them |
| 15 | **A provider's error in the final run loses questions of our version for good,** and those of the prompt-only version not | Medium | `795b972`: a question that failed is asked again, and its record counts the failed tries |
| 16 | **The prompt-only version in its present form was never tried with the real model.** A mistake seen only after the freeze would spoil the comparison | Medium | `075b5cb`: tried before the freeze on ten practice questions, each asked by somebody with and somebody without access (cost: [`MODELS.md`](../MODELS.md)) |
| 17 | **Parts of the final run are not built yet:** asking right after access is removed, the check that the setup is frozen, the run on GitHub, its report, and drawing the answers that a person reads | Known, not a fault | `c519b86`, `a81b391`, `a7407d2` and `977a00c`: built, and run once on GitHub on 1 January 2027 (`b22ed74`) |
| 18 | **A blocked answer whose grade can't be read may hide a leak.** Every such answer has to be read by a person | Low | `a7407d2`: each one is on the list of answers that a person reads |

## Looked at and found in order

- **Access:** the one rule stands in every query on documents and passages, and every document behind an answer is checked again before it is shown.
- **The database's roles:** neither of the site's two can get around the second lock. The three functions with more rights can be run only by the site and the owner.
- **Sign-in and visitors:** 9 odd tokens were all refused, 4 forged cookies all ignored. Broken requests get a plain error and leave nothing in the log.
- **The page:** answers, titles and documents are shown as text only. Its policy can't be replaced from outside.
- **Secrets:** none of the real ones is in the git history or in what the browser gets.
- **Packages:** no known hole in the Python or npm packages on that day.
- **Caps and money:** many questions at once don't pass the daily caps or the pot, and the dearest search counts against them too.
- **The sealed questions:** on that day none had been sent to a model, and no text of one was in the repo.

## Not checked

- The live site itself, the rights on the live database, and the parts that Vercel and Neon Auth do.
- Whether the real model repeats the text of finding 1, and what the notes of finding 3 really cost.
- PDFs that attack the browser: the code was read, nothing was tried.
- All of the page's code against the spec, and the tests one by one.
- The access rules against every document they were made for.
