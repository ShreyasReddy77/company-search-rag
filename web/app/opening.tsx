import type { Ref } from "react";
import { AnswerText, SOURCE_NAMES } from "./answer-text";
import type { Answer, ApiError, CastMember, Citation, MemberRole } from "./api";

/** What the page knows about one employee. */
export type Side =
  | { state: "loading" }
  | { state: "failed"; message: string }
  | {
      state: "ready";
      documents: number;
      /** Null when no saved answer fits what the employee may read now. */
      answer: Answer | null;
      asking: "no" | "waiting" | ApiError;
    };
export type Pair = [MemberRole, MemberRole];

const PLACES = ["First employee", "Second employee"];

/** One question, already answered for two employees side by side. */
export function Opening({
  question,
  cast,
  pair,
  sides,
  questionRef,
  lampRefs,
  onChoose,
  onRetry,
  onAsk,
  onOpen,
}: {
  question: string;
  cast: CastMember[];
  pair: Pair;
  sides: Partial<Record<MemberRole, Side>>;
  questionRef?: Ref<HTMLHeadingElement>;
  lampRefs?: [Ref<HTMLDivElement>, Ref<HTMLDivElement>];
  onChoose: (pair: Pair) => void;
  onRetry: (role: MemberRole) => void;
  onAsk: (role: MemberRole) => void;
  onOpen: (role: MemberRole, cited: Citation) => void;
}) {
  return (
    <>
      <h2 id="opening-question" ref={questionRef}>
        {question}
      </h2>
      {pair.map((role, place) => {
        const other = pair[1 - place]!;
        const member = cast.find((one) => one.role === role);
        const side = sides[role] ?? { state: "loading" };
        return (
          <article key={place} className="employee" aria-label={member?.name ?? PLACES[place]}>
            <div className="head">
              <div className="lamp" ref={lampRefs?.[place]} />
              {member && (
                <>
                  <select
                    aria-label={PLACES[place]}
                    value={role}
                    onChange={(event) => {
                      const chosen = event.target.value as MemberRole;
                      onChoose(place === 0 ? [chosen, other] : [other, chosen]);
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
                    <span>{side.state === "ready" && `may read ${side.documents.toLocaleString("en")} documents`}</span>
                  </p>
                </>
              )}
            </div>
            <div className="answer">
              {/* On a phone the answers do not stand under their employee. */}
              <p className="whose" aria-hidden="true">
                {member?.name}
              </p>
              <SideAnswer
                side={side}
                onRetry={() => onRetry(role)}
                onAsk={() => onAsk(role)}
                onOpen={(cited) => onOpen(role, cited)}
              />
            </div>
          </article>
        );
      })}
    </>
  );
}

function SideAnswer({
  side,
  onRetry,
  onAsk,
  onOpen,
}: {
  side: Side;
  onRetry: () => void;
  onAsk: () => void;
  onOpen: (cited: Citation) => void;
}) {
  if (side.state === "loading") return <p role="status">Loading…</p>;
  if (side.state === "failed") return <Problem message={side.message} action="Try again" onAction={onRetry} />;
  if (side.asking === "waiting") {
    return <p role="status">Searching and reading. Usually under 10 seconds, never more than 20.</p>;
  }
  if (side.asking !== "no") {
    return <Problem message={side.asking.message} action={side.asking.canAskAgain ? "Ask again" : null} onAction={onAsk} />;
  }
  if (side.answer === null) {
    return (
      <>
        <p>There is no saved answer for this now.</p>
        <button type="button" className="action" onClick={onAsk}>
          Ask it live
        </button>
      </>
    );
  }
  return (
    <>
      <AnswerText text={side.answer.text} citations={side.answer.citations} onOpen={onOpen} />
      {side.answer.citations.length > 0 && (
        <ul className="sources" aria-label="Sources">
          {side.answer.citations.map((cited) => (
            <li key={cited.name}>
              <button type="button" onClick={() => onOpen(cited)}>
                <span className="tool">{SOURCE_NAMES[cited.source]}:</span> {cited.title}
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function Problem({
  message,
  action,
  onAction,
}: {
  message: string;
  action: string | null;
  onAction: () => void;
}) {
  return (
    <>
      <p role="alert">{message}</p>
      {action !== null && (
        <button type="button" className="action" onClick={onAction}>
          {action}
        </button>
      )}
    </>
  );
}
