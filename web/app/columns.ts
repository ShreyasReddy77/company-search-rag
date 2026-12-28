/** The opening question in each employee's column. Hides that an employee is loaded only once, so that no late reply can replace
 * what came after it. */

import { type Answer, type ApiError, asEmployee, type MemberRole } from "./api";
import type { Pair } from "./conversations";

/** What the page knows about one employee. */
export type Column =
  | { state: "loading" }
  | { state: "failed"; message: string }
  | {
      state: "ready";
      documents: number;
      /** Null when no saved answer fits what the employee may read now. */
      answer: Answer | null;
      asking: "no" | "waiting" | ApiError;
    };
export type Columns = Partial<Record<MemberRole, Column>>;

export function startColumns(starter: { id: string; question: string }, onChange: (now: Columns) => void) {
  let now: Columns = {};

  function know(role: MemberRole, column: Column) {
    now = { ...now, [role]: column };
    onChange(now);
  }

  async function load(role: MemberRole) {
    know(role, { state: "loading" });
    const employee = asEmployee(role);
    try {
      const [{ count: documents }, answer] = await Promise.all([employee.readableDocuments(), employee.starterAnswer(starter.id)]);
      know(role, { state: "ready", documents, answer, asking: "no" });
    } catch (error) {
      know(role, { state: "failed", message: (error as ApiError).message });
    }
  }

  return {
    /** Loads those of the two that failed: what stops the one, such as a failed cast, mostly stops both. */
    tryAgain: (pair: Pair) => pair.filter((role) => now[role]?.state === "failed").forEach(load),
    /** Loads those of the two who were not chosen before. */
    show: (pair: Pair) => pair.filter((role) => !now[role]).forEach(load),
    async askLive(role: MemberRole) {
      const column = now[role];
      if (column?.state !== "ready") return;
      know(role, { ...column, asking: "waiting" });
      try {
        know(role, { ...column, answer: await asEmployee(role).ask(starter.question), asking: "no" });
      } catch (error) {
        know(role, { ...column, asking: error as ApiError });
      }
    },
  };
}
