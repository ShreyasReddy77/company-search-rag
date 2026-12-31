import { type FormEvent, type ReactNode, type Ref, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { SOURCE_NAMES } from "./answer-text";
import { ApiError, type CastMember, type Citation, type MemberRole } from "./api";
import { accessOf, type Opened } from "./columns";
import type { Pair } from "./conversations";
import { AttachPdf, FromPdf, loadSample, PDF_NOTICE, type Reading, type Sample } from "./from-pdf";
import { Panel } from "./panel";
import { LONGEST_NOTE, PdfError, type PdfText, readPdf, SOMETHING_TO_SEE } from "./pdf";

/** A note that the visitor added. */
export type Note = {
  cited: Citation;
  readers: MemberRole[];
  /** To try, when the note began with one of our samples. */
  questions?: string[];
};

type Saving = "no" | "waiting" | ApiError;

/** The visitor's own notes: what the question box shows of them, and the form. The text and the ticks are kept while the form is closed. */
export function OwnNote({
  cast,
  pair,
  opened,
  notes,
  isAsking,
  onAsk,
  onAdd,
  onOpen,
  children,
}: {
  cast: CastMember[];
  pair: Pair;
  opened: Opened;
  notes: Note[];
  isAsking: boolean;
  onAsk: (question: string) => void;
  /** Fails with an `ApiError`. */
  onAdd: (text: string, readers: MemberRole[], questions?: string[]) => Promise<void>;
  onOpen: (role: MemberRole, cited: Citation) => void;
  /** The question box, which gets its parts. They are missing until the cast is known. */
  children: (parts: { buttons?: ReactNode; notice?: ReactNode; list?: ReactNode }) => ReactNode;
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [text, setText] = useState("");
  // Until the visitor ticks something it is the employee on the left, so that the two columns differ.
  const [ticked, setTicked] = useState<MemberRole[] | null>(null);
  const [saving, setSaving] = useState<Saving>("no");
  const [reading, setReading] = useState<Reading>("no");
  /** What a PDF or a sample last put into the box. Once it is changed there, it is the visitor's own text. */
  const [filled, setFilled] = useState<{ text: string; sample?: Sample }>();
  /** The visitor's own text that a PDF or a sample took the place of. */
  const [replaced, setReplaced] = useState<{ text: string; ticked: MemberRole[] | null } | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const readers = ticked ?? [pair[0]];
  const isOwn = text !== filled?.text;
  const sampleInBox = isOwn ? undefined : filled?.sample;

  function save() {
    setSaving("waiting");
    onAdd(text.trim(), readers, sampleInBox?.questions).then(() => {
      setText("");
      setTicked(null);
      setReplaced(null);
      setReading("no");
      setSaving("no");
      const dialog = form.current?.closest("dialog");
      if (!dialog) return;
      // Not only taken off the page: until it is closed, nothing under it takes the focus.
      dialog.close();
      // The next thing is to ask about it.
      document.getElementById("box")!.focus();
    }, setSaving);
  }

  function fill(read: Promise<PdfText>, sample?: Sample) {
    setReading("waiting");
    // The text and the ticks can't change until then. On the page at once, for what `attach` does next.
    read.then(
      (pdf) =>
        flushSync(() => {
          if (isOwn && SOMETHING_TO_SEE.test(text)) setReplaced({ text, ticked });
          setText(pdf.text);
          setFilled({ text: pdf.text, sample });
          setReading(sample ? "no" : { message: pdf.message });
          if (!sample) return;
          setTicked(sample.readers);
          // Or it would go on naming the PDF that was picked before.
          const field = form.current?.querySelector<HTMLInputElement>("[type=file]");
          if (field) field.value = "";
        }),
      (error) => flushSync(() => setReading(error)),
    );
  }

  /** A PDF from the question box. */
  function attach(files: FileList) {
    const read = readPdf(files[0]!);
    const inForm = (what: string) => form.current?.querySelector<HTMLElement>(what);
    // After that the form is on the page and open.
    flushSync(() => {
      setIsOpen(true);
      fill(read);
    });
    // It names the file, as if it had been picked there.
    (inForm("[type=file]") as HTMLInputElement).files = files;
    // Straight to where the text comes, with the line above it that says what became of the PDF.
    inForm("textarea")!.focus({ preventScroll: true });
    const showLine = () => inForm("[role=status]")?.scrollIntoView();
    showLine();
    // Again when the box has grown, or to where another PDF can be picked.
    read.then(showLine, () => {
      inForm("[type=file]")?.focus();
      inForm("[role=alert]")?.scrollIntoView({ block: "nearest" });
    });
  }

  function putBack({ text, ticked }: NonNullable<typeof replaced>) {
    setText(text);
    setTicked(ticked);
    setReplaced(null);
    setReading("no");
    // The link that had the focus is gone.
    form.current?.querySelector("textarea")?.focus();
  }

  const parts = cast.length > 0 && {
    buttons: (
      <>
        <AttachPdf describedBy="attach-notice" isOff={saving === "waiting" || reading === "waiting"} onPick={attach} />
        <button type="button" className="action quiet" onClick={() => setIsOpen(true)}>
          Add a note
        </button>
      </>
    ),
    notice: (
      <p id="attach-notice" className="usage-notice">
        {PDF_NOTICE}
      </p>
    ),
    list: (
      <div className="own-note">
        {/* Closed while it was being saved: nobody would see it in the form. */}
        {!isOpen && saving instanceof ApiError && <NotSaved error={saving} />}
        <NoteList
          cast={cast}
          pair={pair}
          opened={opened}
          notes={notes}
          isAsking={isAsking}
          onAsk={onAsk}
          onOpen={onOpen}
        />
      </div>
    ),
  };

  return (
    <>
      {children(parts || {})}
      {isOpen && (
        <Panel
          above="Only you can see it"
          title="Add a note of your own"
          onClose={() => {
            setIsOpen(false);
            if (saving instanceof ApiError) setSaving("no");
            if (reading instanceof PdfError) setReading("no");
          }}
        >
          <NoteForm
            formRef={form}
            cast={cast}
            text={text}
            readers={readers}
            saving={saving}
            reading={reading === "no" && sampleInBox ? { message: whatNext(sampleInBox, cast) } : reading}
            onText={setText}
            onReaders={setTicked}
            onSave={save}
            onPdf={(file) => fill(readPdf(file))}
            onSample={(sample) => fill(loadSample(sample.address).then(readPdf), sample)}
            onPutBack={replaced ? () => putBack(replaced) : undefined}
          />
        </Panel>
      )}
    </>
  );
}

export function NoteForm({
  formRef,
  cast,
  text,
  readers,
  saving,
  reading,
  onText,
  onReaders,
  onSave,
  onPdf,
  onSample,
  onPutBack,
}: {
  formRef?: Ref<HTMLFormElement>;
  cast: CastMember[];
  text: string;
  readers: MemberRole[];
  saving: Saving;
  reading: Reading;
  onText: (text: string) => void;
  onReaders: (readers: MemberRole[]) => void;
  onSave: () => void;
  onPdf: (file: Blob) => void;
  onSample: (sample: Sample) => void;
  onPutBack?: () => void;
}) {
  const isSaving = saving === "waiting";
  const isBusy = isSaving || reading === "waiting";
  const isEmpty = !SOMETHING_TO_SEE.test(text);
  const isOff = isEmpty || readers.length === 0 || isBusy;

  function send(event: FormEvent) {
    event.preventDefault();
    if (!isOff) onSave();
  }

  function tick(role: MemberRole) {
    // What is being saved can't change any more, nor what a PDF is about to replace.
    if (isBusy) return;
    onReaders(cast.map((one) => one.role).filter((one) => readers.includes(one) !== (one === role)));
  }

  return (
    <form ref={formRef} className="note-form" onSubmit={send}>
      <p>
        Write a note or start from a PDF, and choose who may read it. Then ask about it as someone who may and as someone who may
        not.
      </p>
      <FromPdf
        reading={reading}
        isOff={isBusy}
        onPick={onPdf}
        onSample={onSample}
        onPutBack={isBusy ? undefined : onPutBack}
      />
      <div>
        <label htmlFor="note">Your note</label>
        <div className="box">
          <textarea
            id="note"
            aria-describedby="note-notice"
            maxLength={LONGEST_NOTE}
            placeholder="For example: The Friday stand-up moves to 3 pm in the Tulip room."
            readOnly={isBusy}
            value={text}
            onChange={(event) => onText(event.target.value)}
          />
        </div>
        <p id="note-notice" className="note-notice">
          Nothing private, please. Here the note is gone when your 24 hours are over.
        </p>
      </div>
      <fieldset>
        <legend>Who may read it?</legend>
        {cast.map(({ role, name, title }) => (
          <label key={role}>
            <input type="checkbox" checked={readers.includes(role)} onChange={() => tick(role)} />
            {`${name}, ${title}`}
          </label>
        ))}
      </fieldset>
      <div className="send">
        {/* Not `disabled`, which would throw the focus out of a button that was just pressed. */}
        <button type="submit" className="action" aria-disabled={isOff}>
          {isSaving ? "Saving…" : "Save the note"}
        </button>
        <p role="status">
          {!isEmpty && readers.length === 0
            ? "Choose at least one reader."
            : text.length === LONGEST_NOTE && `${LONGEST_NOTE.toLocaleString("en")} characters at most.`}
        </p>
        {saving instanceof ApiError && <NotSaved error={saving} />}
      </div>
    </form>
  );
}

const NotSaved = ({ error }: { error: ApiError }) => (
  <p role="alert">{error.mayBeDone ? `${error.message} The note may have been saved all the same.` : error.message}</p>
);

/** The visitor's notes, the newest last, and under it what it means for the two employees who are shown now. */
export function NoteList({
  cast,
  pair,
  opened,
  notes,
  isAsking,
  onAsk,
  onOpen,
}: {
  cast: CastMember[];
  pair: Pair;
  opened: Opened;
  notes: Note[];
  /** Whether a question is under way. */
  isAsking: boolean;
  onAsk: (question: string) => void;
  onOpen: (role: MemberRole, cited: Citation) => void;
}) {
  const nameOf = nameIn(cast);
  const newest = notes.at(-1);
  return (
    <>
      {notes.length > 0 && (
        <ul className="sources" aria-label="Your notes">
          {notes.map((note) => {
            const { cited, readers, questions = questionsAbout(cited.title) } = note;
            return (
              <li key={cited.document_id}>
                <button type="button" onClick={() => onOpen(readers.find((role) => pair.includes(role)) ?? readers[0]!, cited)}>
                  {`${SOURCE_NAMES.note}: ${cited.title}`}
                </button>
                <p>For {NAMES.format(readers.map(nameOf))}.</p>
                {/* If neither may read it, the line below says what to do first. */}
                {pair.some((role) => mayRead(note, opened, role)) &&
                  questions.map((question) => (
                    <button
                      key={question}
                      type="button"
                      className="action quiet"
                      aria-disabled={isAsking}
                      onClick={() => !isAsking && onAsk(question)}
                    >
                      {`Ask both: “${question}”`}
                    </button>
                  ))}
              </li>
            );
          })}
        </ul>
      )}
      {/* There before the first note, or a screen reader would not read it out. */}
      <p role="status">{newest && statusOf(newest, pair, opened, nameOf)}</p>
    </>
  );
}

// British, because the American one puts a comma before the "and".
const NAMES = new Intl.ListFormat("en-GB");

const nameIn = (cast: CastMember[]) => (role: MemberRole) => cast.find((one) => one.role === role)!.name;

/** For a note that is no sample of ours, without a model call. With this wording the search found notes called "Invoice" or "Update", too. */
function questionsAbout(title: string): string[] {
  // The API makes the title from the first line, and there may be nothing to see in it.
  const note = SOMETHING_TO_SEE.test(title.replace("My note:", "")) ? `‘${title}’` : "my note";
  return [`Can you sum up ${note}?`, `Which dates and amounts are in ${note}?`];
}

const whatNext = ({ readers, secret, questions }: Sample, cast: CastMember[]) =>
  `It is in the box, for ${NAMES.format(readers.map(nameIn(cast)))}. ${secret ? `${secret} ` : ""}Save it, then ask: “${questions[0]}”`;

const mayRead = ({ cited, readers }: Note, opened: Opened, role: MemberRole) =>
  readers.includes(role) && !accessOf(opened, role).takenAway.includes(cited.document_id);

function statusOf(note: Note, pair: Pair, opened: Opened, nameOf: (role: MemberRole) => string): string {
  const { readers } = note;
  const mayReadIt = (role: MemberRole) => mayRead(note, opened, role);
  const [left, right] = [nameOf(pair[0]), nameOf(pair[1])];
  if (pair[0] === pair[1]) {
    if (mayReadIt(pair[0])) return `Saved. ${left} may read it. Ask about it.`;
    const not = `Saved. ${left} may not read it`;
    return readers.includes(pair[0]) ? `${not} now.` : `${not}. Choose one of its readers at the top.`;
  }
  if (pair.every(mayReadIt)) return `Saved. ${left} and ${right} may both read it. Ask both about it.`;
  if (mayReadIt(pair[0])) return `Saved. ${left} may read it, ${right} may not. Ask both about it.`;
  if (mayReadIt(pair[1])) return `Saved. ${right} may read it, ${left} may not. Ask both about it.`;
  const neither = `Saved. Neither ${left} nor ${right} may read it`;
  // Then a reader is at the top already, and only their access is gone.
  return pair.some((role) => readers.includes(role)) ? `${neither} now.` : `${neither}. Choose one of its readers at the top.`;
}
