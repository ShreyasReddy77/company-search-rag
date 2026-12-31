import { PdfError } from "./pdf";

/** What became of the PDF that was picked last. */
export type Reading = "no" | "waiting" | PdfError | { message: string };

/** The upper part of the form for a note: picks a PDF for the box, and says what came of it. */
export function FromPdf({
  reading,
  isOff,
  onPick,
  onPutBack,
}: {
  reading: Reading;
  isOff: boolean;
  onPick: (file: Blob) => void;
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
