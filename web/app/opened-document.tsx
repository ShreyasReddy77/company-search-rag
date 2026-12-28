import { useEffect, useState } from "react";
import { SOURCE_NAMES } from "./answer-text";
import { ApiError, asEmployee, type Citation, type MemberRole, type OpenedDocument as Opened } from "./api";
import { Panel } from "./panel";
import { Problem } from "./reply";

/** The whole document that an answer cites, over the page. Asked for with the employee's own token, so it may be gone by now. */
export function OpenedDocument({ role, cited, onClose }: { role: MemberRole; cited: Citation; onClose: () => void }) {
  const [opened, setOpened] = useState<Opened | ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);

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
    <Panel above={SOURCE_NAMES[cited.source]} title={cited.title} onClose={onClose}>
      <DocumentText
        opened={opened}
        onTryAgain={() => {
          setOpened(null);
          setAttempt(attempt + 1);
        }}
      />
    </Panel>
  );
}

export function DocumentText({ opened, onTryAgain }: { opened: Opened | ApiError | null; onTryAgain: () => void }) {
  if (opened === null) return <p role="status">Loading…</p>;
  if (opened instanceof ApiError) {
    return <Problem message={opened.message} action={opened.canAskAgain ? "Try again" : null} onAction={onTryAgain} />;
  }
  return <p className="content">{opened.content}</p>;
}
