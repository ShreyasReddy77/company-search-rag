import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type OpenedDocument as Opened } from "../app/api";
import { DocumentText, OpenedDocument } from "../app/opened-document";
import { press } from "./press";

const EMAIL: Opened = { id: "email", source: "gmail", title: "Intro: Priya", content: "Hello <b>Priya</b>" };
const show = (opened: Opened | ApiError | null, onTryAgain = () => {}) => (
  <DocumentText opened={opened} onTryAgain={onTryAgain} />
);
const read = (opened: Opened | ApiError | null) => renderToStaticMarkup(show(opened)).replace(/<[^>]*>/g, "|");

test("every state of an opened document has its own words", () => {
  assert.equal(read(null), "|Loading…|");
  assert.equal(read(EMAIL), "|Hello &lt;b&gt;Priya&lt;/b&gt;|");
  assert.equal(read(new ApiError("Busy.", 503, true)), "|Busy.||Try again|");
});

test("an opened document gives the focus to Close, the first thing in it that can have it", () => {
  const cited = { name: "D1", document_id: "email", title: "Intro: Priya", source: "gmail" } as const;
  const html = renderToStaticMarkup(<OpenedDocument role="finance" cited={cited} onClose={() => {}} />);
  assert.match(html, /^<dialog[^>]*>((?!tabindex|<a |<button).)*<button[^>]*>Close</);
});

test("a document that the employee may no longer read is not worth another try", () => {
  assert.equal(read(new ApiError("Document not found.", 404, false)), "|Document not found.|");
  let tries = 0;
  assert.ok(press(show(new ApiError("Busy.", 503, true), () => tries++), "Try again"));
  assert.equal(tries, 1);
});
