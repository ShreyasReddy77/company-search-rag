import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type CastMember, type Citation } from "../app/api";
import type { Access, Column, Opened } from "../app/columns";
import { TakeAway } from "../app/take-away";
import { press } from "./press";

const CAST: CastMember[] = [
  { role: "finance", name: "Laura Bennett", title: "Chief Financial Officer" },
  { role: "engineer", name: "Connor O'Brien", title: "Release Engineering Lead" },
];
const EMAIL: Citation = { name: "D2", document_id: "email", title: "Intro: Priya", source: "gmail" };
const NOTE: Citation = { name: "D1", document_id: "note", title: "My note: Tulip", source: "note" };
const PAGE: Citation = { name: "D1", document_id: "page", title: "Weekly status", source: "confluence" };

const live = (citations: Citation[]) =>
  ({ question: "Who?", outcome: citations.length > 0 ? "answered" : "not_found", text: "", citations }) as const;
const saved = (citations: Citation[], after_removal = false) => ({ ...live(citations), after_removal });
const ready = (answer: Extract<Column, { state: "ready" }>["answer"]): Column => ({
  state: "ready",
  documents: 10,
  answer,
  asking: "no",
});
const lost = (takenAway: string[], press: Access["press"] = "none"): Access => ({ takenAway, press });

type Known = [Column?, Access?];
const did: string[] = [];
function show([finance, financeAccess]: Known, [engineer, engineerAccess]: Known = [ready(saved([]))]) {
  const opened: Opened = {
    starter: { id: "q", question: "Who?", opens_with: ["finance", "engineer"] },
    columns: { finance, engineer },
    access: { finance: financeAccess, engineer: engineerAccess },
    cited: { email: EMAIL },
  };
  return (
    <TakeAway
      cast={CAST}
      pair={["finance", "engineer"]}
      opened={opened}
      onTakeAway={(role) => did.push(`take from ${role}`)}
      onGiveBack={(role) => did.push(`give back to ${role}`)}
    />
  );
}
/** The words on the button, or null without one, and the line under it. */
function read(...known: Parameters<typeof show>): [string | null, string] {
  const html = renderToStaticMarkup(show(...known));
  return [html.match(/<button[^>]*>(.*?)<\/button>/)?.[1] ?? null, html.match(/<p[^>]*role="status">(.*?)<\/p>/)![1]!];
}

const TAKE = "Take away Laura’s access";
const GIVE_BACK = "Give Laura access back";

test("before: the button says whose access goes, and the line says to what", () => {
  assert.deepEqual(read([ready(saved([NOTE]))]), [TAKE, "to the note “My note: Tulip”, and ask again"]);
  assert.deepEqual(read([ready(saved([EMAIL]))]), [TAKE, "to the email “Intro: Priya”, and ask again"]);
  assert.deepEqual(read([ready(saved([PAGE, EMAIL]))]), [
    TAKE,
    "to the Confluence page “Weekly status”, and ask again. It is one of 2 documents that the answer cites.",
  ]);
  // Asked live, with nothing taken away.
  assert.equal(read([ready(live([EMAIL]))])[0], TAKE);
  assert.equal(read([ready(saved([]))], [ready(saved([EMAIL]))])[0], "Take away Connor’s access");
});

test("asking again: the button is off, and the line says how far it is", () => {
  const old = ready(saved([EMAIL]));
  for (const [press, line] of [
    ["taking", "Taking Laura’s access away…"],
    ["taken", "Laura’s access is taken away."],
    ["giving", "Giving Laura access back…"],
    ["given", "Laura has access again."],
  ] as const) {
    assert.deepEqual(read([old, lost([], press)]), ["Asking again…", line]);
    assert.match(renderToStaticMarkup(show([old, lost([], press)])), /<button[^>]* aria-disabled="true"/);
  }
  // It stays with this employee until the new answer is there.
  assert.equal(read([ready(saved([], true)), lost([], "given")], [ready(saved([EMAIL]))])[1], "Laura has access again.");
});

test("after: access can be given back, and the line says to what", () => {
  const after = ready(saved([], true));
  assert.deepEqual(read([after, lost(["email"])]), [GIVE_BACK, "Taken away: the email “Intro: Priya”"]);
  assert.deepEqual(read([after, lost(["email", "page"])]), [GIVE_BACK, "Taken away: 2 documents"]);
  // Also when the new answer cites other documents, was asked live or did not come.
  assert.equal(read([ready(saved([PAGE], true)), lost(["email"])])[0], GIVE_BACK);
  assert.equal(read([ready(live([PAGE])), lost(["email"])])[0], GIVE_BACK);
  assert.equal(read([{ state: "failed", message: "Busy." }, lost(["email"])])[0], GIVE_BACK);
});

test("after a reload the button still offers to give access back", () => {
  // The page has not seen the page of that ID.
  assert.deepEqual(read([ready(saved([], true)), lost(["page"])]), [GIVE_BACK, "Taken away: 1 document"]);
});

