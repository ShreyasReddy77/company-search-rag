import { countOf, THE_DOCUMENT } from "./answer-text";
import type { CastMember, Citation, MemberRole } from "./api";
import { accessOf, isBusy, isRunning, type Opened, type Press } from "./columns";
import type { Pair } from "./conversations";
import { handFocusTo } from "./reply";

type Offer = { role: MemberRole; isGivingBack: boolean };

/** The one big button. It takes away an employee's access to the first document that their answer cites, or gives it back, and says
 * under it what that means now. */
export function TakeAway({
  cast,
  pair,
  opened,
  onTakeAway,
  onGiveBack,
}: {
  cast: CastMember[];
  pair: Pair;
  opened: Opened;
  onTakeAway: (role: MemberRole) => void;
  onGiveBack: (role: MemberRole) => void;
}) {
  const offer = offerOf(opened, pair);
  const name = offer && firstNameOf(cast, offer.role);
  const deleted = pair.some((role) => accessOf(opened, role).press === "deleted") && DELETED;
  if (!offer || !name) {
    // Otherwise what stands in the columns says more.
    const isCertain = pair.every((role) => {
      const column = opened.columns[role];
      return column?.state === "ready" && column.asking === "no";
    });
    const nothing = isCertain && "No answer here cites a document. Choose another employee or another question.";
    return (
      <div className="take">
        <p role="status">{[deleted, nothing].filter(Boolean).join(" ")}</p>
      </div>
    );
  }
  const { role, isGivingBack } = offer;
  const { press } = accessOf(opened, role);
  const isOff = isBusy(opened, role);
  const idle = isGivingBack ? `Give ${name} access back` : `Take away ${name}’s access`;
  return (
    <div className="take">
      {/* Always this one element, so that the focus stays on it. Not `disabled`, which would throw the focus out. */}
      <button
        ref={handFocusOver}
        type="button"
        aria-disabled={isOff}
        aria-describedby="take-away-line"
        // Held down, Enter would take away and give back again and again.
        onKeyDown={(event) => event.repeat && event.preventDefault()}
        onClick={(event) => {
          // A double click is one press.
          if (isOff || event.detail > 1) return;
          (isGivingBack ? onGiveBack : onTakeAway)(role);
        }}
      >
        {isOff ? "Asking again…" : idle}
      </button>
      <p id="take-away-line" role="status">
        {(press !== "deleted" && lineOf(press, name)) ||
          [deleted, whatIsNext(opened, offer, name, deleted !== false)].filter(Boolean).join(" ")}
      </p>
    </div>
  );
}

const DELETED = "The document was already deleted for everyone, until your 24 hours are over.";

/** When the button goes because nothing is left to take, what is around it gets its focus. */
const handFocusOver = (button: HTMLButtonElement) => () => {
  if (document.activeElement === button) handFocusTo(button.parentElement!);
};

/** Undefined as long as the cast is not there. */
export const firstNameOf = (cast: CastMember[], role: MemberRole): string | undefined =>
  cast.find((one) => one.role === role)?.name.split(" ")[0];

/** Whose access, and which way. Null when no answer cites a document, and until both employees are loaded. */
function offerOf(opened: Opened, pair: Pair): Offer | null {
  const hasLost = (role: MemberRole) => accessOf(opened, role).takenAway.length > 0;
  const giveBack = (role: MemberRole | undefined) => role && { role, isGivingBack: true };
  const running = pair.find((role) => isRunning(accessOf(opened, role).press));
  if (running) return { role: running, isGivingBack: hasLost(running) };
  if (pair.some((role) => (opened.columns[role]?.state ?? "loading") === "loading")) return null;
  // Who lost a document of this question comes first. Who lost one of another question can still show how this answer goes.
  const changed = pair.find((role) => hasLost(role) && !hasFirstAnswer(opened, role));
  const cites = pair.find((role) => citationsOf(opened, role).length > 0);
  return giveBack(changed) ?? (cites ? { role: cites, isGivingBack: false } : (giveBack(pair.find(hasLost)) ?? null));
}

/** Whether the column shows the saved answer from before any removal. */
function hasFirstAnswer({ columns }: Opened, role: MemberRole): boolean {
  const column = columns[role];
  const answer = column?.state === "ready" ? column.answer : null;
  return answer !== null && "after_removal" in answer && !answer.after_removal;
}

function citationsOf({ columns }: Opened, role: MemberRole): Citation[] {
  const column = columns[role];
  return (column?.state === "ready" && column.answer?.citations) || [];
}

/** How far a change of access is, or what stopped it. */
export function lineOf(press: Press, name: string): string | null {
  if (typeof press === "object") return press.stopped;
  return {
    none: null,
    taking: `Taking ${name}’s access away…`,
    taken: `${name}’s access is taken away.`,
    giving: `Giving ${name} access back…`,
    given: `${name} has access again.`,
    deleted: DELETED,
  }[press];
}

const nameOf = ({ source, title }: Citation) => `${THE_DOCUMENT[source]} “${title}”`;

/** What the button gives back or takes away. After another line it needs a sentence of its own. */
function whatIsNext(opened: Opened, { role, isGivingBack }: Offer, name: string, isSentence: boolean): string {
  if (isGivingBack) return whatIsGone(opened, role);
  const citations = citationsOf(opened, role);
  return isSentence ? `Next: ${name}’s access to ${nameOf(citations[0]!)}.` : whatWouldGo(citations);
}

function whatWouldGo(citations: Citation[]): string {
  const line = `to ${nameOf(citations[0]!)}, and ask again`;
  return citations.length > 1 ? `${line}. It is one of ${citations.length} documents that the answer cites.` : line;
}

function whatIsGone(opened: Opened, role: MemberRole): string {
  const { takenAway } = accessOf(opened, role);
  // After a reload the page has not seen it yet.
  const known = takenAway.length === 1 && opened.cited[takenAway[0]!];
  return `Taken away: ${known ? nameOf(known) : countOf(takenAway.length)}`;
}
