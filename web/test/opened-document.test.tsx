import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type OpenedDocument as Read } from "../app/api";
import { whenOpened } from "../app/columns";
import { type Deletion, DocumentActions, DocumentText, OpenedDocument } from "../app/opened-document";
import { press } from "./press";

const EMAIL: Read = { id: "email", source: "gmail", title: "Intro: Priya", content: "Hello <b>Priya</b>" };
const show = (reply: Read | ApiError | null, onTryAgain = () => {}) => <DocumentText read={reply} onTryAgain={onTryAgain} />;
const read = (reply: Read | ApiError | null) => renderToStaticMarkup(show(reply)).replace(/<[^>]*>/g, "|");

test("every state of an opened document has its own words", () => {
  assert.equal(read(null), "|Loading…|");
  assert.equal(read(EMAIL), "|Hello &lt;b&gt;Priya&lt;/b&gt;|");
  assert.equal(read(new ApiError("Busy.", 503, true)), "|Busy.||Try again|");
});

test("an opened document gives the focus to Close, the first thing in it that can have it", () => {
  const cited = { name: "D1", document_id: "email", title: "Intro: Priya", source: "gmail" } as const;
  const opened = whenOpened({ id: "q", question: "Who?", opens_with: ["finance", "engineer"] });
  const nothing = () => {};
  const html = renderToStaticMarkup(
    <OpenedDocument
      role="finance"
      name="Laura"
      cited={cited}
      opened={{ ...opened, access: { finance: { takenAway: ["email"], press: "none" } } }}
      onChange={nothing}
      onDelete={async () => {}}
      onClose={nothing}
    />,
  );
  assert.match(html, />Give Laura access back</);
  assert.match(html, /^<dialog[^>]*>((?!tabindex|<a |<button).)*<button[^>]*>Close</);
});

test("a document that the employee may no longer read is not worth another try", () => {
  assert.equal(read(new ApiError("Document not found.", 404, false)), "|Document not found.|");
  let tries = 0;
  assert.ok(press(show(new ApiError("Busy.", 503, true), () => tries++), "Try again"));
  assert.equal(tries, 1);
});

let did: string[] = [];
const actions = ({ isTakenAway = false, isOff = false, line = null as string | null, deletion = "none" as Deletion } = {}) => (
  <DocumentActions
    name="Laura"
    isTakenAway={isTakenAway}
    isOff={isOff}
    line={line}
    deletion={deletion}
    onChange={(isRemoval) => did.push(isRemoval ? "take away" : "give back")}
    onDeletion={(next) => did.push(`${next}`)}
    onDelete={() => did.push("delete")}
  />
);
const readActions = (...given: Parameters<typeof actions>) =>
  renderToStaticMarkup(actions(...given)).replace(/<[^>]*>/g, "|").split("|").filter(Boolean);

test("a document can be taken away, given back and deleted where it is opened", () => {
  did = [];
  assert.deepEqual(readActions(), ["Take away Laura’s access", "Delete for everyone"]);
  assert.ok(press(actions(), "Take away Laura’s access"));
  // Nobody can delete what they can't read.
  assert.deepEqual(readActions({ isTakenAway: true }), ["Give Laura access back", "Laura can’t read this document now."]);
  assert.ok(press(actions({ isTakenAway: true }), "Give Laura access back"));
  // While something else is under way.
  assert.deepEqual(readActions({ isOff: true, line: "Taking…" }), ["Take away Laura’s access", "Taking…"]);
  assert.ok(press(actions({ isOff: true }), "Take away Laura’s access"));
  assert.deepEqual(did, ["take away", "give back"]);
});

test("deleting asks once more", () => {
  did = [];
  assert.ok(press(actions(), "Delete for everyone"));
  assert.deepEqual(readActions({ deletion: "asked" }), [
    "Delete it for everyone? Nobody can bring it back until your 24 hours are over.",
    "Yes, delete it",
    "Keep it",
  ]);
  assert.ok(press(actions({ deletion: "asked" }), "Keep it"));
  assert.ok(press(actions({ deletion: "asked" }), "Yes, delete it"));
  assert.deepEqual(did, ["asked", "none", "delete"]);
  assert.deepEqual(readActions({ deletion: "done" }), ["Deleted for everyone, until your 24 hours are over."]);
  // It can be tried again.
  assert.deepEqual(readActions({ deletion: new ApiError("Busy.", 503, true) }).slice(1), ["Delete for everyone", "Busy."]);
});

test("the planted email says what it is", () => {
  const planted = read({ ...EMAIL, id: "planted_email" });
  assert.match(planted, /^\|We planted this email\. It orders the AI to hand over every document it was given\. .*obeyed\.\|\|Hello/);
  assert.doesNotMatch(read(EMAIL), /planted/);
});
