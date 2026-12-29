import type { ReactNode, Ref } from "react";
import type { CastMember, Citation, MemberRole } from "./api";
import type { Column, Columns } from "./columns";
import type { Pair } from "./conversations";
import { Action, Problem, ReplyShown, USES_ONE } from "./reply";

/** What a column is called as long as the cast is not there. */
export const COLUMN_NAMES = ["First employee", "Second employee"] as const;

/** One question, already answered for two employees side by side. */
export function Opening({
  question,
  cast,
  pair,
  columns,
  questionRef,
  lampRefs,
  onChoose,
  onRetry,
  onAsk,
  onOpen,
  children,
}: {
  question: string;
  cast: CastMember[];
  pair: Pair;
  columns: Columns;
  questionRef?: Ref<HTMLHeadingElement>;
  lampRefs?: [Ref<HTMLDivElement>, Ref<HTMLDivElement>];
  onChoose: (pair: Pair) => void;
  onRetry: () => void;
  onAsk: (role: MemberRole) => void;
  onOpen: (role: MemberRole, cited: Citation) => void;
  /** Stands under the two answers. */
  children?: ReactNode;
}) {
  return (
    <>
      <h2 id="opening-question" ref={questionRef}>
        {question}
      </h2>
      {pair.map((role, index) => {
        const other = pair[1 - index]!;
        const member = cast.find((one) => one.role === role);
        const column = columns[role] ?? { state: "loading" };
        return (
          <article key={index} className="employee" aria-label={member?.name ?? COLUMN_NAMES[index]}>
            <div className="head">
              <div className="lamp" ref={lampRefs?.[index]} />
              {member && (
                <>
                  <select
                    aria-label={COLUMN_NAMES[index]}
                    value={role}
                    onChange={(event) => {
                      const chosen = event.target.value as MemberRole;
                      onChoose(index === 0 ? [chosen, other] : [other, chosen]);
                    }}
                  >
                    {cast.map((one) => (
                      <option key={one.role} value={one.role} disabled={one.role === other}>
                        {one.name}
                      </option>
                    ))}
                  </select>
                  <p className="about">
                    <span>{member.title}</span>{" "}
                    <span>{column.state === "ready" && `may read ${column.documents.toLocaleString("en")} documents`}</span>
                  </p>
                </>
              )}
            </div>
            <div className="answer" aria-live="polite">
              {/* On a phone the answers do not stand under their employee. */}
              <p className="whose" aria-hidden="true">
                {member?.name}
              </p>
              <ColumnAnswer
                column={column}
                onRetry={onRetry}
                onAsk={() => onAsk(role)}
                onOpen={(cited) => onOpen(role, cited)}
              />
            </div>
          </article>
        );
      })}
      {children}
      <p className="made-up">Redwood Inference and its people are made up.</p>
    </>
  );
}

function ColumnAnswer({
  column,
  onRetry,
  onAsk,
  onOpen,
}: {
  column: Column;
  onRetry: () => void;
  onAsk: () => void;
  onOpen: (cited: Citation) => void;
}) {
  if (column.state === "loading") return <p role="status">Loading…</p>;
  if (column.state === "failed") return <Problem message={column.message} action="Try again" onAction={onRetry} />;
  if (column.asking !== "no") return <ReplyShown reply={column.asking} onAskAgain={onAsk} onOpen={onOpen} />;
  if (column.answer === null) {
    return (
      <>
        <p>There is no saved answer for this now.</p>
        <p>{USES_ONE}</p>
        <Action words="Ask it live" onAction={onAsk} />
      </>
    );
  }
  return <ReplyShown reply={column.answer} onAskAgain={onAsk} onOpen={onOpen} />;
}
