import { useEffect, useRef, useState } from "react";
import { SOURCE_NAMES } from "./answer-text";
import { ApiError, asEmployee, type Citation, type MemberRole, type OpenedDocument as Opened } from "./api";
import { Problem } from "./opening";

/** The whole document that an answer cites, over the page. Asked for with the employee's own token, so it may be gone by now. */
export function OpenedDocument({ role, cited, onClose }: { role: MemberRole; cited: Citation; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [opened, setOpened] = useState<Opened | ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);

  // The browser keeps the focus inside, closes it with Escape and gives the focus back.
  useEffect(() => dialog.current?.showModal(), []);

  useEffect(() => {
    let isCurrent = true;
    asEmployee(role)
      .openDocument(cited.document_id)
      .catch((error: ApiError) => error)
      .then((reply) => isCurrent && setOpened(reply));
    return () => {
      isCurrent = false;
    };
  }, [role, cited.document_id, attempt]);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="document-title"
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && dialog.current.close()}
    >
      <div className="document">
        <header>
          <div>
            <p className="tool">{SOURCE_NAMES[cited.source]}</p>
            <h2 id="document-title">{cited.title}</h2>
          </div>
          <button type="button" className="link" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </header>
        {opened === null && <p role="status">Loading…</p>}
        {opened instanceof ApiError && (
          <Problem
            message={opened.message}
            action="Try again"
            onAction={() => {
              setOpened(null);
              setAttempt(attempt + 1);
            }}
          />
        )}
        {opened !== null && !(opened instanceof ApiError) && <p className="content">{opened.content}</p>}
      </div>
    </dialog>
  );
}
