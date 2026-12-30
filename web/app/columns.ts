/** A starter question in each employee's column, and what this visitor took away from them. Hides that an employee is loaded only once,
 * that a change of access is followed by the same question, and that what belongs to another question is dropped. */

import { type Answer, ApiError, asEmployee, type Citation, type MemberRole, type StarterAnswer } from "./api";
import type { Pair } from "./conversations";

export type StarterQuestion = { id: string; question: string; opens_with: Pair };

/** What the page knows about one employee. */
export type Column =
  | { state: "loading" }
  | { state: "failed"; message: string }
  | {
      state: "ready";
      documents: number;
      /** Null when no saved answer fits what the employee may read now. */
      answer: StarterAnswer | Answer | null;
      asking: "no" | "waiting" | ApiError;
    };
export type Columns = Partial<Record<MemberRole, Column>>;

/** How far a press on the big button is, or what stopped the last one. "deleted": another tab had deleted the document for everyone. */
export type Press = "none" | "taking" | "taken" | "giving" | "given" | "deleted" | { stopped: string };
export type Access = {
  /** The IDs of what this visitor took away from this employee and can give back. */
  takenAway: string[];
  press: Press;
};

export type Opened = {
  starter: StarterQuestion;
  columns: Columns;
  access: Partial<Record<MemberRole, Access>>;
  /** By ID, what the answers cited and what was opened: the API gives no titles of what was taken away. */
  cited: Record<string, Citation>;
};

export const accessOf = ({ access }: Opened, role: MemberRole): Access => access[role] ?? { takenAway: [], press: "none" };
export const isRunning = (press: Press): boolean => typeof press === "string" && press !== "none" && press !== "deleted";
/** One thing at a time for each employee: a change of access waits for an answer that is being written. */
export function isBusy(opened: Opened, role: MemberRole): boolean {
  const column = opened.columns[role];
  return isRunning(accessOf(opened, role).press) || (column?.state === "ready" && column.asking === "waiting");
}

export const whenOpened = (starter: StarterQuestion): Opened => ({ starter, columns: {}, access: {}, cited: {} });

