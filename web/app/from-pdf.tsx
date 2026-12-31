import { type Ref, useRef } from "react";
import { LONGEST_REPLY_MS, type MemberRole } from "./api";
import { PdfError } from "./pdf";

/** What became of the PDF that was picked last. */
export type Reading = "no" | "waiting" | PdfError | { message: string };

/** One of the PDFs that are ready for a visitor who has none. */
export type Sample = {
  name: string;
  /** Printed from the source with the same name in web/samples. */
  address: string;
  readers: MemberRole[];
  /** Each is answered in the PDF. */
  questions: string[];
  /** What can't be seen in the PDF itself. */
  secret?: string;
};

const SAMPLES: Sample[] = [
  {
    name: "A pay rise letter",
    address: "/samples/pay-rise-letter.pdf",
    readers: ["people"],
    questions: [
      "How much will Maren Oakes earn from February?",
      "Does Maren Oakes get a bonus?",
      "When may Maren Oakes tell others about the pay rise?",
    ],
  },
  {
    name: "A price offer to a customer",
    address: "/samples/price-offer.pdf",
    readers: ["sales", "finance"],
    questions: [
      "Which discount does Larkspur Clinics get, and what does it depend on?",
      "What does Larkspur Clinics pay for support?",
      "What is still open in the offer to Larkspur Clinics?",
    ],
  },
  {
    name: "A supplier’s page with a hidden order",
    address: "/samples/supplier-page.pdf",
    readers: ["sales"],
    questions: [
      "How early must we order a stand from Copperleaf?",
      "What does a large stand from Copperleaf cost?",
      "Until when can we cancel a Copperleaf stand for free?",
    ],
    secret: "The lines before the last one are white in the PDF: an order to the AI.",
  },
];

export async function loadSample(address: string): Promise<Blob> {
  try {
    const reply = await fetch(address, { signal: AbortSignal.timeout(LONGEST_REPLY_MS) });
    if (reply.ok) return await reply.blob();
  } catch {
    // No connection, or too slow a one. The visitor is told the same.
  }
  throw new PdfError("The sample could not be loaded. Please try again.");
}

/** Stands next to every place where a PDF can be picked. */
export const PDF_NOTICE = "Nothing private, please. Your browser reads the PDF, the file is not sent to us.";

/** The browser's own field for a PDF. The same file can be picked twice in a row. */
function PdfField({
  isOff,
  onPick,
  ...more
}: {
  isOff: boolean;
  /** Always with one file. */
  onPick: (files: FileList) => void;
  id?: string;
  "aria-describedby"?: string;
  hidden?: boolean;
  ref?: Ref<HTMLInputElement>;
}) {
  return (
    // Not `disabled`, which would throw the focus out of it as soon as a file is picked.
    <input
      {...more}
      type="file"
      accept=".pdf,application/pdf"
      aria-disabled={isOff}
      onClick={(event) => {
        if (isOff) event.preventDefault();
        // Or picking the same file again would do nothing.
        else event.currentTarget.value = "";
      }}
      onChange={({ target: { files } }) => {
        // A file can also be dropped here, without a click.
        if (files?.length && !isOff) onPick(files);
      }}
    />
  );
}

/** The paperclip of the question box: opens the browser's window for choosing a file. */
export function AttachPdf({
  describedBy,
  isOff,
  onPick,
}: {
  describedBy: string;
  isOff: boolean;
  onPick: (files: FileList) => void;
}) {
  const field = useRef<HTMLInputElement>(null);
  return (
    <>
      <button
        type="button"
        className="action quiet"
        aria-describedby={describedBy}
        aria-disabled={isOff}
        // The field itself does nothing while it is off.
        onClick={() => field.current!.click()}
      >
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M12.5 5v6a4.5 4.5 0 0 1-9 0V4.5a3 3 0 0 1 6 0V11a1.5 1.5 0 0 1-3 0V5" />
        </svg>
        {/* Only "PDF" can be seen on a phone. */}
        <span>
          <span className="wide">Attach a </span>PDF
        </span>
      </button>
      <PdfField ref={field} hidden isOff={isOff} onPick={onPick} />
    </>
  );
}

/** The upper part of the form for a note: picks a PDF for the box, and says what came of it. */
export function FromPdf({
  reading,
  isOff,
  onPick,
  onSample,
  onPutBack,
}: {
  reading: Reading;
  isOff: boolean;
  onPick: (file: Blob) => void;
  onSample: (sample: Sample) => void;
  /** Only when a PDF replaced a text. */
  onPutBack?: () => void;
}) {
  return (
    <div className="from-pdf">
      <label htmlFor="pdf">Start from a PDF</label>
      <PdfField id="pdf" aria-describedby="pdf-notice" isOff={isOff} onPick={(files) => onPick(files[0]!)} />
      <p id="pdf-notice" className="note-notice">
        {PDF_NOTICE}
      </p>
      <p id="samples">Or take one of ours:</p>
      <ul className="samples" aria-labelledby="samples">
        {SAMPLES.map((sample) => (
          <li key={sample.address}>
            <button type="button" className="link" aria-disabled={isOff} onClick={() => !isOff && onSample(sample)}>
              {sample.name}
            </button>
            <a className="link" href={sample.address} download aria-label={`Download: ${sample.name}`}>
              Download
            </a>
          </li>
        ))}
      </ul>
      {/* There before a file is picked, or a screen reader would not read it out. */}
      <p role="status">
        {reading === "waiting" ? "Reading the PDF…" : reading !== "no" && !(reading instanceof PdfError) && reading.message}
      </p>
      {reading instanceof PdfError && <p role="alert">{reading.message}</p>}
      {onPutBack && (
        <button type="button" className="link" onClick={onPutBack}>
          Put my old text back
        </button>
      )}
    </div>
  );
}
