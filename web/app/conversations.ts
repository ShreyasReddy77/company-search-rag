/** The visitor's own questions. Hides that each of the two employees has a conversation of their own on the server, and drops a
 * reply that comes after its conversation is over. */

import { type Answer, type ApiError, asEmployee, type MemberRole } from "./api";

export type Pair = [MemberRole, MemberRole];
/** Which of the two columns, the left or the right one. */
export type ColumnIndex = 0 | 1;
export type Reply = "waiting" | ApiError | Answer;
export type AskedQuestion = { question: string; replies: [Reply, Reply] };
/** What is on the screen, the oldest question first. */
export type Conversations = { pair: Pair; asked: AskedQuestion[] };

export function startConversations(pair: Pair, onChange: (now: Conversations) => void) {
  let now: Conversations = { pair, asked: [] };
  let ids: [string?, string?] = [];

  function show(next: Conversations) {
    now = next;
    onChange(now);
  }

  function start(chosen: Pair) {
    ids = [];
    show({ pair: chosen, asked: [] });
  }

  async function send(question: string, index: ColumnIndex) {
    const askedIn = ids;
    const reply = await asEmployee(now.pair[index])
      .ask(question, askedIn[index])
      .catch((error: ApiError) => error);
    if (askedIn !== ids) return;
    if ("conversation_id" in reply) ids[index] = reply.conversation_id;
    putLast(index, reply);
  }

  function putLast(index: ColumnIndex, reply: Reply) {
    const { question, replies } = now.asked.at(-1)!;
    const changed: [Reply, Reply] = index === 0 ? [reply, replies[1]] : [replies[0], reply];
    show({ ...now, asked: [...now.asked.slice(0, -1), { question, replies: changed }] });
  }

  return {
    choose: start,
    startAnew: () => start(now.pair),
    async ask(question: string) {
      if (isWaiting(now)) return;
      show({ ...now, asked: [...now.asked, { question, replies: ["waiting", "waiting"] }] });
      await Promise.all([send(question, 0), send(question, 1)]);
    },
    /** Asks one employee the last question once more. */
    async askAgain(index: ColumnIndex) {
      putLast(index, "waiting");
      await send(now.asked.at(-1)!.question, index);
    },
  };
}

export const isAnswer = (reply: Reply | undefined): reply is Answer => typeof reply === "object" && "outcome" in reply;

/** One question at a time: a follow-up needs the answer before it. */
export const isWaiting = ({ asked }: Conversations): boolean => asked.at(-1)?.replies.includes("waiting") ?? false;
