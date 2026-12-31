import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type CastMember, type MemberRole } from "../app/api";
import { type Opened, whenOpened } from "../app/columns";
import type { Pair } from "../app/conversations";
import { loadSample, type Reading } from "../app/from-pdf";
import { type Note, NoteForm, NoteList } from "../app/own-note";
import { PdfError } from "../app/pdf";
import { press } from "./press";

const CAST: CastMember[] = [
  { role: "engineer", name: "Connor O'Brien", title: "Release Engineering Lead" },
  { role: "finance", name: "Laura Bennett", title: "Chief Financial Officer" },
  { role: "sales", name: "Avery Johnson", title: "Account Executive" },
];
const PAIR: Pair = ["finance", "engineer"];
const OPENED = whenOpened({ id: "q", question: "Who?", opens_with: PAIR });

const form = ({
  text = "Tulip",
  readers = ["finance"] as MemberRole[],
  saving = "no" as "no" | "waiting" | ApiError,
  reading = "no" as Reading,
} = {}) =>
  renderToStaticMarkup(
    <NoteForm
      cast={CAST}
      text={text}
      readers={readers}
      saving={saving}
      reading={reading}
      onText={() => {}}
      onReaders={() => {}}
      onSave={() => {}}
      onPdf={() => {}}
      onSample={() => {}}
    />,
  ).replaceAll("&#x27;", "'");
/** The words on the button that saves, whether it is off, and the line beside it. */
function buttonOf(html: string) {
  const [, off, words, line] = html.match(/<button type="submit"[^>]*aria-disabled="(\w+)"[^>]*>(.*?)<\/button><p role="status">(.*?)<\/p>/)!;
  return [words, off === "true" ? "off" : "on", line];
}
/** Whether the field for a PDF is off, and what the line under it says. */
function pdfFieldOf(html: string) {
  const [, off] = html.match(/<input id="pdf"[^>]*aria-disabled="(\w+)"/)!;
  return [off === "true" ? "off" : "on", html.match(/role="(?:status|alert)">([^<]+)<\/p>/)?.[1] ?? ""];
}

const noteFor = (readers: MemberRole[], title = "My note: Tulip", questions?: string[]): Note => ({
  cited: { name: "", document_id: title, title, source: "note" },
  readers,
  questions,
});
const did: string[] = [];
const list = (notes: Note[], { pair = PAIR, opened = OPENED, isAsking = false } = {}) => (
  <NoteList
    cast={CAST}
    pair={pair}
    opened={opened}
    notes={notes}
    isAsking={isAsking}
    onAsk={(question) => did.push(`asked: ${question}`)}
    onOpen={(role, cited) => did.push(`${cited.title} as ${role}`)}
  />
);
/** The list line by line, with the status at the end. */
const read = (...given: Parameters<typeof list>) =>
  renderToStaticMarkup(list(...given))
    .replace(/<\/(p|button)>/g, "|")
    .replace(/<[^>]*>/g, "")
    .replaceAll("&#x27;", "'")
    .replaceAll("&quot;", '"')
    .split("|")
    .slice(0, -1);

test("next to the note stands that nothing private belongs in it", () => {
  const html = form();
  const [, field, described] = html.match(/<textarea id="(.*?)"[^>]*aria-describedby="(.*?)"/)!;
  assert.match(html, new RegExp(`<label for="${field}">Your note</label>`));
  const [, notice] = html.match(new RegExp(`<p id="${described}"[^>]*>(.*?)</p>`))!;
  assert.equal(notice, "Nothing private, please. Here the note is gone when your 24 hours are over.");
  assert.match(html, /<textarea[^>]*maxLength="6000"[^>]*placeholder="For example: The Friday stand-up moves to 3 pm in the Tulip room\."/);
});

test("next to the field for a PDF stands that nothing private belongs in it", () => {
  const html = form();
  const [, field, described] = html.match(/<input id="(.*?)"[^>]*aria-describedby="(.*?)"[^>]*type="file"/)!;
  assert.match(html, new RegExp(`<label for="${field}">Start from a PDF</label>`));
  const [, notice] = html.match(new RegExp(`<p id="${described}"[^>]*>(.*?)</p>`))!;
  assert.equal(notice, "Nothing private, please. Your browser reads the PDF, the file is not sent to us.");
});