/** `onAccessChange` is told whose access changed, or may have changed when the reply was lost, before anything is read again. */
export function startColumns(
  first: StarterQuestion,
  onChange: (now: Opened) => void,
  onAccessChange: (roles: MemberRole[]) => void,
) {
  let now = whenOpened(first);
  // The changes of each employee's access, until their replies are there. What is read before that could be out of date. More than one
  // when another question was opened meanwhile.
  const changes: Partial<Record<MemberRole, Promise<unknown>>> = {};
  // All deletions so far. Everybody's reading waits for them, also that of an employee who is chosen meanwhile.
  let deletion: Promise<unknown> = Promise.resolve();
  // Only the newest reading of each employee counts: the reply to an older one can come later, from before a change.
  const newestReadings: Partial<Record<MemberRole, symbol>> = {};

  function put(next: Partial<Opened>) {
    now = { ...now, ...next };
    onChange(now);
  }

  function know(role: MemberRole, column: Column) {
    const citations = (column.state === "ready" && column.answer?.citations) || [];
    const cited = Object.fromEntries(citations.map((one) => [one.document_id, one]));
    put({ columns: { ...now.columns, [role]: column }, cited: { ...now.cited, ...cited } });
  }

  const knowAccess = (role: MemberRole, access: Partial<Access>) =>
    put({ access: { ...now.access, [role]: { ...accessOf(now, role), ...access } } });

  /** Null when another question was opened meanwhile, or a newer reading of this employee began. */
  async function read(role: MemberRole): Promise<Column | null> {
    const { starter } = now;
    const reading = (newestReadings[role] = Symbol());
    const isNewest = () => now.starter === starter && newestReadings[role] === reading;
    await Promise.all([changes[role], deletion]);
    const employee = asEmployee(role);
    try {
      const [readable, answer] = await Promise.all([employee.readableDocuments(), employee.starterAnswer(starter.id)]);
      if (!isNewest()) return null;
      knowAccess(role, { takenAway: readable.taken_away });
      return { state: "ready", documents: readable.count, answer, asking: "no" };
    } catch (error) {
      return isNewest() ? { state: "failed", message: (error as ApiError).message } : null;
    }
  }

  async function readAgain(role: MemberRole) {
    const column = await read(role);
    if (column) know(role, column);
  }

  function load(role: MemberRole) {
    know(role, { state: "loading" });
    void readAgain(role);
  }

  /** What was said about a deletion in another tab is over when the visitor does the next thing, which can be about somebody else. */
  function forgetDeleted() {
    const roles = Object.keys(now.access) as MemberRole[];
    for (const role of roles) if (accessOf(now, role).press === "deleted") knowAccess(role, { press: "none" });
  }

  /** Whether a document that was not found is deleted for everyone, and not only taken away from this employee in another tab. */
  const isDeleted = (role: MemberRole, documentId: string): boolean =>
    now.columns[role]?.state === "ready" && !accessOf(now, role).takenAway.includes(documentId);

  async function ask(role: MemberRole) {
    const { starter } = now;
    const column = now.columns[role];
    if (column?.state !== "ready") return;
    know(role, { ...column, asking: "waiting" });
    const reply = await asEmployee(role)
      .ask(starter.question)
      .catch((error: ApiError) => error);
    // A note can have been added meanwhile.
    const latest = now.columns[role];
    if (now.starter !== starter || latest?.state !== "ready") return;
    know(role, reply instanceof ApiError ? { ...latest, asking: reply } : { ...latest, answer: reply, asking: "no" });
  }

  /** Takes the documents away from the employee or gives them back, and then asks the same question again. The old answer stays on the
   * screen until the new one is there. When none is saved, `asksLive` decides whether a model is asked. */
  async function change(role: MemberRole, documentIds: string[], isRemoval: boolean, asksLive: boolean) {
    const { starter } = now;
    forgetDeleted();
    knowAccess(role, { press: isRemoval ? "taking" : "giving" });
    const { removeAccess, restoreAccess } = asEmployee(role);
    const sent = Promise.all(
      documentIds.map((id) =>
        (isRemoval ? removeAccess(id) : restoreAccess(id)).then(
          () => null,
          (error: ApiError) => error,
        ),
      ),
    );
    changes[role] = Promise.all([changes[role], sent]);
    const errors = await sent;
    onAccessChange([role]);
    if (now.starter !== starter) return;
    // Not found: gone already, in another tab.
    const missing = documentIds.filter((_, place) => errors[place]?.status === 404);
    const failure = errors.find((error) => error !== null && error.status !== 404);
    const done = documentIds.filter((id, place) => errors[place] === null || missing.includes(id));
    const others = accessOf(now, role).takenAway.filter((id) => !done.includes(id));
    knowAccess(role, { takenAway: isRemoval ? [...others, ...done] : others });
    if (!failure) knowAccess(role, { press: isRemoval ? "taken" : "given" });

    const column = await read(role);
    if (!column) {
      // The employee was chosen for a column meanwhile, which reads by itself.
      if (now.starter === starter) knowAccess(role, { press: failure ? { stopped: failure.message } : "none" });
      return;
    }
    // A reply that got lost says nothing about the change. What was read since then does.
    const isDone = documentIds.every((id) => accessOf(now, role).takenAway.includes(id) === isRemoval);
    if (failure && !isDone) {
      // An old answer says more than a failure. A column that still loads has none, and nothing else would end its loading.
      if (column.state === "ready" || now.columns[role]?.state === "loading") know(role, column);
      const isUnchanged = done.length === 0 && (column.state === "ready" || !failure.mayBeDone);
      return knowAccess(role, { press: { stopped: isUnchanged ? `${failure.message} Nothing has changed.` : failure.message } });
    }
    know(role, column);
    const press = missing.some((id) => isDeleted(role, id)) ? "deleted" : "none";
    if (asksLive && column.state === "ready" && column.answer === null) await ask(role);
    if (now.starter === starter) knowAccess(role, { press });
  }

  return {
    /** Loads those of the two that failed: what stops the one, such as a failed cast, mostly stops both. */
    tryAgain: (pair: Pair) => pair.filter((role) => now.columns[role]?.state === "failed" && !isBusy(now, role)).forEach(load),
    /** Loads those of the two who were not chosen before. */
    show(pair: Pair) {
      forgetDeleted();
      pair.filter((role) => !now.columns[role]).forEach(load);
    },
    /** Puts another starter question in the place of this one, for its own two employees. */
    open(starter: StarterQuestion) {
      // Another object each time, so that a late reply knows that its question was left, also when the same one is opened again.
      put({ ...whenOpened({ ...starter }), cited: now.cited });
      starter.opens_with.forEach(load);
    },
    async askLive(role: MemberRole) {
      if (!isBusy(now, role)) await ask(role);
    },
    /** Keeps the title of a document, for when it is taken away. */
    remember: (cited: Citation) => put({ cited: { ...now.cited, [cited.document_id]: cited } }),
    /** Counts a note that was added for these employees. Reading again instead would throw away an answer that was asked live.
     * shortcut: a column that is read at that very moment can be one off until its next reading, read it again if anyone notices. */
    addDocument(roles: MemberRole[]) {
      for (const role of roles) {
        const column = now.columns[role];
        if (column?.state === "ready") know(role, { ...column, documents: column.documents + 1 });
      }
    },
    /** Takes away the first document that the employee's answer cites. This and `giveBack` belong to the big button, whose press is the
     * visitor's own act, so they may use one of their answers. */
    async takeAway(role: MemberRole) {
      const column = now.columns[role];
      const first = column?.state === "ready" ? column.answer?.citations[0] : undefined;
      if (first && !isBusy(now, role)) await change(role, [first.document_id], true, true);
    },
    /** Gives back all that was taken away from the employee. */
    async giveBack(role: MemberRole) {
      if (!isBusy(now, role)) await change(role, accessOf(now, role).takenAway, false, true);
    },
    /** Takes one document away from the employee, or gives it back. */
    async changeOne(role: MemberRole, documentId: string, isRemoval: boolean) {
      if (!isBusy(now, role)) await change(role, [documentId], isRemoval, false);
    },
    /** Deletes the document for every employee, and then reads all columns again. Fails with an `ApiError`. */
    async deleteForAll(role: MemberRole, documentId: string) {
      // Also who has no column yet, but whose access is being changed.
      const roles = Object.keys({ ...now.columns, ...now.access }) as MemberRole[];
      forgetDeleted();
      const sent = asEmployee(role).deleteDocument(documentId);
      // What is read meanwhile waits for it, whether it works or not.
      await (deletion = Promise.all([deletion, sent.catch(() => {})]));
      onAccessChange(roles);
      await Promise.all(roles.map(readAgain));
      await sent.catch((error: ApiError) => {
        if (error.status !== 404 || !isDeleted(role, documentId)) throw error;
      });
    },
  };
}
