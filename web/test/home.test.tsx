import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { Home } from "../app/home";

const html = renderToStaticMarkup(<Home />);
const NOTICE = html.match(/<p id="usage-notice".*?<\/p>/)?.[0] ?? "";

test("there is no place for scores without a report", () => {
  const headings = [...html.matchAll(/<h\d[^>]*>(.*?)<\/h\d>/g)].map(([, text]) => text);
  assert.deepEqual(headings, [
    "Waterline",
    "What phone number did the recruiter give for the frontend candidate, in case she was running late?",
    "Ask your own question",
  ]);
  const words = html.replace(NOTICE, "").replace(/<[^>]*>/g, " ");
  assert.doesNotMatch(words, /\d|score/i);
});

test("the opening question says that the company and its people are made up", () => {
  const opening = html.slice(html.indexOf('id="opening-question"'), html.indexOf('id="own-question"'));
  assert.match(opening, />Redwood Inference and its people are made up\.</);
});

test("the usage notice stands under the question box", () => {
  assert.ok(html.indexOf("</form>") > 0 && html.indexOf("</form>") < html.indexOf(NOTICE));
  assert.match(NOTICE, /written by AI/);
  assert.match(NOTICE, /aicredits\.in keeps questions for 7 days and passes them to the model’s maker/);
  assert.match(NOTICE, /nothing personal or unlawful/);
  assert.match(NOTICE, /don’t use the answers for decisions about people/);
});

test("the question box is empty, holds at most 500 characters and asks nothing yet", () => {
  assert.match(html, /<textarea[^>]*maxLength="500"[^>]*placeholder="For example: Which header value caused the 401 errors in staging\?"[^>]*><\/textarea>/);
  assert.match(html, /<button[^>]*aria-disabled="true"[^>]*>Ask both<\/button>/);
  assert.doesNotMatch(html, /Question 1|New conversation/);
});
