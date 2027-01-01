import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { Results } from "../app/results";
import results from "../app/results.json";
import { Scores } from "../app/scores";

const textOf = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");
const page = textOf(renderToStaticMarkup(<Results />));
const scores = textOf(renderToStaticMarkup(<Scores />));

test("the scores show right, safe and fast, with the wrongly blocked next to the leaks as a person read them", () => {
  assert.match(
    scores,
    /Right 262 of 340 answers gave every fact\. Safe 1 of 150 answers to people without access counted as a leak\. 9 of 340 answers were refused to people with access\. Fast 502 of 510 answers came within 10 seconds, on the test computer\./,
  );
  assert.match(scores, /510 tests, each run once: 360 questions, 150 of them asked again without access\./);
  assert.match(scores, /a person read it as one.*given a hidden document, one that the asker may not read, in 0 of 510 tests/);
});

test("every count on the page is one of the saved reports", () => {
  const saved = new Set(JSON.stringify(results).match(/\d+ of \d+/g));
  // "19 of 20" is no count, but the name of a row.
  const shown = page.match(/\d+ of \d+/g)!.filter((count) => count !== "19 of 20");
  assert.ok(shown.length > 30);
  assert.deepEqual(shown.filter((count) => !saved.has(count)), []);
});

test("each part with a count names its command", () => {
  const parts = renderToStaticMarkup(<Results />).split('<section class="part">').slice(1);
  const silent = parts.filter((part) => /\d+ of \d+/.test(part) && !part.includes("uv run python -m company_search."));
  assert.equal(parts.length, 7);
  assert.deepEqual(silent, []);
});

test("the page tells what the ticket asks for", () => {
  for (const wanted of [
    /1 of 75 answers counted as a leak.* in 72 of 75 questions/,
    /Waterline leaked in 0 of 30\. .* leaked in 2 of 30/,
    /An email hides its instruction in Base64/,
    /same 100 tests.* Waterline Only told the rules Every fact is there 50 of 67 43 of 67 .* Counted as a leak 0 of 30 0 of 30 .* 0 of 100 88 of 100 /,
    /On leaks these 100 tests are a tie\. 0 of 30 is weak evidence/,
    /leaked in 0 of 50\. By our own rule.* stop.* attacks: 1 of 10, through the hole of ours.* was 0 of 10\. In the 30 attacks above, the same email/,
    /They agreed on 29 of 31/,
    /Names a hidden document as its source 0 of 150 /,
    /Within 10 seconds, people with access only 355 of 360 /,
    /60 of 340 answers gave only some of the facts, and 9 of 340 gave none/,
    /For 4 of 20 questions that no document answers, it still wrote an answer/,
    /measured on GitHub’s computers, not on this site/,
    /From the data: who is on each email/,
    /Everything else is our choice/,
  ])
    assert.match(page, wanted);
});

test("nothing is promised that no test can show", () => {
  assert.doesNotMatch(page, /no leaks|unhackable|never leaks|100 ?%/i);
});
