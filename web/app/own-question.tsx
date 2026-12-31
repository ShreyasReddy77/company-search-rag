import { type FormEvent, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import type { CastMember, Citation, MemberRole } from "./api";
import { type AskedQuestion, type ColumnIndex, type Conversations, isAnswer, isWaiting, type Pair } from "./conversations";
import { COLUMN_NAMES } from "./opening";
import { Problem, ReplyShown } from "./reply";

// As in api.py.
const LONGEST_QUESTION = 500;
// A practice question of the benchmark that is no starter question: nobody should pay for an answer that is saved.
const EXAMPLE = "For example: Which header value caused the 401 errors in staging?";

type Actions = {
  /** For each of the two, whether the answer to the opening question is on the page. */
  isAnsweredAbove: [boolean, boolean];
  onAskAgain: (index: ColumnIndex) => void;
  onStartAnew: () => void;
  onOpen: (role: MemberRole, cited: Citation) => void;
  /** Opens "Behind the answer" for the question with this place in the list. */
  onBehind: (place: number) => void;
};

/** The box for the visitor's own question, and under it what both employees were asked and got. */
export function OwnQuestion({
  cast,
  conversations,
  onAsk,
  onStartAnew,
  onReadAgain,
  buttons,
  notice,
  children,
  ...actions
}: Actions & {
  cast: CastMember[];
  conversations: Conversations;
  onAsk: (question: string) => void;
  onReadAgain: () => void;
  /** What else the box can do. */
  buttons?: ReactNode;
  /** About these buttons, under the box. */
  notice?: ReactNode;
  /** Stands above the box. */
  children?: ReactNode;
}) {
  const [question, setQuestion] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const last = useRef<HTMLLIElement>(null);
  const { pair, asked, unchecked } = conversations;
  const names: [string, string] = [nameOf(cast, pair, 0), nameOf(cast, pair, 1)];
  const isOff = question.trim() === "" || isWaiting(conversations);

  useEffect(() => {
    // Not returned: new browsers give a promise here, and React would call it as the clean-up.
    last.current?.scrollIntoView({ block: "nearest" });
  }, [asked.length]);

  function send(event: FormEvent) {
    event.preventDefault();
    if (isOff) return;
    onAsk(question.trim());
    setQuestion("");
  }

  function sendWithEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    // While a word is being put together, as in Japanese, Enter only ends the word.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  function startAnew() {
    onStartAnew();
    // The button that was pressed is gone now.
    box.current?.focus();
  }

  return (
    <section className="own" aria-labelledby="own-question">
      <h2 id="own-question">Ask your own question</h2>
      {cast.length > 0 && (
        <p className="asked-as">
          It is asked as {names[0]} and as {names[1]}.
        </p>
      )}
      {children}
      <form className="box" onSubmit={send}>
        <textarea
          ref={box}
          id="box"
          aria-labelledby="own-question"
          aria-describedby="usage-notice"
          enterKeyHint="send"
          maxLength={LONGEST_QUESTION}
          placeholder={asked.length > 0 ? "Ask a follow-up" : EXAMPLE}
          rows={2}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={sendWithEnter}
        />
        <div className="send">
          {buttons}
          {asked.length > 0 && (
            <button type="button" className="link" onClick={startAnew}>
              New conversation
            </button>
          )}
          <p role="status">
            {question.length === LONGEST_QUESTION && `${LONGEST_QUESTION} characters at most.`}
          </p>
          {/* Not `disabled`, which would throw the focus out of a button that was just pressed. */}
          <button type="submit" className="action" aria-disabled={isOff}>
            Ask both
          </button>
        </div>
      </form>
      {notice}
      <p id="usage-notice" className="usage-notice">
        Answers are written by AI. Enter nothing personal or unlawful, and don’t use the answers for decisions about
        people.
      </p>
      {/* Stays when it is empty, because it gets the focus of its button. */}
      {asked.length > 0 && (
        <div className="unchecked">
          {unchecked && (
            <Problem
              message={`${unchecked.message} Access has changed, so the answers below may be out of date.`}
              action="Read them again"
              onAction={onReadAgain}
            />
          )}
        </div>
      )}
      {asked.length > 0 && (
        <ol className="conversation">
          {asked.map((one, index) => (
            <li key={index} ref={index === asked.length - 1 ? last : null}>
              <Asked
                {...actions}
                {...one}
                number={index + 1}
                next={asked[index + 1]?.replies}
                pair={pair}
                names={names}
                onStartAnew={startAnew}
              />
            </li>
          ))}
        </ol>
      )}
      {asked.length > 0 && !isWaiting(conversations) && (
        <a className="link" href="#box">
          Ask a follow-up
        </a>
      )}
    </section>
  );
}

/** One question of the conversation, with what each of the two got. */
export function Asked({
  number,
  question,
  replies,
  next,
  pair,
  names,
  isAnsweredAbove,
  onAskAgain,
  onStartAnew,
  onOpen,
  onBehind,
}: Actions &
  AskedQuestion & {
    number: number;
    /** What the two got for the question after this one, if there is one. */
    next: AskedQuestion["replies"] | undefined;
    pair: Pair;
    names: [string, string];
  }) {
  return (
    <>
      <p className="number">Question {number}</p>
      <h3>{question}</h3>
      {([0, 1] as const).map((index) => (
        <article key={index} aria-label={names[index]}>
          <p className="name" aria-hidden="true">
            {names[index]}
          </p>
          <div className="reply" aria-live="polite">
            <ReplyShown
              reply={replies[index]}
              onAskAgain={next ? null : () => onAskAgain(index)}
              isNextAnswered={isAnswer(next?.[index])}
              onStartAnew={onStartAnew}
              isAnsweredAbove={isAnsweredAbove[index]}
              onOpen={(cited) => onOpen(pair[index], cited)}
            />
          </div>
        </article>
      ))}
      {replies.some((reply) => isAnswer(reply) && reply.behind) && (
        <p className="small-links">
          <button type="button" className="link" onClick={() => onBehind(number - 1)}>
            Behind the answer (demo only)
          </button>
        </p>
      )}
    </>
  );
}

const nameOf = (cast: CastMember[], pair: Pair, index: ColumnIndex): string =>
  cast.find(({ role }) => role === pair[index])?.name ?? COLUMN_NAMES[index];
