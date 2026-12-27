"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { type ApiError, asEmployee, type CastMember, type Citation, listCast, type MemberRole } from "./api";
import { type Conversations, type Pair, startConversations } from "./conversations";
import { OpenedDocument } from "./opened-document";
import { Opening, type Side } from "./opening";
import { OwnQuestion } from "./own-question";
import { type Cloud, type Sea, startSea } from "./sea";
import starterQuestions from "./starter-questions.json";

const { id: QUESTION_ID, question: QUESTION, opens_with } = starterQuestions[0]!;
const OPENS_WITH = opens_with as Pair;

/** The whole page: what is known about each employee, what was asked, and the water around it. */
export function Home() {
  const [cast, setCast] = useState<CastMember[] | null>(null);
  // Who the two employees are is kept with what they were asked, so that another choice always starts new conversations.
  const [conversations, setConversations] = useState<Conversations>({ pair: OPENS_WITH, asked: [] });
  const [own] = useState(() => startConversations(OPENS_WITH, setConversations));
  const { pair } = conversations;
  const [sides, setSides] = useState<Partial<Record<MemberRole, Side>>>({});
  const [document, setDocument] = useState<{ role: MemberRole; cited: Citation } | null>(null);

  const know = useCallback(
    (role: MemberRole, side: Side) => setSides((before) => ({ ...before, [role]: side })),
    [],
  );

  const load = useCallback(
    (role: MemberRole) => {
      const employee = asEmployee(role);
      // Without the cast nobody can sign in either, so its failure is shown where the answer would be.
      listCast().then(setCast, () => {});
      Promise.all([employee.countDocuments(), employee.starterAnswer(QUESTION_ID)]).then(
        ([documents, answer]) => know(role, { state: "ready", documents, answer, asking: "no" }),
        (error: ApiError) => know(role, { state: "failed", message: error.message }),
      );
    },
    [know],
  );

  useEffect(() => OPENS_WITH.forEach(load), [load]);

  function choose(chosen: Pair) {
    own.choose(chosen);
    chosen.filter((role) => !sides[role]).forEach(load);
  }

  function retry(role: MemberRole) {
    know(role, { state: "loading" });
    load(role);
  }

  async function askLive(role: MemberRole) {
    const side = sides[role];
    if (side?.state !== "ready") return;
    know(role, { ...side, asking: "waiting" });
    try {
      know(role, { ...side, answer: await asEmployee(role).ask(QUESTION), asking: "no" });
    } catch (error) {
      know(role, { ...side, asking: error as ApiError });
    }
  }

  const isAnswered = (role: MemberRole) => {
    const side = sides[role];
    return side?.state === "ready" && side.answer !== null;
  };

  const canvas = useRef<HTMLCanvasElement>(null);
  const picture = useRef<HTMLCanvasElement>(null);
  const word = useRef<HTMLHeadingElement>(null);
  const deep = useRef<HTMLElement>(null);
  const start = useRef<HTMLSpanElement>(null);
  const question = useRef<HTMLHeadingElement>(null);
  const firstLamp = useRef<HTMLDivElement>(null);
  const secondLamp = useRef<HTMLDivElement>(null);
  const sea = useRef<Sea | null>(null);
  // "plain" is also what the server sends, until the first picture is drawn.
  const [water, setWater] = useState<"plain" | "moving" | "pictures">("plain");
  const [isStill, setIsStill] = useState(false);

  useEffect(() => {
    const noMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
    sea.current = startSea({
      canvas: canvas.current!,
      picture: picture.current!,
      word: word.current!,
      deep: deep.current!,
      question: question.current!,
      lamps: [firstLamp.current!, secondLamp.current!],
      noMotion,
      onReady: () => flushSync(() => setWater(noMotion ? "pictures" : "moving")),
      onLost: () => {
        sea.current?.stop();
        setWater("plain");
      },
    });
    return () => sea.current?.stop();
  }, []);

  // Also after a change that only moved the lamps, so that still pictures are drawn again.
  useEffect(() => {
    sea.current?.show([cloudOf(sides[pair[0]]), cloudOf(sides[pair[1]])]);
  }, [sides, pair, cast, water]);

  return (
    <div className="page" data-water={water}>
      <canvas ref={canvas} className="sea" aria-hidden="true" />
      <header className="sky">
        <p>
          Ask a company’s email, chat and documents anything. Every person gets an answer only from what they are allowed
          to read.
        </p>
        <nav>
          <a className="link" href="#question">
            See it happen
          </a>
          {water === "moving" && (
            <button
              type="button"
              className="link"
              onClick={() => {
                sea.current?.still(!isStill);
                setIsStill(!isStill);
              }}
            >
              {isStill ? "Let the water move" : "Still the water"}
            </button>
          )}
        </nav>
        <h1 ref={word}>Waterline</h1>
      </header>
      <main>
        <div className="dive">
          <span id="question" ref={start} />
          <section
            ref={deep}
            className="deep"
            aria-labelledby="opening-question"
            // With the keyboard one can get here from the sky, where the question can't be seen yet.
            onFocus={() => {
              if (water === "moving" && deep.current?.style.opacity !== "1") start.current?.scrollIntoView();
            }}
          >
            <canvas ref={picture} className="picture" aria-hidden="true" />
            <Opening
              question={QUESTION}
              cast={cast ?? []}
              pair={pair}
              sides={sides}
              questionRef={question}
              lampRefs={[firstLamp, secondLamp]}
              onChoose={choose}
              onRetry={retry}
              onAsk={askLive}
              onOpen={(role, cited) => setDocument({ role, cited })}
            />
          </section>
        </div>
        <OwnQuestion
          cast={cast ?? []}
          conversations={conversations}
          isAnsweredAbove={[isAnswered(pair[0]), isAnswered(pair[1])]}
          onAsk={own.ask}
          onAskAgain={own.askAgain}
          onStartAnew={own.startAnew}
          onOpen={(role, cited) => setDocument({ role, cited })}
        />
      </main>
      {document && <OpenedDocument {...document} onClose={() => setDocument(null)} />}
    </div>
  );
}

function cloudOf(side: Side | undefined): Cloud {
  if (side?.state !== "ready") return { documents: 0, holdsAnswer: false };
  return { documents: side.documents, holdsAnswer: (side.answer?.citations.length ?? 0) > 0 };
}
