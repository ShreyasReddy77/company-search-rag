/** The visitor's own questions. Hides that each of the two employees has a conversation of their own on the server, and drops a
 * reply that comes after its conversation is over. */

import { type Answer, type ApiError, asEmployee, type MemberRole } from "./api";

export type Pair = [MemberRole, MemberRole];
export type Place = 0 | 1;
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

  async function send(question: string, place: Place) {
    const askedIn = ids;
    const reply = await asEmployee(now.pair[place])
      .ask(question, askedIn[place])
      .catch((error: ApiError) => error);
    if (askedIn !== ids) return;
    if ("conversation_id" in reply) ids[place] = reply.conversation_id;
    putLast(place, reply);
  }

  function putLast(place: Place, reply: Reply) {
    const { question, replies } = now.asked.at(-1)!;
    const changed: [Reply, Reply] = place === 0 ? [reply, replies[1]] : [replies[0], reply];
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
    async askAgain(place: Place) {
      putLast(place, "waiting");
      await send(now.asked.at(-1)!.question, place);
    },
  };
}

/** One question at a time: a follow-up needs the answer before it. */
export const isWaiting = ({ asked }: Conversations): boolean => asked.at(-1)?.replies.includes("waiting") ?? false;
