/** Calls our API. Hides the visitor cookie, the sign-ins and their tokens. Every failure becomes an `ApiError` with a message to show. */

export type MemberRole = "engineer" | "sales" | "people" | "finance" | "contractor";
export type CastMember = { role: MemberRole; name: string; title: string };
export type Source =
  | "confluence"
  | "fireflies"
  | "github"
  | "gmail"
  | "google_drive"
  | "hubspot"
  | "jira"
  | "linear"
  | "slack"
  // A visitor's own.
  | "note";
export type Citation = { name: string; document_id: string; title: string; source: Source };
/** What the demo-only panel "Behind the answer" shows. */
export type Behind = {
  /** What the model that answers was given. Null as a place: not found by that search. */
  given: (Citation & { by_words: number | null; by_meaning: number | null })[];
  /** Null when nobody saved it in advance. */
  held_back: { title: string; source: Source }[] | null;
};
export type Answer = {
  question: string;
  outcome: "answered" | "not_found";
  text: string;
  citations: Citation[];
  /** Missing after a conversation is read again: it is not saved. */
  behind?: Behind;
};
export type StarterAnswer = Answer & {
  /** Whether it was saved for an employee whose access to a document was taken away. */
  after_removal: boolean;
};
export type ReadableDocuments = {
  count: number;
  /** The IDs of what this visitor took away from this employee and can give back. */
  taken_away: string[];
};
export type OpenedDocument = { id: string; source: Source; title: string; content: string };
export type AuditEntry = {
  at: string;
  request_id: string;
  employee_id: string;
  employee_name: string;
  action: "open" | "remove" | "restore" | "delete" | "ask" | "add";
  document_ids: string[];
  outcome: "done" | "not_found" | "no_answer";
};

// The API gives 10 seconds when a model or the database is busy, up to 10 minutes after too many sign-ins, and the hours until
// midnight when a cap is reached.
const LONGEST_WAIT_SECONDS = 600;
// The API ends an answer after 20 seconds. Without a limit of our own a lost connection could leave a column waiting for minutes.
export const LONGEST_REPLY_MS = 40_000;
// Rarely a reply takes many seconds although the site is quick for others at that moment (NOTES.md, "The slow spell").
const SEND_AGAIN_MS = 3_000;

export class ApiError extends Error {
  constructor(
    message: string,
    /** 0 when no reply came. */
    readonly status: number,
    /** Whether the same call can work in a few minutes. */
    readonly canAskAgain: boolean,
    /** The server may have done what was asked, such as saving an answer, although its reply never got here. */
    readonly mayBeDone = false,
  ) {
    super(message);
  }
}

async function call<Body>(path: string, init?: RequestInit): Promise<Body> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      // No reply is kept anyway. Without this Chrome lets the second reading of an address wait for the first, in case it can be,
      // so one slow reply would hold both columns.
      cache: "no-store",
      signal: AbortSignal.timeout(LONGEST_REPLY_MS),
    });
  } catch {
    throw new ApiError("The site can't be reached.", 0, true, true);
  }
  // A change of access has nothing to say.
  if (response.status === 204) return undefined as Body;
  // Not JSON when the server in front of the API replies instead of it.
  const body: unknown = await response.json().catch(() => null);
  if (response.ok && body !== null) return body as Body;
  const message = (body as { error?: string } | null)?.error;
  if (message === undefined) throw new ApiError("Something went wrong.", response.status, true, true);
  const wait = response.headers.get("Retry-After");
  // An error of the API's own (500) says nothing about waiting.
  const isMistake = response.status === 500;
  const canAskAgain = isMistake || (wait !== null && Number(wait) <= LONGEST_WAIT_SECONDS);
  throw new ApiError(message, response.status, canAskAgain, isMistake);
}

/** Only for a reading that leaves no trace: a slow one is sent a second time, and the first reply counts. When one of the two fails,
 * the other one is waited for. */
