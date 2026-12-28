import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { MemberRole } from "../app/api";
import type { StarterQuestion } from "../app/columns";
import { OtherQuestions } from "../app/other-questions";
import questions from "../app/starter-questions.json";
import { press } from "./press";

const CAST = ([["engineer", "Connor"], ["sales", "Avery"], ["finance", "Laura"], ["contractor", "Robin"]] as [MemberRole, string][]).map(
  ([role, name]) => ({ role, name, title: "" }),
);
const chosen: string[] = [];
const list = (
  <OtherQuestions
    questions={questions as StarterQuestion[]}
    shownId="qst_0185"
    cast={CAST}
    onChoose={({ id, opens_with }) => chosen.push(`${id} with ${opens_with.join(" and ")}`)}
  />
);

test("the list has every starter question with its two employees, and marks the one on the page", () => {
  const html = renderToStaticMarkup(list);
  assert.equal(html.match(/<li>/g)?.length, questions.length);
  assert.match(html, /API key have\?<\/button><p>Robin and Connor<\/p>/);
  assert.deepEqual(html.match(/<button aria-current="true">How did we decide/g)?.length, 1);
  assert.equal(html.match(/aria-current/g)?.length, 1);
});

test("choosing a question opens it with its own two employees and closes the list", () => {
  assert.ok(press(list, questions[3]!.question));
  assert.deepEqual(chosen, ["qst_0150 with contractor and engineer"]);
  // As in the browser: a button of a form with this method closes the dialog around it.
  assert.match(renderToStaticMarkup(list), /^<form method="dialog">/);
});