test("what was taken away for another question does not stand in the way of this one", () => {
  const untouched = ready(saved([EMAIL]));
  assert.equal(read([untouched, lost(["page"])])[0], TAKE);
  // Connor lost a document of another question; this one shows how Laura's answer goes.
  assert.equal(read([untouched], [ready(saved([])), lost(["page"])])[0], TAKE);
  assert.equal(read([ready(saved([]))], [ready(saved([])), lost(["page"])])[0], "Give Connor access back");
  // What changed an answer of this question comes first.
  assert.equal(read([untouched], [ready(saved([], true)), lost(["page"])])[0], "Give Connor access back");
});

test("a removal that failed says why under the same button", () => {
  const stopped = "The database is busy. Nothing has changed.";
  assert.deepEqual(read([ready(saved([EMAIL])), lost([], { stopped })]), [TAKE, stopped]);
});

test("with nothing to take there is no button", () => {
  const nothing = "No answer here cites a document. Choose another employee or another question.";
  assert.deepEqual(read([ready(saved([]))]), [null, nothing]);
  // Nobody knows that yet, or what stands in the column says more.
  assert.deepEqual(read([undefined]), [null, ""]);
  assert.deepEqual(read([ready(saved([EMAIL]))], [{ state: "loading" }]), [null, ""]);
  assert.deepEqual(read([{ state: "failed", message: "Busy." }]), [null, ""]);
  assert.deepEqual(read([{ ...ready(null), asking: "waiting" } as Column]), [null, ""]);
  assert.deepEqual(read([{ ...ready(null), asking: new ApiError("Busy.", 503, true) } as Column]), [null, ""]);
});

test("when the document was deleted in another tab, the line says so and what the button does next, also without a button", () => {
  const deleted = "The document was already deleted for everyone, until your 24 hours are over.";
  assert.deepEqual(read([ready(saved([], true)), lost([], "deleted")]), [
    null,
    `${deleted} No answer here cites a document. Choose another employee or another question.`,
  ]);
  assert.deepEqual(read([ready(saved([PAGE], true)), lost([], "deleted")]), [
    TAKE,
    `${deleted} Next: Laura’s access to the Confluence page “Weekly status”.`,
  ]);
  assert.deepEqual(read([ready(saved([], true)), lost(["email"], "deleted")]), [
    GIVE_BACK,
    `${deleted} Taken away: the email “Intro: Priya”`,
  ]);
  // Connor's answer still cites something, so the button is about Connor now.
  assert.deepEqual(read([ready(saved([], true)), lost([], "deleted")], [ready(saved([PAGE]))]), [
    "Take away Connor’s access",
    `${deleted} Next: Connor’s access to the Confluence page “Weekly status”.`,
  ]);
});

test("when the button goes, what is around it gets the focus, but only from the button", () => {
  const node = show([ready(saved([EMAIL]))]);
  const [button] = node.type(node.props).props.children;
  const focused: string[] = [];
  const element = { parentElement: { focus: () => focused.push("around"), addEventListener: () => {} } };
  const page = globalThis as { document?: unknown };
  for (const activeElement of [element, {}]) {
    page.document = { activeElement };
    button.props.ref(element)();
  }
  delete page.document;
  assert.deepEqual(focused, ["around"]);
});

test("a press acts for the employee on the button, and not while it asks", () => {
  const first = ready(saved([EMAIL]));
  assert.ok(press(show([first]), TAKE));
  assert.ok(press(show([ready(saved([], true)), lost(["email"])]), GIVE_BACK));
  assert.ok(press(show([first, lost([], "taking")]), "Asking again…"));
  const asking = { ...ready(null), asking: "waiting" } as Column;
  assert.ok(press(show([asking, lost(["email"])]), "Asking again…"));
  assert.deepEqual(did, ["take from finance", "give back to finance"]);
});

test("the button is the same element in every state, so that the focus stays on it", () => {
  const places = ([
    [ready(saved([EMAIL]))],
    [ready(saved([EMAIL])), lost(["email"], "taken")],
    [ready(saved([], true)), lost(["email"])],
  ] satisfies [Column, Access?][]).map((known) => {
    const [button] = show(known).type(show(known).props).props.children;
    return [button.type, button.key, button.props.disabled];
  });
  assert.deepEqual(places, Array(3).fill(["button", null, undefined]));
});

test("a double click is one press, and a key that is held down is one, too", () => {
  did.length = 0;
  const node = show([ready(saved([EMAIL]))]);
  const [button] = node.type(node.props).props.children;
  for (const detail of [1, 2]) button.props.onClick({ detail });
  assert.deepEqual(did, ["take from finance"]);
  const prevented: boolean[] = [];
  for (const repeat of [false, true]) button.props.onKeyDown({ repeat, preventDefault: () => prevented.push(repeat) });
  assert.deepEqual(prevented, [true]);
});
