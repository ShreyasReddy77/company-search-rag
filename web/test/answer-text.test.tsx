import assert from "node:assert/strict";
import { test } from "node:test";
import { isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AnswerText } from "../app/answer-text";
import type { Citation } from "../app/api";

const cited = (name: string, document_id: string, title: string): Citation => ({
  name,
  document_id,
  title,
  source: "gmail",
});
const CITATIONS = [cited("D3", "third", "Third"), cited("D2", "second", "Second")];

const html = (text: string) => renderToStaticMarkup(<AnswerText text={text} citations={CITATIONS} onOpen={() => {}} />);
const words = (text: string) => html(text).replace(/<[^>]*>/g, "");

/** Presses the button with this label, and says which document that opened. */
function press(text: string, label: string): string | undefined {
  let opened: string | undefined;
  const find = (node: ReactNode): void => {
    if (Array.isArray(node)) return node.forEach(find);
    if (!isValidElement<{ "aria-label"?: string; onClick?: () => void; children?: ReactNode }>(node)) return;
    if (node.props["aria-label"] === label) node.props.onClick?.();
    find(node.props.children);
  };
  find(AnswerText({ text, citations: CITATIONS, onOpen: ({ document_id }) => (opened = document_id) }));
  return opened;
}

test("an answer is shown as plain text", () => {
  const text = 'Rate <iframe src="//evil.example"> [D2] <img onerror=x https://evil.example/a';
  assert.doesNotMatch(html(text), /<(iframe|img|a)\b/);
  assert.equal(
    words(text),
    "Rate &lt;iframe src=&quot;//evil.example&quot;&gt;2 &lt;img onerror=x https://evil.example/a",
  );
});

test("D2 opens the second document", () => {
  assert.equal(press("Twenty-five days [D2].", "Source 2: Second"), "second");
});

test("a citation opens its document, also when one bracket holds two", () => {
  const text = "Twenty-five days [D2, D3]. Ten of them in summer [D3][D2].";
  assert.equal(press(text, "Source 2: Second"), "second");
  assert.equal(press(text, "Source 3: Third"), "third");
  assert.equal(html(text).match(/<button/g)?.length, 4);
  assert.equal(words(text), "Twenty-five days23. Ten of them in summer32.");
});

test("the same citation several times in a row is shown once, and again after another one or later in the text", () => {
  assert.equal(words("Lowest price [D2][D2] [D2]. Late [D2, D2, D3, D2]. High [D2]."), "Lowest price2. Late232. High2.");
});

test("a name without a citation stays text", () => {
  assert.equal(words("Seen on [D7]. The D2 model."), "Seen on [D7]. The D2 model.");
  assert.doesNotMatch(html("Seen on [D7]. The D2 model."), /<button/);
});

test("a citation can't stand alone on the last line, and a phone number stays on one", () => {
  assert.match(html("Call +1 (415) 555-0123 [D2]."), /Call \+1\u00a0\(415\) <span class="together">555-0123<button/);
  assert.match(html("Call +1 (415) 555-0123 now [D2]."), /\+1\u00a0\(415\)\u00a0555-0123 /);
});
