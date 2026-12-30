import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type CastMember, type MemberRole } from "../app/api";
import { type Opened, whenOpened } from "../app/columns";
import type { Pair } from "../app/conversations";
import { type Note, NoteForm, NoteList } from "../app/own-note";
import { press } from "./press";

const CAST: CastMember[] = [
  { role: "engineer", name: "Connor O'Brien", title: "Release Engineering Lead" },
  { role: "finance", name: "Laura Bennett", title: "Chief Financial Officer" },
  { role: "sales", name: "Avery Johnson", title: "Account Executive" },
];
const PAIR: Pair = ["finance", "engineer"];
const OPENED = whenOpened({ id: "q", question: "Who?", opens_with: PAIR });

const form = ({ text = "Tulip", readers = ["finance"] as MemberRole[], saving = "no" as "no" | "waiting" | ApiError } = {}) =>
  renderToStaticMarkup(
    <NoteForm cast={CAST} text={text} readers={readers} saving={saving} onText={() => {}} onReaders={() => {}} onSave={() => {}} />,
  ).replaceAll("&#x27;", "'");
/** The words on the button, whether it is off, and the line beside it. */
function buttonOf(html: string) {
  const [, off, words] = html.match(/<button[^>]*aria-disabled="(\w+)"[^>]*>(.*?)<\/button>/)!;
  return [words, off === "true" ? "off" : "on", html.match(/role="status">(.*?)<\/p>/)![1]];
}

const noteFor = (readers: MemberRole[], title = "My note: Tulip"): Note => ({
  cited: { name: "", document_id: title, title, source: "note" },
  readers,
});
const did: string[] = [];
const list = (notes: Note[], { pair = PAIR, opened = OPENED } = {}) => (
  <NoteList
    cast={CAST}
    pair={pair}
    opened={opened}
    notes={notes}
    onOpen={(role, cited) => did.push(`${cited.title} as ${role}`)}
  />
);
/** The list line by line, with the status at the end. */
const read = (...given: Parameters<typeof list>) =>
  renderToStaticMarkup(list(...given))
    .replace(/<\/(p|button)>/g, "|")
    .replace(/<[^>]*>/g, "")
    .replaceAll("&#x27;", "'")
    .split("|")
    .slice(0, -1);

test("next to the note stands that nothing private belongs in it, and the 7 days", () => {
  const html = form();
  const [, field, described] = html.match(/<textarea id="(.*?)"[^>]*aria-describedby="(.*?)"/)!;
  assert.match(html, new RegExp(`<label for="${field}">Your note</label>`));
  const [, notice] = html.match(new RegExp(`<p id="${described}"[^>]*>(.*?)</p>`))!;
  assert.equal(
    notice,
    "Nothing private, please. aicredits.in keeps what is sent to the AI model for 7 days. Here the note is gone when your 24 hours are over.",
  );
  assert.match(html, /<textarea[^>]*maxLength="2000"[^>]*placeholder="For example: The Friday stand-up moves to 3 pm in the Tulip room\."/);
});

test("every cast member can be ticked, by name and job title", () => {
  const boxes = [...form({ readers: ["finance"] }).matchAll(/<label><input type="checkbox"( checked="")?\/>(.*?)<\/label>/g)];
  assert.deepEqual(
    boxes.map(([, isTicked, words]) => [Boolean(isTicked), words]),
    [
      [false, "Connor O'Brien, Release Engineering Lead"],
      [true, "Laura Bennett, Chief Financial Officer"],
      [false, "Avery Johnson, Account Executive"],
    ],
  );
  assert.match(form(), /<fieldset[^>]*><legend>Who may read it\?<\/legend>/);
});

test("a note without text or without a reader can't be saved, and the line says what is missing", () => {
  assert.deepEqual(buttonOf(form()), ["Save the note", "on", ""]);
  assert.deepEqual(buttonOf(form({ text: " \n" })), ["Save the note", "off", ""]);
  // Nothing of it can be seen: a zero-width space, a joiner, a control character, an empty Hangul letter.
  assert.deepEqual(buttonOf(form({ text: "\u200b \u200d\u001c\u3164" })), ["Save the note", "off", ""]);
  assert.deepEqual(buttonOf(form({ text: "👩‍💻" })), ["Save the note", "on", ""]);
  assert.deepEqual(buttonOf(form({ text: "", readers: [] })), ["Save the note", "off", ""]);
  assert.deepEqual(buttonOf(form({ readers: [] })), ["Save the note", "off", "Choose at least one reader."]);
  assert.deepEqual(buttonOf(form({ text: "x".repeat(1_999) })), ["Save the note", "on", ""]);
  assert.deepEqual(buttonOf(form({ text: "x".repeat(2_000) })), ["Save the note", "on", "2,000 characters at most."]);
  assert.deepEqual(buttonOf(form({ text: "x".repeat(2_000), readers: [] })), ["Save the note", "off", "Choose at least one reader."]);
  assert.deepEqual(buttonOf(form({ saving: "waiting" })), ["Saving…", "off", ""]);
});

