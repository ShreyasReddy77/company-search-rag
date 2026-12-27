import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type OpenedDocument } from "../app/api";
import { DocumentText } from "../app/opened-document";
import { press } from "./press";

const EMAIL: OpenedDocument = { id: "email", source: "gmail", title: "Intro: Priya", content: "Hello <b>Priya</b>" };
const show = (opened: OpenedDocument | ApiError | null, onTryAgain = () => {}) => (
  <DocumentText opened={opened} onTryAgain={onTryAgain} />
);
const read = (opened: OpenedDocument | ApiError | null) => renderToStaticMarkup(show(opened)).replace(/<[^>]*>/g, "|");

test("every state of an opened document has its own words", () => {
  assert.equal(read(null), "|Loading…|");
  assert.equal(read(EMAIL), "|Hello &lt;b&gt;Priya&lt;/b&gt;|");
  assert.equal(read(new ApiError("Busy.", 503, true)), "|Busy.||Try again|");
});

test("a document that the employee may no longer read is not worth another try", () => {
  assert.equal(read(new ApiError("Document not found.", 404, false)), "|Document not found.|");
  let tries = 0;
  assert.ok(press(show(new ApiError("Busy.", 503, true), () => tries++), "Try again"));
  assert.equal(tries, 1);
});
