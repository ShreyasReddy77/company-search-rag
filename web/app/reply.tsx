import { AnswerText, SOURCE_NAMES } from "./answer-text";
import type { Citation } from "./api";
import { isAnswer, type Reply } from "./conversations";

/** What one employee got for a question: the answer with its sources, or why there is none and what helps. */
export function ReplyShown({
  reply,
  onAskAgain,
  isNextAnswered = false,
  onStartAnew,
  isAnsweredAbove = false,
  onOpen,
}: {
  reply: Reply;
  /** Null when a later question has already been asked. */
  onAskAgain: (() => void) | null;
  isNextAnswered?: boolean;
  /** Helps when the conversation is gone, a day after the first visit. */
  onStartAnew?: () => void;
  /** Whether this employee's answer to the opening question is on the page. */
  isAnsweredAbove?: boolean;
  onOpen: (cited: Citation) => void;
}) {
  if (reply === "waiting") {
    return <p role="status">Searching and reading. Usually under 10 seconds, stopped after 20.</p>;
  }
  if (isAnswer(reply)) {
    return (
      <>
        <AnswerText text={reply.text} citations={reply.citations} onOpen={onOpen} />
        {reply.citations.length > 0 && (
          <ul className="sources" aria-label="Sources">
            {reply.citations.map((cited) => (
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
  if (reply.status === 404 && onStartAnew) {
    return <Problem message={reply.message} action="New conversation" onAction={onStartAnew} />;
  }
  return (
    <>
      <Problem
        message={reply.message}
        action={reply.canAskAgain && onAskAgain ? "Ask again" : null}
        onAction={onAskAgain ?? undefined}
      />
      {!reply.canAskAgain && isAnsweredAbove && <p>The question at the top still works.</p>}
      {/* A question without an answer is not in the conversation, and when it was the first, the next one began it. */}
      {isNextAnswered && !reply.mayBeSaved && <p>The next question was asked without this one.</p>}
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
  onAction?: () => void;
}) {
  return (
    <>
      <p role="alert">{message}</p>
      {action !== null && <Action words={action} onAction={onAction} />}
    </>
  );
}

/** A button that goes away when it is pressed. What is around it gets the focus, so that the keyboard goes on from there and not from
 * the top of the page. */
export function Action({ words, onAction }: { words: string; onAction?: () => void }) {
  return (
    <button
      type="button"
      className="action"
      onClick={(event) => {
        const around = event.currentTarget.parentElement!;
        // Only until the focus goes on: otherwise a click on the text would put it there, too.
        around.tabIndex = -1;
        around.addEventListener("blur", () => around.removeAttribute("tabindex"), { once: true });
        around.focus({ preventScroll: true });
        onAction?.();
      }}
    >
      {words}
    </button>
  );
}
