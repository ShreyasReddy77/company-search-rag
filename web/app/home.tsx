"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { type CastMember, type Citation, listCast, type MemberRole } from "./api";
import { type Column, type StarterQuestion, startColumns, whenOpened } from "./columns";
import { type Conversations, type Pair, startConversations } from "./conversations";
import { OpenedDocument } from "./opened-document";
import { Opening } from "./opening";
import { OtherQuestions } from "./other-questions";
import { OwnQuestion } from "./own-question";
import { Panel } from "./panel";
import { type Cloud, type Sea, startSea } from "./sea";
import starterQuestions from "./starter-questions.json";
import { TakeAway } from "./take-away";

const STARTER_QUESTIONS = starterQuestions as StarterQuestion[];
const FIRST = STARTER_QUESTIONS[0]!;

/** The whole page: what is known about each employee, what was asked, and the water around it. */
export function Home() {
  const [cast, setCast] = useState<CastMember[] | null>(null);
  // Who the two employees are is kept with what they were asked, so that another choice always starts new conversations.
  const [conversations, setConversations] = useState<Conversations>({ pair: FIRST.opens_with, asked: [] });
  const [own] = useState(() => startConversations(FIRST.opens_with, setConversations));
  const { pair } = conversations;
  const [opened, setOpened] = useState(() => whenOpened(FIRST));
  const [opening] = useState(() => startColumns(FIRST, setOpened));
  const { starter, columns } = opened;
  const [panel, setPanel] = useState<{ role: MemberRole; cited: Citation } | "questions" | null>(null);

  // Without the cast nobody can sign in either, so its failure is shown where the answer would be.
  const loadCast = useCallback(() => void listCast().then(setCast, () => {}), []);

  useEffect(() => {
    loadCast();
    opening.show(FIRST.opens_with);
  }, [loadCast, opening]);

  function choose(chosen: Pair) {
    own.choose(chosen);
    opening.show(chosen);
  }

  function retry() {
    loadCast();
    opening.tryAgain(pair);
  }

  function openQuestion(chosen: StarterQuestion) {
    opening.open(chosen);
    // The same two employees keep their conversations.
    if (chosen.opens_with.some((role, index) => role !== pair[index])) own.choose(chosen.opens_with);
    // After a long answer the visitor is far below the question.
    start.current?.scrollIntoView();
  }

  const isAnswered = (role: MemberRole) => {
    const column = columns[role];
    return column?.state === "ready" && column.answer !== null;
  };

  const canvas = useRef<HTMLCanvasElement>(null);
  const picture = useRef<HTMLCanvasElement>(null);
  const word = useRef<HTMLHeadingElement>(null);
  const deep = useRef<HTMLElement>(null);
  const link = useRef<HTMLAnchorElement>(null);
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
      link: link.current!,
      lamps: [firstLamp.current!, secondLamp.current!],
      noMotion,
      onReady: () => flushSync(() => setWater(noMotion ? "pictures" : "moving")),
      onLost: () => {
        sea.current?.stop();
        flushSync(() => setWater("plain"));
      },
    });
    return () => sea.current?.stop();
  }, []);

  // Also after a change that only moved the lamps, so that still pictures are drawn again.
  useEffect(() => {
    sea.current?.show([cloudOf(opened.columns[pair[0]]), cloudOf(opened.columns[pair[1]])]);
  }, [opened, pair, cast, water]);

  return (
    <div className="page" data-water={water}>
      <canvas ref={canvas} className="sea" aria-hidden="true" />
      <header className="sky">
        <p>
          Ask a company’s email, chat and documents anything. Every person gets an answer only from what they are allowed
          to read.
        </p>
        <nav>
          <a ref={link} className="link" href="#question">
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
              question={starter.question}
              cast={cast ?? []}
              pair={pair}
              columns={columns}
              questionRef={question}
              lampRefs={[firstLamp, secondLamp]}
              onChoose={choose}
              onRetry={retry}
              onAsk={opening.askLive}
              onOpen={(role, cited) => setPanel({ role, cited })}
            >
              <TakeAway
                cast={cast ?? []}
                pair={pair}
                opened={opened}
                onTakeAway={opening.takeAway}
                onGiveBack={opening.giveBack}
              />
              <p className="others">
                <button type="button" className="link" onClick={() => setPanel("questions")}>
                  Another question
                </button>
              </p>
            </Opening>
          </section>
        </div>
        <OwnQuestion
          cast={cast ?? []}
          conversations={conversations}
          isAnsweredAbove={[isAnswered(pair[0]), isAnswered(pair[1])]}
          onAsk={own.ask}
          onAskAgain={own.askAgain}
          onStartAnew={own.startAnew}
          onOpen={(role, cited) => setPanel({ role, cited })}
        />
      </main>
      {panel === "questions" && (
        <Panel title="Another question" onClose={() => setPanel(null)}>
          <OtherQuestions questions={STARTER_QUESTIONS} shownId={starter.id} cast={cast ?? []} onChoose={openQuestion} />
        </Panel>
      )}
      {panel && panel !== "questions" && <OpenedDocument {...panel} onClose={() => setPanel(null)} />}
    </div>
  );
}

function cloudOf(column: Column | undefined): Cloud {
  if (column?.state !== "ready") return { documents: 0, holdsAnswer: false };
  return { documents: column.documents, holdsAnswer: (column.answer?.citations.length ?? 0) > 0 };
}
