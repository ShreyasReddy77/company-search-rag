import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { cut, type Piece, readPdf, textOf } from "../app/pdf";

const loaded: string[] = [];
registerHooks({
  resolve(name, context, next) {
    if (name.startsWith("pdfjs-dist")) loaded.push(name);
    return next(name, context);
  },
});

/** A piece as pdf.js gives it: where it begins, how wide and how high it is, and whether the printed line ends with it. */
const piece = (str: string, left: number, y: number, width: number, hasEOL = true, height = 12): Piece => ({
  str,
  width,
  height: str.trim() ? height : 0,
  transform: [12, 0, 0, 12, left, y],
  hasEOL,
});

test("a file over 5 MB is refused before the library is loaded", async () => {
  const megabytes = 5 * 1024 * 1024;
  const tooBig = new Blob(["%PDF-1.7", "x".repeat(megabytes - 7)]);
  await assert.rejects(readPdf(tooBig), { message: "This PDF is larger than 5 MB. Please choose a smaller one." });
  // Exactly 5 MB are not too big, but this is something else.
  await assert.rejects(readPdf(new Blob(["x".repeat(megabytes)])), { message: "This file is not a PDF." });
  await assert.rejects(readPdf(new Blob([])), { message: "This file is not a PDF." });
  assert.deepEqual(loaded, []);
  // A PDF does load it. Node has no worker as browsers have, so it goes no further here.
  await assert.rejects(readPdf(new Blob(["%PDF-1.7"])));
  assert.deepEqual(loaded, ["pdfjs-dist/legacy/build/pdf.mjs"]);
});

test("a longer text is cut at 6,000 characters, never in the middle of an emoji, and the message says so", () => {
  const isCut = "This PDF is longer than a note can be. Only its first 6,000 characters are in the box.";
  assert.deepEqual(cut("x".repeat(6_001), false), { text: "x".repeat(6_000), message: isCut });
  // An emoji is two of JavaScript's characters.
  assert.deepEqual(cut(`${"x".repeat(5_999)}🦓`, true), { text: "x".repeat(5_999), message: isCut });
  const whole = `${"x".repeat(5_998)}🦓`;
  assert.deepEqual(cut(whole, false), { text: whole, message: "The text is in the box. Change it if you like." });
  assert.deepEqual(cut("One line.", true), { text: "One line.", message: "Only the first 20 pages were read." });
});

test("a PDF without a text that can be seen is told so", () => {
  for (const text of ["", " \n", "\u200b\u3164"]) {
    assert.throws(() => cut(text, false), { message: "There is no text in this PDF. It may be a scan or a picture." });
  }
});

test("the text of a page", () => {
  // The places are those of real files that Chrome printed.
  const offer = [
    piece("Price offer for Larkspur Clinics", 68, 753, 321, false, 20),
    piece("", 68, 718, 0),
    piece("From Avery Johnson, Redwood Inference. For Sales and", 68, 718, 437),
    piece("Finance only.", 68, 700, 70, false),
    piece("", 68, 668, 0),
    piece("What we offer", 68, 668, 102, false, 14),
    piece("", 98, 637, 0),
    piece("Support day and night.", 98, 637, 327),
    piece("Payment every three months, in advance.", 98, 617, 218, false),
  ];
  assert.equal(
    textOf(offer),
    "Price offer for Larkspur Clinics\nFrom Avery Johnson, Redwood Inference. For Sales and Finance only.\n\n" +
      "What we offer\n\nSupport day and night.\nPayment every three months, in advance.",
  );

  // Two whole lines: a paragraph begins after a gap of 30, not of 18.
  // So does a point of a list after one of 21, though the line before it is a whole one.
  const letter = [
    piece("Support day and night, free in the first year.", 68, 533, 450),
    piece("The discount holds only if they sign.", 68, 512, 452),
    piece("They pay it back.", 68, 494, 440),
    piece("Still open: they want their data to stay in Europe.", 68, 464, 435),
  ];
  assert.equal(
    textOf(letter),
    "Support day and night, free in the first year.\nThe discount holds only if they sign. They pay it back.\n\nStill open: they want their data to stay in Europe.",
  );

  const table = [
    piece("Item", 226, 723, 19, false, 10),
    piece(" ", 245, 723, 43, false),
    piece("Pieces", 288, 723, 30, true, 10),
    piece("Paper cups", 226, 705, 51, false, 10),
    piece(" ", 276, 705, 12, false),
    piece("500", 288, 705, 17, true, 10),
    piece("Prices end on 31 January.", 78, 636, 260, false, 10),
  ];
  assert.equal(textOf(table), "Item Pieces\nPaper cups 500\n\nPrices end on 31 January.");

  // The API refuses a NUL, which some fonts give for a letter, and half an emoji.
  assert.equal(textOf([piece("He\0llo \ud83d and 🦓\u0007", 68, 700, 100)]), "Hello  and 🦓");
  assert.equal(textOf([]), "");
});
