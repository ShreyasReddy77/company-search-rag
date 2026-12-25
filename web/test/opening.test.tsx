import assert from "node:assert/strict";
import { test } from "node:test";
import { isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { type Answer, ApiError, type CastMember } from "../app/api";
import { Opening, type Side } from "../app/opening";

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
const ready: Side = { state: "ready", documents: 2196, answer: null, asking: "no" };
const nothing = () => {};

function show(side: Side | undefined, cast = CAST, asked: string[] = []): ReactNode {
  return (
    <Opening
      question="What number?"
      cast={cast}
      pair={["finance", "engineer"]}
      sides={{ finance: side }}
      onChoose={nothing}
      onRetry={(role) => asked.push(`load ${role}`)}
      onAsk={(role) => asked.push(`ask ${role}`)}
      onOpen={nothing}
    />
  );
}

/** The first column as a visitor reads it. */
const read = (side: Side | undefined) =>
  renderToStaticMarkup(show(side))
    .split("</article>")[0]!
    .split('class="answer"')[1]!
    .replace(/<p class="whose".*?<\/p>/, "")
    .replace(/<\/(p|button|li)>/g, " | ")
    .replace(/^>|<[^>]*>/g, "")
    .trim();

/** Presses the first button with these words. */
function press(node: ReactNode, words: string): boolean {
  if (Array.isArray(node)) return node.some((one) => press(one, words));
  if (!isValidElement<{ children?: ReactNode; onClick?: () => void }>(node)) return false;
  if (typeof node.type === "function") {
    return press((node.type as (props: unknown) => ReactNode)(node.props), words);
  }
  if (node.type === "button" && node.props.children === words) {
    node.props.onClick?.();
    return true;
  }
  return press(node.props.children, words);
}

test("every state has its own words", () => {
  assert.equal(read(undefined), "Loading… |");
  assert.equal(read({ state: "loading" }), "Loading… |");
  assert.equal(read({ state: "failed", message: "Sign-in is unavailable." }), "Sign-in is unavailable. | Try again |");
  assert.equal(read(ready), "There is no saved answer for this now. | Ask it live |");
  assert.equal(
    read({ ...ready, asking: "waiting" }),
    "Searching and reading. Usually under 10 seconds, never more than 20. |",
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
  assert.deepEqual(asked, ["ask finance", "ask finance", "load finance"]);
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
