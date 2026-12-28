import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { MemberRole } from "../app/api";
import type { StarterQuestion } from "../app/columns";
import { OtherQuestions } from "../app/other-questions";
import questions from "../app/starter-questions.json";

const CAST = ([["engineer", "Connor"], ["sales", "Avery"], ["finance", "Laura"], ["contractor", "Robin"]] as [MemberRole, string][]).map(
  ([role, name]) => ({ role, name, title: "" }),
);
const html = renderToStaticMarkup(
  <OtherQuestions questions={questions as StarterQuestion[]} shownId="qst_0185" cast={CAST} />,
);

test("the list has every starter question with its two employees, and marks the one on the page", () => {
  assert.equal(html.match(/<li>/g)?.length, questions.length);
  assert.match(html, /API key have\?<\/button><p>Robin and Connor<\/p>/);
  assert.deepEqual(html.match(/<button value="qst_0185" aria-current="true">How did we decide/g)?.length, 1);
  assert.equal(html.match(/aria-current/g)?.length, 1);
});

test("choosing a question closes the list and says which one it was", () => {
  // In a browser, a button of such a form closes the dialog around it, which then has the button's value.
  assert.match(html, /^<form method="dialog">/);
  assert.deepEqual([...html.matchAll(/<button value="([^"]*)"/g)].map(([, id]) => id), questions.map(({ id }) => id));
});