test("a note that was not saved stays, with the API's sentence, and only a lost reply says that it may have been saved", () => {
  const cap = "You have added your 5 notes for today. Please come back tomorrow.";
  const refused = form({ saving: new ApiError(cap, 429, false) });
  assert.match(refused, new RegExp(`role="alert">${cap}</p>`));
  assert.match(refused, />Tulip<\/textarea>/);
  assert.deepEqual(buttonOf(refused), ["Save the note", "on", ""]);
  const lost = form({ saving: new ApiError("The site can't be reached.", 0, true, true) });
  assert.match(lost, /role="alert">The site can't be reached\. The note may have been saved all the same\.<\/p>/);
});

test("the status says which of the two employees shown now may read the newest note", () => {
  const status = (readers: MemberRole[], options?: Parameters<typeof list>[1]) => read([noteFor(["sales"]), noteFor(readers)], options).at(-1);
  assert.equal(status(["finance"]), "Saved. Laura Bennett may read it, Connor O'Brien may not. Ask both about it.");
  assert.equal(status(["engineer", "sales"]), "Saved. Connor O'Brien may read it, Laura Bennett may not. Ask both about it.");
  assert.equal(status(["engineer", "finance"]), "Saved. Laura Bennett and Connor O'Brien may both read it. Ask both about it.");
  const neither = "Saved. Neither Laura Bennett nor Connor O'Brien may read it. Choose one of its readers at the top.";
  assert.equal(status(["sales"]), neither);
  assert.equal(
    status(["finance"], { pair: ["sales", "finance"] }),
    "Saved. Laura Bennett may read it, Avery Johnson may not. Ask both about it.",
  );
  // Nothing is said before there is a note, but the place for it is there, or a screen reader would not read the first one out.
  assert.deepEqual(read([]), [""]);
});

test("the status never says that an employee may read a note that was taken away from them", () => {
  const opened: Opened = { ...OPENED, access: { finance: { takenAway: ["My note: Tulip"], press: "none" } } };
  assert.equal(read([noteFor(["finance"])], { opened }).at(-1), "Saved. Neither Laura Bennett nor Connor O'Brien may read it now.");
  assert.equal(
    read([noteFor(["engineer", "finance"])], { opened }).at(-1),
    "Saved. Connor O'Brien may read it, Laura Bennett may not. Ask both about it.",
  );
});

test("an employee who is in both columns is named once", () => {
  const pair: Pair = ["finance", "finance"];
  const status = (readers: MemberRole[], opened = OPENED) => read([noteFor(readers)], { pair, opened }).at(-1);
  assert.equal(status(["finance"]), "Saved. Laura Bennett may read it. Ask about it.");
  assert.equal(status(["sales"]), "Saved. Laura Bennett may not read it. Choose one of its readers at the top.");
  const takenAway: Opened = { ...OPENED, access: { finance: { takenAway: ["My note: Tulip"], press: "none" } } };
  assert.equal(status(["finance"], takenAway), "Saved. Laura Bennett may not read it now.");
});

test("each note names its readers and opens as one who is in a column, or else as its first", () => {
  const notes = [
    noteFor(["sales", "engineer"], "My note: One"),
    noteFor(["sales"], "My note: Two"),
    noteFor(["engineer", "finance", "sales"], "My note: Three"),
  ];
  assert.deepEqual(read(notes).slice(0, -1), [
    "Added by you: My note: One",
    "For Avery Johnson and Connor O'Brien.",
    "Added by you: My note: Two",
    "For Avery Johnson.",
    "Added by you: My note: Three",
    "For Connor O'Brien, Laura Bennett and Avery Johnson.",
  ]);
  for (const { cited } of notes) assert.ok(press(list(notes), `Added by you: ${cited.title}`));
  assert.deepEqual(did, ["My note: One as engineer", "My note: Two as sales", "My note: Three as engineer"]);
});
