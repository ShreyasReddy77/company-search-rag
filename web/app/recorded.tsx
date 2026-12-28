import { useEffect, useState } from "react";
import { SOURCE_NAMES } from "./answer-text";
import { ApiError, asEmployee, type AuditEntry, type CastMember, type Citation, type MemberRole } from "./api";
import { accessOf, isBusy, type Opened } from "./columns";
import type { Pair } from "./conversations";
import { handFocusTo, Problem } from "./reply";
import { firstNameOf, lineOf } from "./take-away";

// As in audit_log.py.
const LISTED_ENTRIES = 100;

const ACTIONS: Record<AuditEntry["action"], string> = {
  open: "Opened",
  remove: "Access taken away",
  restore: "Access given back",
  delete: "Deleted for everyone",
  ask: "Asked a question",
};
const OUTCOMES: Record<AuditEntry["outcome"], string> = { done: "Done", not_found: "Not found", no_answer: "No answer" };

/** What was done in this visitor's sandbox, and what is taken away from whom now. */
export type RecordedNow = { entries: AuditEntry[]; takenAway: { role: MemberRole; documentId: string }[] };

export async function readRecorded(cast: CastMember[], pair: Pair): Promise<RecordedNow> {
  const entries = await asEmployee(pair[0]).auditLog();
  const lost = entries.filter(({ action, outcome }) => action === "remove" && outcome === "done");
  // shortcut: whoever is in neither column and lost a document more than 100 entries ago is missing, let the API list it if visitors
  // do that much.
  const roles = cast
    .filter(({ role, name }) => pair.includes(role) || lost.some((entry) => entry.employee_name === name))
    .map(({ role }) => role);
  const takenAway = await Promise.all(
    roles.map(async (role) => (await asEmployee(role).readableDocuments()).taken_away.map((documentId) => ({ role, documentId }))),
  );
  return { entries, takenAway: takenAway.flat() };
}

/** The panel "What was recorded". */
export function Recorded({
  cast,
  pair,
  opened,
  onGiveBack,
}: {
  cast: CastMember[];
  pair: Pair;
  opened: Opened;
  onGiveBack: (role: MemberRole, documentId: string) => Promise<void>;
}) {
  const [recorded, setRecorded] = useState<RecordedNow | ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [gaveBackTo, setGaveBackTo] = useState<MemberRole | null>(null);

  useEffect(() => {
    let isCurrent = true;
    readRecorded(cast, pair)
      .catch((error: ApiError) => error)
      .then((reply) => isCurrent && setRecorded(reply));
    return () => {
      isCurrent = false;
    };
  }, [cast, pair, attempt]);

  return (
    <RecordedLists
      recorded={recorded}
      cast={cast}
      opened={opened}
      gaveBackTo={gaveBackTo}
      onTryAgain={() => {
        setRecorded(null);
        setAttempt(attempt + 1);
      }}
      onGiveBack={async (role, documentId) => {
        setGaveBackTo(role);
        await onGiveBack(role, documentId);
        setAttempt(attempt + 1);
      }}
    />
  );
}

export function RecordedLists({
  recorded,
  cast,
  opened,
  gaveBackTo,
  onTryAgain,
  onGiveBack,
}: {
  recorded: RecordedNow | ApiError | null;
  cast: CastMember[];
  opened: Opened;
  /** Whose document was given back last from this list. */
  gaveBackTo: MemberRole | null;
  onTryAgain: () => void;
  onGiveBack: (role: MemberRole, documentId: string) => void;
}) {
  if (recorded === null) return <p role="status">Loading…</p>;
  if (recorded instanceof ApiError) {
    return <Problem message={recorded.message} action={recorded.canAskAgain ? "Try again" : null} onAction={onTryAgain} />;
  }
  const { entries, takenAway } = recorded;
  return (
    <div className="recorded">
      <section>
        <h3>Taken away now</h3>
        <p role="status">
          {gaveBackTo && lineOf(accessOf(opened, gaveBackTo).press, firstNameOf(cast, gaveBackTo)!)}
          {!gaveBackTo && takenAway.length === 0 && "Nothing. Everyone can read what they could read at your first visit."}
        </p>
        <ul>
          {takenAway.map(({ role, documentId }) => (
            <li key={`${role} ${documentId}`} className="lost">
              <p>
                <DocumentName id={documentId} cited={opened.cited} />
                <span className="who">from {firstNameOf(cast, role)}</span>
              </p>
              <button
                type="button"
                className="action"
                aria-disabled={isBusy(opened, role)}
                onClick={(event) => {
                  if (isBusy(opened, role)) return;
                  // The button goes with its line.
                  handFocusTo(event.currentTarget.closest("section")!);
                  onGiveBack(role, documentId);
                }}
              >
                Give back
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h3>{entries.length === LISTED_ENTRIES ? `The newest ${LISTED_ENTRIES} things done` : "Everything done, newest first"}</h3>
        {entries.length === 0 && <p>Nothing yet. Open a document, ask a question or take access away.</p>}
        <ol>
          {entries.map((entry, place) => (
            <li key={place}>
              <p className="who">
                <time dateTime={entry.at}>{timeOf(entry.at)}</time> {entry.employee_name}
              </p>
              <p>
                {ACTIONS[entry.action]}
                {entry.action === "ask"
                  ? entry.outcome === "done" && `. Its answer used ${countOf(entry.document_ids.length)}`
                  : entry.document_ids.map((id) => (
                      <span key={id}>
                        : <DocumentName id={id} cited={opened.cited} />
                      </span>
                    ))}
                . <span className="outcome">{OUTCOMES[entry.outcome]}.</span>
              </p>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

/** The API gives only IDs here. The page knows the title of what it has shown. */
function DocumentName({ id, cited }: { id: string; cited: Record<string, Citation> }) {
  const known = cited[id];
  return known ? `${SOURCE_NAMES[known.source]}, “${known.title}”` : `document ${id}`;
}

const countOf = (documents: number) => `${documents} document${documents === 1 ? "" : "s"}`;
// With the day, because a sandbox lasts over midnight.
const timeOf = (at: string) =>
  new Date(at).toLocaleString("en", { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