async function callAgainIfSlow<Body>(path: string, init?: RequestInit): Promise<Body> {
  const first = call<Body>(path, init);
  let timer: ReturnType<typeof setTimeout>;
  const tooLong = new Promise<null>((resolve) => {
    timer = setTimeout(() => resolve(null), SEND_AGAIN_MS);
  });
  const inTime = await Promise.race([first, tooLong]).finally(() => clearTimeout(timer));
  if (inTime !== null) return inTime;
  const second = call<Body>(path, init);
  // A refusal (4xx), such as that no saved answer fits, is a reply like any other.
  const orIfItFails = (sent: Promise<Body>, other: Promise<Body>) =>
    sent.catch((error: ApiError) => {
      if (error.status === 0 || error.status >= 500) return other;
      throw error;
    });
  return Promise.race([orIfItFails(first, second), orIfItFails(second, first)]);
}

/** Keeps the promise until it fails, so that the next one who asks tries again. */
function keep<Key, Value>(kept: Map<Key, Promise<Value>>, key: Key, start: () => Promise<Value>): Promise<Value> {
  const before = kept.get(key);
  if (before) return before;
  const started = start();
  kept.set(key, started);
  started.catch(() => forget(kept, key, started));
  return started;
}

function forget<Key, Value>(kept: Map<Key, Promise<Value>>, key: Key, failed: Promise<Value>) {
  if (kept.get(key) === failed) kept.delete(key);
}

const cast = new Map<"cast", Promise<CastMember[]>>();
// In memory only, so a reload signs out.
const tokens = new Map<MemberRole, Promise<string>>();

/** Always the first request: its reply brings the visitor cookie. Two first requests at once would be two visitors, each with a
 * sandbox of their own, so every other call waits for this one. */
export const listCast = () => keep(cast, "cast", () => call<CastMember[]>("/cast"));

const pathOf = (documentId: string) => `/documents/${encodeURIComponent(documentId)}`;

/** The calls of one signed-in employee, each with that employee's own token. */
export function asEmployee(role: MemberRole) {
  const signIn = () =>
    keep(tokens, role, async () => (await call<{ token: string }>(`/sign-in/${role}`, { method: "POST" })).token);

  async function signedIn<Body>(path: string, init?: RequestInit, send = call<Body>): Promise<Body> {
    await listCast();
    const withToken = async (token: Promise<string>) =>
      send(path, { ...init, headers: { ...init?.headers, Authorization: `Bearer ${await token}` } });
    const token = signIn();
    try {
      return await withToken(token);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) throw error;
      // It can have had only 5 minutes left.
      forget(tokens, role, token);
      return withToken(signIn());
    }
  }

  return {
    readableDocuments: () => signedIn<ReadableDocuments>("/readable-documents", undefined, callAgainIfSlow),
    /** Null when no saved answer fits what this employee may read now. */
    starterAnswer: (questionId: string) =>
      signedIn<StarterAnswer>(`/starter-answers/${questionId}`, undefined, callAgainIfSlow).catch((error: ApiError) => {
        if (error.status === 404) return null;
        throw error;
      }),
    /** Without a conversation it starts one. The reply names it, for the next question. One that stands alone is answered without what
     * was asked before it. */
    ask: (question: string, conversationId?: string, standsAlone?: boolean) =>
      signedIn<Answer & { conversation_id: string }>("/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, conversation_id: conversationId, stands_alone: standsAlone }),
      }),
    /** The visitor's own document, for these readers only. The employee need not be one of them. Never sent again by itself: it would be
     * a second note. */
    addNote: (text: string, readers: MemberRole[]) =>
      signedIn<{ id: string; title: string }>("/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, readers }),
      }),
    openDocument: (documentId: string) => signedIn<OpenedDocument>(pathOf(documentId)),
    removeAccess: (documentId: string) => signedIn<void>(`${pathOf(documentId)}/access`, { method: "DELETE" }),
    restoreAccess: (documentId: string) => signedIn<void>(`${pathOf(documentId)}/access`, { method: "PUT" }),
    /** For every employee of this visitor, and nobody can give it back. */
    deleteDocument: (documentId: string) => signedIn<void>(pathOf(documentId), { method: "DELETE" }),
    /** Its questions with the answers that this employee may read now, the oldest first. */
    conversation: (conversationId: string) =>
      signedIn<{ conversation_id: string; questions: Answer[] }>(`/conversations/${conversationId}`),
    /** What this visitor did as any employee, the newest first. */
    auditLog: () => signedIn<AuditEntry[]>("/audit-log"),
  };
}
