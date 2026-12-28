import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { StarterQuestion } from "../app/columns";
import { OtherQuestions } from "../app/other-questions";
import starterQuestions from "../app/starter-questions.json";
import { press } from "./press";

const questions = starterQuestions as StarterQuestion[];
const opened: string[] = [];
const list = <OtherQuestions questions={questions} shownId={questions[1]!.id} onOpen={({ id }) => opened.push(id)} />;

test("every starter question but the one on the page can be opened from the list", () => {
  const offered = [...renderToStaticMarkup(list).matchAll(/<button[^>]*>(.*?)<\/button>/g)].map(([, question]) => question);
  const others = questions.filter((_, place) => place !== 1);
  assert.deepEqual(offered, others.map(({ question }) => question));
  for (const { question } of others) assert.ok(press(list, question));
  assert.deepEqual(opened, others.map(({ id }) => id));
});
