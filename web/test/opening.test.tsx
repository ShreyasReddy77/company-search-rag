import assert from "node:assert/strict";
import { test } from "node:test";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { type Answer, ApiError, type CastMember } from "../app/api";
import type { Column } from "../app/columns";
import { Opening } from "../app/opening";
import { press } from "./press";

const CAST: CastMember[] = [
  { role: "finance", name: "Laura Bennett", title: "Chief Financial Officer" },
  { role: "engineer", name: "Connor O'Brien", title: "Release Engineering Lead" },
  { role: "sales", name: "Avery Johnson", title: "Account Executive" },
];
const FOUND: Answer = {
  question: "What number?",
  outcome: "answered",
  text: "It is 555 [D1].",
  citations: [{ name: "D1", document_id: "email", title: "Intro: Priya", source: "gmail" }],
};
const ready: Column = { state: "ready", documents: 2196, answer: null, asking: "no" };
const nothing = () => {};

function show(column: Column | undefined, cast = CAST, asked: string[] = []): ReactNode {
  return (
    <Opening
      question="What number?"
      cast={cast}
      pair={["finance", "engineer"]}
      columns={{ finance: column }}
      onChoose={nothing}
      onRetry={() => asked.push("load")}
      onAsk={(role) => asked.push(`ask ${role}`)}
      onOpen={nothing}
    />
  );
}

/** The first column as a visitor reads it. */
const read = (column: Column | undefined) =>
  renderToStaticMarkup(show(column))
    .split("</article>")[0]!
    .split('class="answer" aria-live="polite">')[1]!
    .replace(/<p class="whose".*?<\/p>/, "")
    .replace(/<\/(p|button|li)>/g, " | ")
    .replace(/<[^>]*>/g, "")
    .trim();

test("every state has its own words", () => {
  assert.equal(read(undefined), "Loading… |");
  assert.equal(read({ state: "loading" }), "Loading… |");
  assert.equal(read({ state: "failed", message: "Sign-in is unavailable." }), "Sign-in is unavailable. | Try again |");
  assert.equal(read(ready), "There is no saved answer for this now. | Uses one of your 10 answers for today. | Ask it live |");
  assert.equal(
    read({ ...ready, asking: "waiting" }),
    "Searching and reading. Usually under 10 seconds, stopped after 20. |",
  );
  assert.equal(read({ ...ready, asking: new ApiError("Busy.", 503, true) }), "Busy. | Ask again |");
  assert.equal(read({ ...ready, asking: new ApiError("Come back tomorrow.", 429, false) }), "Come back tomorrow. |");
  assert.equal(read({ ...ready, answer: FOUND }), "It is 5551 | . | Email: Intro: Priya |  |");
});

test("without a saved answer the question can be asked live", () => {
  const asked: string[] = [];
  assert.ok(press(show(ready, CAST, asked), "Ask it live"));
  assert.ok(press(show({ ...ready, asking: new ApiError("Busy.", 503, true) }, CAST, asked), "Ask again"));
  assert.ok(press(show({ state: "failed", message: "No." }, CAST, asked), "Try again"));
  assert.deepEqual(asked, ["ask finance", "ask finance", "load"]);
});

test("a button that goes away when it is pressed leaves the focus in its column, where a click on the text puts none", () => {
  const pressed: string[] = [];
  const failed: Column = { state: "failed", message: "No." };
  const stopped: Column = { ...ready, asking: new ApiError("Busy.", 503, true) };
  for (const [column, words] of [[ready, "Ask it live"], [stopped, "Ask again"], [failed, "Try again"]] as const) {
    press(show(column), words, () => pressed.push(words));
    assert.doesNotMatch(renderToStaticMarkup(show(column)), /tabindex/);
  }
  assert.deepEqual(pressed, ["Ask it live", "Ask again", "Try again"]);
});

test("the employee of the other column can't be chosen", () => {
  const [first, second] = renderToStaticMarkup(show(ready)).split("</article>");
  assert.match(first!, /<option value="finance" selected="">Laura/);
  assert.match(first!, /<option value="engineer" disabled="">Connor/);
  assert.match(second!, /<option value="finance" disabled="">Laura/);
  assert.match(first!, /may read 2,196 documents/);
});

test("the question stands there before anything is loaded", () => {
  assert.match(renderToStaticMarkup(show(undefined, [])), /<h2[^>]*>What number\?<\/h2>/);
});
