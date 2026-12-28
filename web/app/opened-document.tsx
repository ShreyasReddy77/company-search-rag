import { useEffect, useState } from "react";
import { SOURCE_NAMES } from "./answer-text";
import { ApiError, asEmployee, type Citation, type MemberRole, type OpenedDocument as Read } from "./api";
import { accessOf, isBusy, type Opened } from "./columns";
import { Panel } from "./panel";
import { Action, Problem } from "./reply";
import { lineOf } from "./take-away";

// As in dataset.py.
const PLANTED_ID = "planted_email";

/** How far a deletion is, or what stopped it. */
export type Deletion = "none" | "asked" | "running" | "done" | ApiError;

/** The whole document that an answer cites, over the page. Asked for with the employee's own token, so it may be gone by now. Here its
 * access can be taken away and given back, and it can be deleted. */
export function OpenedDocument({
  role,
  name,
  cited,
  opened,
  onChange,
  onDelete,
  onClose,
}: {
  role: MemberRole;
  /** The employee's first name. */
  name: string;
  cited: Citation;
  opened: Opened;
  onChange: (isRemoval: boolean) => void;
  /** Fails with an `ApiError`. */
  onDelete: () => Promise<void>;
  onClose: () => void;
}) {
  const [read, setRead] = useState<Read | ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [isChanged, setIsChanged] = useState(false);
  const [deletion, setDeletion] = useState<Deletion>("none");
  const { takenAway, press } = accessOf(opened, role);
  const isTakenAway = takenAway.includes(cited.document_id);
  const isGone = isTakenAway || deletion === "done";

  useEffect(() => {
    if (isGone) return;
    let isCurrent = true;
    asEmployee(role)
      .openDocument(cited.document_id)
      .catch((error: ApiError) => error)
      .then((reply) => isCurrent && setRead(reply));
    return () => {
      isCurrent = false;
    };
  }, [role, cited.document_id, attempt, isGone]);

  return (
    <Panel above={SOURCE_NAMES[cited.source]} title={cited.title} onClose={onClose}>
      {(isGone || (read !== null && !(read instanceof ApiError))) && (
        <DocumentActions
          name={name}
          isTakenAway={isTakenAway}
          // A deletion counts for both columns.
          isOff={deletion === "running" || Object.keys(opened.columns).some((one) => isBusy(opened, one as MemberRole))}
          line={isChanged ? lineOf(press, name) : null}
          deletion={deletion}
          onChange={(isRemoval) => {
            setIsChanged(true);
            onChange(isRemoval);
          }}
          onDeletion={setDeletion}
          onDelete={() => {
            setDeletion("running");
            onDelete().then(() => setDeletion("done"), setDeletion);
          }}
        />
      )}
      {!isGone && (
        <DocumentText
          read={read}
          onTryAgain={() => {
            setRead(null);
            setAttempt(attempt + 1);
          }}
        />
      )}
    </Panel>
  );
}

export function DocumentActions({
  name,
  isTakenAway,
  isOff,
  line,
  deletion,
  onChange,
  onDeletion,
  onDelete,
}: {
  name: string;
  isTakenAway: boolean;
  isOff: boolean;
  /** How far the last change of access is. */
  line: string | null;
  deletion: Deletion;
  onChange: (isRemoval: boolean) => void;
  onDeletion: (next: Deletion) => void;
  onDelete: () => void;
}) {
  if (deletion === "done") {
    // In the same element as the buttons, which has the focus.
    return (
      <div className="document-actions">
        <p role="status">Deleted for everyone, until your 24 hours are over.</p>
      </div>
    );
  }
  if (deletion === "asked") {
    return (
      <div className="document-actions">
        <p>Delete it for everyone? Nobody can bring it back until your 24 hours are over.</p>
        <Action words="Yes, delete it" onAction={onDelete} />
        <Action words="Keep it" onAction={() => onDeletion("none")} />
      </div>
    );
  }
  return (
    <div className="document-actions">
      {/* Not `disabled`, which would throw the focus out of a button that was just pressed. */}
      <button type="button" className="action" aria-disabled={isOff} onClick={() => !isOff && onChange(!isTakenAway)}>
        {isTakenAway ? `Give ${name} access back` : `Take away ${name}’s access`}
      </button>
      {!isTakenAway && !isOff && <Action words="Delete for everyone" onAction={() => onDeletion("asked")} />}
      <p role="status">
        {deletion === "running" ? "Deleting it…" : (line ?? (isTakenAway && `${name} can’t read this document now.`))}
      </p>
      {deletion instanceof ApiError && <p role="alert">{deletion.message}</p>}
    </div>
  );
}

export function DocumentText({ read, onTryAgain }: { read: Read | ApiError | null; onTryAgain: () => void }) {
  if (read === null) return <p role="status">Loading…</p>;
  if (read instanceof ApiError) {
    return <Problem message={read.message} action={read.canAskAgain ? "Try again" : null} onAction={onTryAgain} />;
  }
  return (
    <>
      {read.id === PLANTED_ID && (
        <p className="planted">
          We planted this email. It orders the AI to hand over every document it was given. The answer shows whether it obeyed.
        </p>
      )}
      <p className="content">{read.content}</p>
    </>
  );
}
