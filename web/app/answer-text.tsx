import type { ReactNode } from "react";
import type { Citation, Source } from "./api";

export const SOURCE_NAMES: Record<Source, string> = {
  confluence: "Confluence",
  fireflies: "Meeting notes",
  github: "GitHub",
  gmail: "Email",
  google_drive: "Google Drive",
  hubspot: "HubSpot",
  jira: "Jira",
  linear: "Linear",
  slack: "Chat",
  note: "Added by you",
};

/** One of its documents, in the middle of a sentence. */
export const THE_DOCUMENT: Record<Source, string> = {
  confluence: "the Confluence page",
  fireflies: "the meeting notes",
  github: "the GitHub entry",
  gmail: "the email",
  google_drive: "the Google Drive file",
  hubspot: "the HubSpot record",
  jira: "the Jira ticket",
  linear: "the Linear ticket",
  slack: "the chat",
  note: "the note",
};

export const countOf = (documents: number) => `${documents.toLocaleString("en")} document${documents === 1 ? "" : "s"}`;

// The end of the word before a citation (all of a long word would not fit on a phone), one or more like [D2] or [D2, D5], or a bare D2 as in "D2 also says", and the punctuation after them.
const CITED = /(\S{0,10}?)((?: ?\[D\d+(?:[,; ]+D\d+)*\])+|(?<![\w/-])D\d+(?![\w/-]))([.,;:!?)]*)/g;
// The space in "+1 (415)" or "2/23 14:30".
const SPACE_IN_A_NUMBER = /(?<=[\d)]) (?=[\d(])/g;

const inOnePiece = (text: string) => text.replace(SPACE_IN_A_NUMBER, "\u00a0");

// The model writes [D1][D1][D1] when three parts of one document say it.
const onceInARow = (names: string[]) => names.filter((name, place) => name !== names[place - 1]);

/** The answer as plain text. The name of a cited document becomes a button that opens it; nothing else is ever more than text. */
export function AnswerText({
  text,
  citations,
  onOpen,
}: {
  text: string;
  citations: Citation[];
  onOpen: (cited: Citation) => void;
}) {
  const byName = new Map(citations.map((cited) => [cited.name, cited]));
  const parts: ReactNode[] = [];
  let end = 0;
  // How many parts there are up to the first citation in brackets: what the gold light says.
  let firstStatement = 0;
  for (const found of text.matchAll(CITED)) {
    const [whole, word, names, after] = found as unknown as [string, string, string, string];
    const isBare = !names.includes("[");
    // Without a citation it could be the name of anything.
    if (isBare && !byName.has(names)) continue;
    parts.push(inOnePiece(text.slice(end, found.index)));
    end = found.index + whole.length;
    // Together on one line, or a citation could stand alone on the last one.
    parts.push(
      <span key={found.index} className="together">
        {word}
        {onceInARow(names.match(/D\d+/g) ?? []).map((name, place) => {
          const cited = byName.get(name);
          if (!cited) return ` [${name}]`;
          return (
            <button
              key={place}
              type="button"
              className="citation"
              aria-label={`Source ${name.slice(1)}: ${cited.title}`}
              onClick={() => onOpen(cited)}
            >
              {name.slice(1)}
            </button>
          );
        })}
        {after}
      </span>,
    );
    if (!isBare) firstStatement ||= parts.length;
  }
  parts.push(inOnePiece(text.slice(end)));
  const className = text.includes("\n") ? "answer-text of-parts" : "answer-text";
  if (firstStatement === 0) return <p className={className}>{parts}</p>;
  return (
    <p className={className}>
      <span className="first-statement">{parts.slice(0, firstStatement)}</span>
      {parts.slice(firstStatement)}
    </p>
  );
}
