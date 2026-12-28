import assert from "node:assert/strict";
import { test } from "node:test";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { type Answer, ApiError } from "../app/api";
import type { Reply } from "../app/conversations";
import { Asked } from "../app/own-question";
import { press } from "./press";

const FOUND: Answer = {
  question: "Who?",
  outcome: "answered",
  text: "Hannah did [D1, D3].",
  citations: [
    { name: "D3", document_id: "third", title: "Notes", source: "fireflies" },
    { name: "D1", document_id: "first", title: "Intro", source: "gmail" },
  ],
};
const NOT_FOUND: Answer = { question: "Who?", outcome: "not_found", text: "I couldn't find that.", citations: [] };
// The API's own sentences, with what its `Retry-After` says about asking again.
const STOPPED = new ApiError("This could not be answered within 20 seconds. Please ask again.", 503, true);
const CAP = new ApiError("You have used your 10 answers for today. A question to both employees uses two. Please come back tomorrow.", 429, false);
const POT = new ApiError("The money for visitors' own questions is used up. No new questions can be answered.", 503, false);
const GONE = new ApiError("Conversation not found.", 404, false);

// The API may have saved the answer before the connection broke.
const LOST = new ApiError("The site can't be reached.", 0, true, true);

function show(replies: [Reply, Reply], { next = undefined as [Reply, Reply] | undefined, isAnsweredAbove = true, did = [] as string[] } = {}): ReactNode {
  return (
    <Asked
      number={2}
      question="Who?"
      replies={replies}
      next={next}
      pair={["finance", "engineer"]}
      names={["Laura Bennett", "Connor O'Brien"]}
      isAnsweredAbove={[isAnsweredAbove, isAnsweredAbove]}
      onAskAgain={(place) => did.push(`ask ${place}`)}
      onStartAnew={() => did.push("start anew")}
      onOpen={(role, cited) => did.push(`open ${cited.document_id} as ${role}`)}
      onBehind={(place) => did.push(`behind ${place}`)}
    />
  );
}

/** Both columns as a visitor reads them. */
const read = (node: ReactNode) =>
  [...renderToStaticMarkup(node).matchAll(/<div class="reply".*?>(.*?)<\/div>/g)].map(([, column]) =>
    column!.replace(/<\/(p|button|li)>/g, " | ").replace(/<[^>]*>/g, "").replaceAll("&#x27;", "'").trim(),
  );

test("every state has its own words, and only its own column shows it", () => {
  const waiting = "Searching and reading. Usually under 10 seconds, stopped after 20. |";
  assert.deepEqual(read(show(["waiting", NOT_FOUND])), [waiting, "I couldn't find that. |"]);
  assert.deepEqual(read(show([STOPPED, "waiting"])), [`${STOPPED.message} | Ask again |`, waiting]);
  const [cap, pot] = read(show([CAP, POT]));
  assert.equal(cap, `${CAP.message} | The question at the top still works. |`);
  assert.equal(pot, `${POT.message} | The question at the top still works. |`);
  assert.deepEqual(read(show([GONE, FOUND])), [
    "Conversation not found. | New conversation |",
    "Hannah did1 | 3 | . | Meeting notes: Notes |  | Email: Intro |  |",
  ]);
});

test("the page never says that the opening question works when its answer is not there", () => {
  assert.deepEqual(read(show([CAP, POT], { isAnsweredAbove: false })), [`${CAP.message} |`, `${POT.message} |`]);
});

test("only the last question can be asked again, and an earlier one without an answer says that the next one does not know it", () => {
  const [stopped, answered] = read(show([STOPPED, NOT_FOUND], { next: [FOUND, FOUND] }));
  assert.equal(stopped, `${STOPPED.message} | The next question was asked without this one. |`);
  assert.equal(answered, "I couldn't find that. |");
});

test("the page says that the next question was asked without this one only when it is sure and the next one was answered", () => {
  const [lost, stopped] = read(show([LOST, STOPPED], { next: [FOUND, CAP] }));
  assert.deepEqual([lost, stopped], [`${LOST.message} |`, `${STOPPED.message} |`]);
  assert.deepEqual(read(show([STOPPED, STOPPED], { next: ["waiting", FOUND] }))[0], `${STOPPED.message} |`);
});

test("a button of a column acts for that column's employee", () => {
  const did: string[] = [];
  assert.ok(press(show([FOUND, STOPPED], { did }), "Ask again"));
  assert.ok(press(show([GONE, FOUND], { did }), "New conversation"));
  assert.ok(press(show([NOT_FOUND, FOUND], { did }), "3"));
  assert.deepEqual(did, ["ask 1", "start anew", "open third as engineer"]);
});

test("under the last question, what was hidden after a change can be asked again, and the page says what that uses", () => {
  const did: string[] = [];
  const hidden = { ...NOT_FOUND, canAskAgain: true };
  assert.equal(read(show([hidden, FOUND]))[0], "I couldn't find that. | Uses one of your 10 answers for today. | Ask again |");
  assert.ok(press(show([FOUND, hidden], { did }), "Ask again"));
  assert.deepEqual(did, ["ask 1"]);
  assert.equal(read(show([hidden, FOUND], { next: [FOUND, FOUND] }))[0], "I couldn't find that. |");
});

test("what is behind an answer can be looked at under its question, as long as the page knows it", () => {
  const did: string[] = [];
  const known = { ...NOT_FOUND, behind: { given: [], held_back: null } };
  assert.ok(press(show([FOUND, known], { did }), "Behind the answer (demo only)"));
  assert.deepEqual(did, ["behind 1"]);
  assert.ok(!press(show([FOUND, "waiting"]), "Behind the answer (demo only)"));
});
