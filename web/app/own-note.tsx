import { type FormEvent, type Ref, useRef, useState } from "react";
import { SOURCE_NAMES } from "./answer-text";
import { ApiError, type CastMember, type Citation, type MemberRole } from "./api";
import { accessOf, type Opened } from "./columns";
import type { Pair } from "./conversations";
import { FromPdf, type Reading } from "./from-pdf";
import { Panel } from "./panel";
import { LONGEST_NOTE, PdfError, readPdf, SOMETHING_TO_SEE } from "./pdf";

/** A note that the visitor added. */
export type Note = { cited: Citation; readers: MemberRole[] };

type Saving = "no" | "waiting" | ApiError;

/** The link to the form for a note, and under it the notes of this visitor. The text and the ticks are kept while the form is closed. */
export function OwnNote({
  cast,
  pair,
  opened,
  notes,
  onAdd,
  onOpen,
}: {
  cast: CastMember[];
  pair: Pair;
  opened: Opened;
  notes: Note[];
  /** Fails with an `ApiError`. */
  onAdd: (text: string, readers: MemberRole[]) => Promise<void>;
  onOpen: (role: MemberRole, cited: Citation) => void;
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [text, setText] = useState("");
  // Until the visitor ticks something it is the employee on the left, so that the two columns differ.
  const [ticked, setTicked] = useState<MemberRole[] | null>(null);
  const [saving, setSaving] = useState<Saving>("no");
  const [reading, setReading] = useState<Reading>("no");
  /** What the text of a PDF took the place of. */
  const [replaced, setReplaced] = useState<{ text: string; ticked: MemberRole[] | null } | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const readers = ticked ?? [pair[0]];

  function save() {
    setSaving("waiting");
    onAdd(text.trim(), readers).then(() => {
      setText("");
      setTicked(null);
      setReplaced(null);
      setReading("no");
      setSaving("no");
      // Not only taken off the page: the browser gives the focus back when it closes.
      form.current?.closest("dialog")?.close();
    }, setSaving);
  }

  function pick(file: Blob) {
    setReading("waiting");
    // The text and the ticks can't change until then.
    readPdf(file).then((pdf) => {
      if (pdf.text !== text) setReplaced(SOMETHING_TO_SEE.test(text) ? { text, ticked } : null);
      setText(pdf.text);
      setReading({ message: pdf.message });
    }, setReading);
  }

  function putBack({ text, ticked }: NonNullable<typeof replaced>) {
    setText(text);
    setTicked(ticked);
    setReplaced(null);
    setReading("no");
    // The link that had the focus is gone.
    form.current?.querySelector("textarea")?.focus();
  }

  return (
    <>
      <div className="own-note">
        <button type="button" className="link" onClick={() => setIsOpen(true)}>
          Add a note of your own
        </button>
        {/* Closed while it was being saved: nobody would see it in the form. */}
        {!isOpen && saving instanceof ApiError && <NotSaved error={saving} />}
        <NoteList cast={cast} pair={pair} opened={opened} notes={notes} onOpen={onOpen} />
      </div>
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
            reading={reading}
            onText={setText}
            onReaders={setTicked}
            onSave={save}
            onPdf={pick}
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
      <FromPdf reading={reading} isOff={isBusy} onPick={onPdf} onPutBack={isBusy ? undefined : onPutBack} />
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
  onOpen,
}: {
  cast: CastMember[];
  pair: Pair;
  opened: Opened;
  notes: Note[];
  onOpen: (role: MemberRole, cited: Citation) => void;
}) {
  const nameOf = (role: MemberRole) => cast.find((one) => one.role === role)!.name;
  const newest = notes.at(-1);
  return (
    <>
      {notes.length > 0 && (
        <ul className="sources" aria-label="Your notes">
          {notes.map(({ cited, readers }) => (
            <li key={cited.document_id}>
              <button type="button" onClick={() => onOpen(readers.find((role) => pair.includes(role)) ?? readers[0]!, cited)}>
                {`${SOURCE_NAMES.note}: ${cited.title}`}
              </button>
              <p>For {NAMES.format(readers.map(nameOf))}.</p>
            </li>
          ))}
        </ul>
      )}
      {/* There before the first note, or a screen reader would not read it out. */}
      <p role="status">{newest && statusOf(newest, pair, opened, nameOf)}</p>
    </>
  );
}

// British, because the American one puts a comma before the "and".
const NAMES = new Intl.ListFormat("en-GB");

function statusOf({ cited, readers }: Note, pair: Pair, opened: Opened, nameOf: (role: MemberRole) => string): string {
  const mayRead = (role: MemberRole) =>
    readers.includes(role) && !accessOf(opened, role).takenAway.includes(cited.document_id);
  const [left, right] = [nameOf(pair[0]), nameOf(pair[1])];
  if (pair[0] === pair[1]) {
    if (mayRead(pair[0])) return `Saved. ${left} may read it. Ask about it.`;
    const not = `Saved. ${left} may not read it`;
    return readers.includes(pair[0]) ? `${not} now.` : `${not}. Choose one of its readers at the top.`;
  }
  if (pair.every(mayRead)) return `Saved. ${left} and ${right} may both read it. Ask both about it.`;
  if (mayRead(pair[0])) return `Saved. ${left} may read it, ${right} may not. Ask both about it.`;
  if (mayRead(pair[1])) return `Saved. ${right} may read it, ${left} may not. Ask both about it.`;
  const neither = `Saved. Neither ${left} nor ${right} may read it`;
  // Then a reader is at the top already, and only their access is gone.
  return pair.some((role) => readers.includes(role)) ? `${neither} now.` : `${neither}. Choose one of its readers at the top.`;
}
