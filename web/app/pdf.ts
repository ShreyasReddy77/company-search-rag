/** Takes the text out of a PDF, in the visitor's browser. Hides the library, its worker, the limits and how lines become
 * paragraphs. */

/** As in visitor_documents.py. */
export const LONGEST_NOTE = 6000;
export const LARGEST_PDF_MB = 5;
export const MOST_PAGES = 20;
export const LONGEST_READING_SECONDS = 10;
// For the library, and again for its worker. Both together are half a megabyte, so a slow phone has enough time.
export const LONGEST_LOADING_SECONDS = 60;

// The first bytes of a PDF hold it, but not always the very first.
const HEADER_BYTES = 1024;

// As in api.py: more than spaces, control characters and what no font shows, such as a zero-width space.
export const SOMETHING_TO_SEE = /[^\s\p{Cc}\p{DI}]/u;

/** A line longer than this share of the longest one was wrapped. */
const WRAPPED_WIDTH = 0.8;
/** Above this distance between two lines, in letter heights, a new paragraph begins. */
const PARAGRAPH_GAP = 2;
/** Below this one a wrapped line goes on in the next. */
const LINE_GAP = 1.7;

const NOT_LOADED = "The PDF reader could not be loaded. Please try again.";
const BROKEN = "This PDF is broken and can’t be read.";

/** What the visitor is told when nothing can be taken out of the file. */
export class PdfError extends Error {}

/** What is used here of a piece of text as pdf.js gives it. */
export type Piece = { str: string; width: number; height: number; transform: number[]; hasEOL: boolean };

export type PdfText = { text: string; message: string };

export async function readPdf(file: Blob): Promise<PdfText> {
  if (file.size > LARGEST_PDF_MB * 1024 * 1024) {
    throw new PdfError(`This PDF is larger than ${LARGEST_PDF_MB} MB. Please choose a smaller one.`);
  }
  const header = await file.slice(0, HEADER_BYTES).text().catch(() => {
    // The file was moved or deleted after it was picked.
    throw new PdfError(BROKEN);
  });
  if (!header.includes("%PDF-")) throw new PdfError("This file is not a PDF.");
  // Only now, so that nobody else loads it.
  const { getDocument, GlobalWorkerOptions, PasswordException } = await inTime(import("pdfjs-dist/legacy/build/pdf.mjs"));
  // A worker of our own for each file: ending it is the only thing that stops a file that is slow on purpose.
  const worker = new Worker(new URL("pdfjs-dist/legacy/build/pdf.worker.min.mjs", import.meta.url), { type: "module" });
  let clock: number | undefined;
  const stopped = new Promise<never>((_, reject) => {
    const stopAfter = (seconds: number, message: string) => {
      clearTimeout(clock);
      clock = window.setTimeout(() => reject(new PdfError(message)), seconds * 1000);
    };
    stopAfter(LONGEST_LOADING_SECONDS, NOT_LOADED);
    worker.addEventListener("error", () => reject(new PdfError(NOT_LOADED)));
    // Its first message says that it is there. A slow line does not count against the file.
    worker.addEventListener(
      "message",
      () => stopAfter(LONGEST_READING_SECONDS, "Reading this PDF takes too long. Please try another one."),
      { once: true },
    );
  });
  const read = async (): Promise<PdfText> => {
    GlobalWorkerOptions.workerPort = worker;
    const data = await file.arrayBuffer();
    const pdf = await getDocument({ data, verbosity: 0, disableFontFace: true, useWorkerFetch: false }).promise;
    const pages: string[] = [];
    const last = Math.min(pdf.numPages, MOST_PAGES);
    let length = 0;
    // One character more than fits shows that there is more.
    for (let number = 1; number <= last && length <= LONGEST_NOTE; number++) {
      const { items } = await (await pdf.getPage(number)).getTextContent();
      const page = textOf(items.filter((item) => "str" in item));
      if (page) pages.push(page);
      length = pages.join("\n\n").length;
    }
    return cut(pages.join("\n\n"), pdf.numPages > MOST_PAGES);
  };
  try {
    return await Promise.race([read(), stopped]);
  } catch (error) {
    if (error instanceof PdfError) throw error;
    if (error instanceof PasswordException) {
      throw new PdfError("This PDF is locked with a password. Save it without one and try again.");
    }
    // The library has many kinds of errors for a file that is not as it should be.
    throw new PdfError(BROKEN);
  } finally {
    clearTimeout(clock);
    worker.terminate();
  }
}

/** The library, or the message that it did not come. */
async function inTime<Library>(library: Promise<Library>): Promise<Library> {
  let clock: ReturnType<typeof setTimeout>;
  const tooLong = new Promise<never>((_, reject) => {
    clock = setTimeout(reject, LONGEST_LOADING_SECONDS * 1000);
  });
  return Promise.race([library, tooLong])
    .catch(() => {
      throw new PdfError(NOT_LOADED);
    })
    .finally(() => clearTimeout(clock));
}

/** What fits into a note, and what the visitor is told about it. */
export function cut(text: string, hasMorePages: boolean): PdfText {
  if (!SOMETHING_TO_SEE.test(text)) {
    throw new PdfError("There is no text in this PDF. It may be a scan or a picture.");
  }
  if (text.length > LONGEST_NOTE) {
    return {
      text: text.slice(0, LONGEST_NOTE).replace(/\p{Cs}$/u, ""),
      message: `This PDF is longer than a note can be. Only its first ${LONGEST_NOTE.toLocaleString("en")} characters are in the box.`,
    };
  }
  const isWhole = "The text is in the box. Change it if you like.";
  return { text, message: hasMorePages ? `Only the first ${MOST_PAGES} pages were read.` : isWhole };
}

/** The text of one page. A line that is as long as the longest ones was wrapped, so it goes on in the next one; a wide gap is a
 * new paragraph. */
export function textOf(pieces: Piece[]): string {
  type Line = { text: string; left: number; right: number; y: number; height: number };
  const lines: Line[] = [];
  let line: Line | null = null;
  for (const { str, width, height, transform, hasEOL } of pieces) {
    // An empty piece only ends a line, and stands where the next one begins.
    if (str.trim()) {
      const [left, y] = [transform[4]!, transform[5]!];
      line ??= { text: "", left, right: left, y, height };
      line.right = left + width;
      line.height = Math.max(line.height, height);
    }
    if (line) line.text += str;
    if (hasEOL && line) {
      lines.push(line);
      line = null;
    }
  }
  if (line) lines.push(line);
  const widest = Math.max(0, ...lines.map(({ left, right }) => right - left));
  return lines
    .map(({ text, left, right, y, height }, place) => {
      const next = lines[place + 1];
      if (!next) return text;
      const gap = Math.abs(y - next.y);
      const wasWrapped = right - left > WRAPPED_WIDTH * widest;
      if (gap > PARAGRAPH_GAP * height && next.y < y) return `${text}\n\n`;
      return wasWrapped && (gap < LINE_GAP * height || next.y > y) ? `${text.trimEnd()} ` : `${text}\n`;
    })
    .join("")
    // Postgres and the API refuse a NUL, which some fonts give for a letter, and half an emoji.
    .replace(/\p{Cs}|[^\P{Cc}\n]/gu, "")
    .trim();
}
