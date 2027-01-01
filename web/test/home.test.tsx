import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { Home } from "../app/home";
import { Scores } from "../app/scores";
import questions from "../app/starter-questions.json";

const html = renderToStaticMarkup(<Home />);
const NOTICE = html.match(/<p id="usage-notice".*?<\/p>/)?.[0] ?? "";

test("the scores stand below the question box", () => {
  const withScores = renderToStaticMarkup(
    <Home>
      <Scores />
    </Home>,
  );
  const headings = [...withScores.matchAll(/<h\d[^>]*>(.*?)<\/h\d>/g)].map(([, text]) => text);
  assert.deepEqual(headings, [
    "Waterline",
    "What phone number did the recruiter give for the frontend candidate, in case she was running late?",
    "Try one of these",
    "Ask your own question",
    "Is it right, safe and fast?",
    "Right",
    "Safe",
    "Fast",
  ]);
  assert.match(withScores, /aria-labelledby="scores".*<\/section><\/main>/);
  const withoutQuestions = questions.reduce((left, { question }) => left.replace(`>${question}<`, "><"), html);
  const words = withoutQuestions.replace(NOTICE, "").replace(/<[^>]*>/g, " ");
  assert.doesNotMatch(words, /\d|score/i);
});

test("the opening question says that the company and its people are made up", () => {
  const opening = html.slice(html.indexOf('id="opening-question"'), html.indexOf('id="own-question"'));
  assert.match(opening, />Redwood Inference and its people are made up\.</);
});

test("the usage notice stands under the question box", () => {
  assert.ok(html.indexOf("</form>") > 0 && html.indexOf("</form>") < html.indexOf(NOTICE));
  assert.match(NOTICE, /written by AI/);
  assert.match(NOTICE, /nothing personal or unlawful/);
  assert.match(NOTICE, /don’t use the answers for decisions about people/);
});

test("the question box is empty, holds at most 500 characters and asks nothing yet", () => {
  assert.match(html, /<textarea[^>]*maxLength="500"[^>]*placeholder="For example: Which header value caused the 401 errors in staging\?"[^>]*><\/textarea>/);
  assert.match(html, /<button[^>]*aria-disabled="true"[^>]*>Ask both<\/button>/);
  assert.doesNotMatch(html, /Question 1|New conversation/);
});

test("the other starter questions stand openly on the page, between the one that is answered and the question box", () => {
  const between = html.slice(html.indexOf("made up."), html.indexOf("<textarea"));
  const offered = [...between.matchAll(/<li><button type="button">(.*?)<\/button>/g)].map(([, question]) => question);
  assert.deepEqual(offered, questions.slice(1).map(({ question }) => question));
});
