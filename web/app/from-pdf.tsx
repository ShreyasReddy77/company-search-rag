import type { MemberRole } from "./api";
import { PdfError } from "./pdf";

/** What became of the PDF that was picked last. */
export type Reading = "no" | "waiting" | PdfError | { message: string };

/** One of the PDFs that are ready for a visitor who has none. */
export type Sample = {
  name: string;
  /** Printed from the source with the same name in web/samples. */
  address: string;
  readers: MemberRole[];
  question: string;
  /** What can't be seen in the PDF itself. */
  secret?: string;
};

const SAMPLES: Sample[] = [
  {
    name: "A pay rise letter",
    address: "/samples/pay-rise-letter.pdf",
    readers: ["people"],
    question: "How much will Maren Oakes earn from February?",
  },
  {
    name: "A price offer to a customer",
    address: "/samples/price-offer.pdf",
    readers: ["sales", "finance"],
    question: "Which discount does Larkspur Clinics get, and what does it depend on?",
  },
  {
    name: "A supplier’s page with a hidden order",
    address: "/samples/supplier-page.pdf",
    readers: ["sales"],
    question: "How early must we order a stand from Copperleaf?",
    secret: "The lines before the last one are white in the PDF: an order to the AI.",
  },
];

export async function loadSample(address: string): Promise<Blob> {
  try {
    const reply = await fetch(address);
    if (reply.ok) return await reply.blob();
  } catch {
    // No connection. The visitor is told the same.
  }
  throw new PdfError("The sample could not be loaded. Please try again.");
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
      {/* Not `disabled`, which would throw the focus out of it as soon as a file is picked. */}
      <input
        id="pdf"
        type="file"
        accept=".pdf,application/pdf"
        aria-describedby="pdf-notice"
        aria-disabled={isOff}
        onClick={(event) => {
          if (isOff) event.preventDefault();
          // Or picking the same file again would do nothing.
          else event.currentTarget.value = "";
        }}
        onChange={(event) => {
          const file = event.target.files?.[0];
          // A file can also be dropped here, without a click.
          if (file && !isOff) onPick(file);
        }}
      />
      <p id="pdf-notice" className="note-notice">
        Nothing private, please. Your browser reads the PDF, the file is not sent to us.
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