test("while a PDF is read or a note is saved, nothing can be picked, changed or saved", () => {
  const reading = form({ reading: "waiting" });
  assert.deepEqual(pdfFieldOf(reading), ["off", "Reading the PDF…"]);
  assert.deepEqual(buttonOf(reading), ["Save the note", "off", ""]);
  assert.match(reading, /<textarea[^>]* readOnly=""/);
  assert.deepEqual(pdfFieldOf(form({ saving: "waiting" })), ["off", ""]);
  assert.deepEqual(pdfFieldOf(form()), ["on", ""]);
  assert.doesNotMatch(form(), /<textarea[^>]* readOnly/);
  const read = form({ reading: { message: "Only the first 20 pages were read." } });
  assert.deepEqual(pdfFieldOf(read), ["on", "Only the first 20 pages were read."]);
  assert.match(form({ reading: new PdfError("This file is not a PDF.") }), /role="alert">This file is not a PDF\.<\/p>/);
});

test("each of our three samples can be picked by its name and downloaded, but not picked while a PDF is read", () => {
  const samplesOf = (html: string) =>
    [
      ...html.matchAll(
        /<li><button type="button"[^>]*aria-disabled="(\w+)"[^>]*>(.*?)<\/button><a [^>]*href="(.*?)" download="" aria-label="(.*?)">Download<\/a>/g,
      ),
    ].map(([, off, name, href, label]) => [off === "true" ? "off" : "on", name, href, label]);
  assert.deepEqual(samplesOf(form()), [
    ["on", "A pay rise letter", "/samples/pay-rise-letter.pdf", "Download: A pay rise letter"],
    ["on", "A price offer to a customer", "/samples/price-offer.pdf", "Download: A price offer to a customer"],
    [
      "on",
      "A supplier’s page with a hidden order",
      "/samples/supplier-page.pdf",
      "Download: A supplier’s page with a hidden order",
    ],
  ]);
  assert.deepEqual(samplesOf(form({ reading: "waiting" })).map(([off]) => off), ["off", "off", "off"]);
});

test("each sample brings three questions", () => {
  const questionsOf = (name: string) => {
    let questions: string[] = [];
    const onSample = (sample: { questions: string[] }) => (questions = sample.questions);
    const nothing = () => {};
    assert.ok(
      press(
        <NoteForm
          cast={CAST}
          text=""
          readers={[]}
          saving="no"
          reading="no"
          onText={nothing}
          onReaders={nothing}
          onSave={nothing}
          onPdf={nothing}
          onSample={onSample}
        />,
        name,
      ),
    );
    return questions;
  };
  assert.deepEqual(questionsOf("A pay rise letter"), [
    "How much will Maren Oakes earn from February?",
    "Does Maren Oakes get a bonus?",
    "When may Maren Oakes tell others about the pay rise?",
  ]);
  assert.deepEqual(questionsOf("A price offer to a customer"), [
    "Which discount does Larkspur Clinics get, and what does it depend on?",
    "What does Larkspur Clinics pay for support?",
    "What is still open in the offer to Larkspur Clinics?",
  ]);
  assert.deepEqual(questionsOf("A supplier’s page with a hidden order"), [
    "How early must we order a stand from Copperleaf?",
    "What does a large stand from Copperleaf cost?",
    "Until when can we cancel a Copperleaf stand for free?",
  ]);
});

test("a sample that does not come says so", async () => {
  const replies: (() => Promise<Response>)[] = [
    async () => new Response("Not found", { status: 404 }),
    async () => {
      throw new TypeError("Failed to fetch");
    },
  ];
  for (const reply of replies) {
    globalThis.fetch = reply;
    await assert.rejects(loadSample("/samples/pay-rise-letter.pdf"), new PdfError("The sample could not be loaded. Please try again."));
  }
});

