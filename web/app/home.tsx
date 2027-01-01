"use client";

import { type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { asEmployee, type CastMember, type Citation, listCast, type MemberRole } from "./api";
import { BehindTheAnswer } from "./behind";
import { type Column, type StarterQuestion, startColumns, whenOpened } from "./columns";
import { type Conversations, isAnswer, isWaiting, type Pair, type Reply, startConversations, whenChosen } from "./conversations";
import { OpenedDocument } from "./opened-document";
import { Opening } from "./opening";
import { OtherQuestions } from "./other-questions";
import { type Note, OwnNote } from "./own-note";
import { OwnQuestion } from "./own-question";
import { Panel } from "./panel";
import { Recorded } from "./recorded";
import { handFocusTo } from "./reply";
import { type Cloud, type Sea, startSea } from "./sea";
import starterQuestions from "./starter-questions.json";
import { firstNameOf, TakeAway } from "./take-away";

const STARTER_QUESTIONS = starterQuestions as StarterQuestion[];
const FIRST = STARTER_QUESTIONS[0]!;

/** What stands over the page. */
type Over =
  | {
      kind: "document";
      role: MemberRole;
      cited: Citation;
      /** The part of the page it was opened from. The button there can be gone with its answer when the document is closed. */
      from: HTMLElement | null;
    }
  /** `place` is that of an own question, and null for the starter question. */
  | { kind: "behind"; place: number | null }
  | { kind: "recorded" };

/** The whole page: what is known about each employee, what was asked, and the water around it. */
export function Home({ children }: { children?: ReactNode }) {
  const [cast, setCast] = useState<CastMember[] | null>(null);
  // Who the two employees are is kept with what they were asked, so that another choice always starts new conversations.
  const [conversations, setConversations] = useState<Conversations>(() => whenChosen(FIRST.opens_with));
  const [own] = useState(() => startConversations(FIRST.opens_with, setConversations));
  const { pair } = conversations;
  const [{ opened, place }, setShown] = useState(() => ({ opened: whenOpened(FIRST), place: null as number | null }));
  const [opening] = useState(() =>
    startColumns(
      FIRST,
      (now) => setShown({ opened: now, place: placeOfQuestion() }),
      (roles) => void own.readAgain(roles),
    ),
  );
  const { starter, columns } = opened;
  const [notes, setNotes] = useState<Note[]>([]);
  const [over, setOver] = useState<Over | null>(null);
  const close = () => setOver(null);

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
    showQuestion();
    opening.open(chosen);
    // The same two employees keep their conversations.
    if (chosen.opens_with.some((role, index) => role !== pair[index])) own.choose(chosen.opens_with);
    // Its button is gone from the list now.
    handFocusTo(question.current!);
  }

  function openDocument(role: MemberRole, cited: Citation) {
    opening.remember(cited);
    setOver({ kind: "document", role, cited, from: document.activeElement?.closest<HTMLElement>("[aria-live], .own-note") ?? null });
  }

  async function addNote(text: string, readers: MemberRole[], questions?: string[]) {
    const { id, title } = await asEmployee(pair[0]).addNote(text, readers);
    // No answer cites it yet, so it has no name like "D1".
    const cited: Citation = { name: "", document_id: id, title, source: "note" };
    setNotes((before) => [...before, { cited, readers, questions }]);
    opening.remember(cited);
    opening.addDocument(readers);
  }

  async function deleteForAll(role: MemberRole, documentId: string) {
    await opening.deleteForAll(role, documentId);
    setNotes((before) => before.filter(({ cited }) => cited.document_id !== documentId));
  }

  function closeDocument(from: HTMLElement | null) {
    close();
    // Not on the page: the browser had no button to give the focus back to.
    if (from && !document.activeElement?.closest("main")) handFocusTo(from);
  }

  /** What is behind the answers to the starter question or to one of the visitor's own, for "Behind the answer". */
  function findBehind(place: number | null) {
    return pair.flatMap((role, index) => {
      const column = columns[role];
      const saved = column?.state === "ready" ? column.answer : null;
      const reply: Reply | null | undefined = place === null ? saved : conversations.asked[place]?.replies[index];
      if (!reply || !isAnswer(reply) || !reply.behind) return [];
      // Access can have changed since an own question was answered.
      const documents = place === null && column?.state === "ready" ? column.documents : null;
      return [{ name: firstNameOf(cast ?? [], role) ?? "", behind: reply.behind, citations: reply.citations, documents }];
    });
  }

  /** At the end of a long answer the visitor would not see how the new one begins. */
  const showQuestion = () => start.current!.scrollIntoView({ behavior: "instant" });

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

  // Another answer has another height, and the browser would hold on to what stands under it instead of the question.
  useLayoutEffect(() => {
    // Also by 0, which keeps the browser from doing it.
    if (place !== null) scrollBy({ top: start.current!.getBoundingClientRect().top - place, behavior: "instant" });
  }, [opened, place]);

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

  // A link to a place on this page makes an entry in the browser's history without Next.js's state, and the back button would not come
  // from another page to such an entry. Next.js adds its state to what goes through `replaceState`. Its own `Link` would lose the
  // keyboard's place, and do nothing when pressed again.
  useEffect(() => {
    const complete = ({ state }: PopStateEvent) => {
      if (!state) history.replaceState(null, "", location.href);
    };
    addEventListener("popstate", complete);
    return () => removeEventListener("popstate", complete);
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
              onOpen={openDocument}
            >
              <TakeAway
                cast={cast ?? []}
                pair={pair}
                opened={opened}
                onTakeAway={(role) => {
                  showQuestion();
                  void opening.takeAway(role);
                }}
                onGiveBack={(role) => {
                  showQuestion();
                  void opening.giveBack(role);
                }}
              />
              <p className="small-links">
                {findBehind(null).length > 0 && (
                  <button type="button" className="link" onClick={() => setOver({ kind: "behind", place: null })}>
                    Behind the answer (demo only)
                  </button>
                )}
                {cast && (
                  <button type="button" className="link" onClick={() => setOver({ kind: "recorded" })}>
                    What was recorded
                  </button>
                )}
              </p>
            </Opening>
          </section>
        </div>
        <OtherQuestions questions={STARTER_QUESTIONS} shownId={starter.id} onOpen={openQuestion} />
        <OwnNote
          cast={cast ?? []}
          pair={pair}
          opened={opened}
          notes={notes}
          isAsking={isWaiting(conversations)}
          // These questions say themselves what they are about. The question before would lead the search away from the note.
          onAsk={(question) => own.ask(question, true)}
          onAdd={addNote}
          onOpen={openDocument}
        >
          {({ buttons, notice, list }) => (
            <OwnQuestion
              cast={cast ?? []}
              conversations={conversations}
              isAnsweredAbove={[isAnswered(pair[0]), isAnswered(pair[1])]}
              buttons={buttons}
              notice={notice}
              onAsk={own.ask}
              onAskAgain={own.askAgain}
              onStartAnew={own.startAnew}
              onReadAgain={() => void own.readAgain(pair)}
              onOpen={openDocument}
              onBehind={(place) => setOver({ kind: "behind", place })}
            >
              {list}
            </OwnQuestion>
          )}
        </OwnNote>
        {children}
      </main>
      {over?.kind === "document" && (
        <OpenedDocument
          role={over.role}
          name={firstNameOf(cast ?? [], over.role) ?? ""}
          cited={over.cited}
          opened={opened}
          onChange={(isRemoval) => void opening.changeOne(over.role, over.cited.document_id, isRemoval)}
          onDelete={() => deleteForAll(over.role, over.cited.document_id)}
          onClose={() => closeDocument(over.from)}
        />
      )}
      {over?.kind === "behind" && (
        <Panel above="Demo only" title="Behind the answer" onClose={close}>
          <BehindTheAnswer found={findBehind(over.place)} />
        </Panel>
      )}
      {over?.kind === "recorded" && cast && (
        <Panel above="Everything you did here, as any employee" title="What was recorded" onClose={close}>
          <Recorded
            cast={cast}
            pair={pair}
            opened={opened}
            onGiveBack={(role, documentId) => opening.changeOne(role, documentId, false)}
          />
        </Panel>
      )}
    </div>
  );
}

/** How far above the top of the screen the question begins. Null on the way down to it, and for who reads what comes after it. */
function placeOfQuestion(): number | null {
  const { top } = document.getElementById("question")!.getBoundingClientRect();
  const { bottom } = document.querySelector(".deep")!.getBoundingClientRect();
  return top <= 1 && bottom > innerHeight / 2 ? top : null;
}

function cloudOf(column: Column | undefined): Cloud {
  if (column?.state !== "ready") return { documents: 0, holdsAnswer: false };
  return { documents: column.documents, holdsAnswer: (column.answer?.citations.length ?? 0) > 0 };
}
