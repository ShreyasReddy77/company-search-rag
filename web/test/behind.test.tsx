import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { Citation } from "../app/api";
import { BehindTheAnswer, type Found } from "../app/behind";

const EMAIL: Citation = { name: "D1", document_id: "email", title: "Intro: Priya", source: "gmail" };
const PAGE: Citation = { name: "D2", document_id: "page", title: "Weekly status", source: "confluence" };
const LAURA: Found = {
  name: "Laura",
  documents: 1907,
  citations: [EMAIL],
  behind: {
    given: [
      { ...EMAIL, by_words: 1, by_meaning: 3 },
      { ...PAGE, by_words: null, by_meaning: 12 },
    ],
    held_back: [],
  },
};
const CONNOR: Found = {
  name: "Connor",
  documents: 1,
  citations: [],
  behind: { given: [], held_back: [{ title: "Intro: Priya", source: "gmail" }] },
};
const read = (...found: Found[]) =>
  renderToStaticMarkup(<BehindTheAnswer found={found} />)
    .replace(/<p>|<\/(li|p|h3|ol)>/g, "|")
    .replace(/<[^>]*>/g, "")
    .split("|")
    .filter(Boolean);

test("behind the answer: the steps, what the model was given with its places, and what was held back", () => {
  const [searches, order, model, ...lists] = read(LAURA, CONNOR);
  assert.equal(
    searches,
    "Two searches, one by words and one by meaning, look only at what the employee may read: 1,907 documents for Laura, 1 document for Connor.",
  );
  assert.match(order!, /second model/);
  assert.match(model!, /model that answers/);
  assert.deepEqual(lists.filter((line) => !line.startsWith("The same search")), [
    "Laura: 2 documents went to the model",
    "Email: Intro: Priya cited",
    "By words: place 1. By meaning: place 3.",
    "Confluence: Weekly status ",
    "By words: not found. By meaning: place 12.",
    "Connor: the search found nothing",
    "Nothing was held back from Laura",
    "Held back from Connor",
    "Email: Intro: Priya",
  ]);
});

test("for an own question nothing is said about held-back documents, or about how many could be read", () => {
  const own = { ...LAURA, documents: null, behind: { ...LAURA.behind, held_back: null } };
  const lines = read(own);
  assert.match(lines[0]!, /may read\.$/);
  assert.doesNotMatch(lines.join(), /held back|saved in advance|without access rules/i);
});