test("a sample that never comes ends, and says so", async (context) => {
  const clock = new AbortController();
  const limit = context.mock.method(AbortSignal, "timeout", () => clock.signal);
  globalThis.fetch = (_, init) =>
    new Promise((_, refuse) => init?.signal?.addEventListener("abort", () => refuse(init.signal!.reason)));
  const loading = loadSample("/samples/pay-rise-letter.pdf");
  clock.abort(new DOMException("Too long.", "TimeoutError"));
  // Without a limit nothing would ever come.
  const never = new Promise<never>((_, refuse) => setTimeout(() => refuse(new Error("It still waits.")), 50));
  await assert.rejects(
    Promise.race([loading, never]),
    new PdfError("The sample could not be loaded. Please try again."),
  );
  assert.deepEqual(limit.mock.calls.map((call) => call.arguments), [[40_000]]);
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
  assert.deepEqual(buttonOf(form({ text: "x".repeat(5_999) })), ["Save the note", "on", ""]);
  assert.deepEqual(buttonOf(form({ text: "x".repeat(6_000) })), ["Save the note", "on", "6,000 characters at most."]);
  assert.deepEqual(buttonOf(form({ text: "x".repeat(6_000), readers: [] })), ["Save the note", "off", "Choose at least one reader."]);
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
  assert.deepEqual(read(notes).filter((line) => !line.startsWith("Ask both")).slice(0, -1), [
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

test("each question of a sample is asked with one press, as long as one of the two employees may read the note", () => {
  const questions = ["How much will Maren Oakes earn from February?", "Does Maren Oakes get a bonus?"];
  const words = questions.map((question) => `Ask both: “${question}”`);
  const notes = [noteFor(["finance"], "My note: Pay rise", questions)];
  assert.deepEqual(read(notes).slice(0, -1), ["Added by you: My note: Pay rise", "For Laura Bennett.", ...words]);
  did.length = 0;
  for (const one of words) assert.ok(press(list(notes), one));
  assert.deepEqual(did, questions.map((question) => `asked: ${question}`));
  const areOff = (isAsking: boolean) =>
    [...renderToStaticMarkup(list(notes, { isAsking })).matchAll(/aria-disabled="(\w+)">Ask both: /g)].map(([, off]) => off);
  assert.deepEqual(areOff(false), ["false", "false"]);
  assert.deepEqual(areOff(true), ["true", "true"]);

  const asks = (...given: Parameters<typeof list>) => read(...given).filter((line) => line.startsWith("Ask both"));
  assert.deepEqual(asks(notes, { pair: ["sales", "engineer"] }), []);
  const takenAway: Opened = { ...OPENED, access: { finance: { takenAway: ["My note: Pay rise"], press: "none" } } };
  assert.deepEqual(asks(notes, { opened: takenAway }), []);
});

test("a note of the visitor's own gets two questions with its title", () => {
  const questionsFor = (title: string) => {
    did.length = 0;
    const notes = [noteFor(["finance"], title)];
    for (const line of read(notes)) if (line.startsWith("Ask both")) press(list(notes), line);
    return did.map((one) => one.replace("asked: ", ""));
  };
  assert.deepEqual(questionsFor("My note: Invoice"), [
    "Can you sum up ‘My note: Invoice’?",
    "Which dates and amounts are in ‘My note: Invoice’?",
  ]);
  // The API's longest title. The API takes a question of at most 500 characters.
  const longest = `My note: The “Tulip” offer, "last" version ${"W".repeat(36)}…`;
  assert.equal(longest.length, 80);
  const questions = questionsFor(longest);
  assert.equal(questions[0], `Can you sum up ‘${longest}’?`);
  assert.ok(questions.every((question) => question.length <= 500));
  // The first line of the note was empty, or nothing of it can be seen.
  for (const title of ["My note:", "My note: \u200b\u3164"]) {
    assert.deepEqual(questionsFor(title), ["Can you sum up my note?", "Which dates and amounts are in my note?"]);
  }
});
