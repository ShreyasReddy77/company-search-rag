/** The visitor's own questions. Hides that each of the two employees has a conversation of their own on the server, which answer there
 * belongs to which question here, and drops a reply that comes after its conversation is over. */

import { type Answer, ApiError, asEmployee, type MemberRole } from "./api";

export type Pair = [MemberRole, MemberRole];
/** Which of the two columns, the left or the right one. */
export type ColumnIndex = 0 | 1;
/** An answer can be asked for again when it was read again after a change of access, and nothing is there now. */
export type Reply = "waiting" | ApiError | (Answer & { canAskAgain?: boolean });
export type AskedQuestion = {
  question: string;
  /** No follow-up, so the server leaves the conversation before it out. */
  standsAlone?: boolean;
  replies: [Reply, Reply];
};
/** What is on the screen, the oldest question first. */
export type Conversations = {
  pair: Pair;
  asked: AskedQuestion[];
  /** Why the answers could not be read again after a change of access. Until then they can be out of date. */
  unchecked: ApiError | null;
};

export const whenChosen = (pair: Pair): Conversations => ({ pair, asked: [], unchecked: null });

export function startConversations(pair: Pair, onChange: (now: Conversations) => void) {
  let now = whenChosen(pair);
  let ids: [string?, string?] = [];
  // Ends when everything that was asked or read so far is there. Never fails.
  let underWay: Promise<unknown> = Promise.resolve();
  // The last reading alone: a question waits for no other question.
  let reading: Promise<unknown> = Promise.resolve();

  function show(next: Conversations) {
    now = next;
    onChange(now);
  }

  function start(chosen: Pair) {
    ids = [];
    underWay = reading = Promise.resolve();
    show(whenChosen(chosen));
  }

  async function send({ question, standsAlone }: AskedQuestion, index: ColumnIndex) {
    const askedIn = ids;
    // A reading that began before this question would not have its answer, or an older one to the same words.
    await reading;
    if (askedIn !== ids) return;
    const reply = await asEmployee(now.pair[index])
      .ask(question, askedIn[index], standsAlone)
      .catch((error: ApiError) => error);
    if (askedIn !== ids) return;
    if ("conversation_id" in reply) ids[index] = reply.conversation_id;
    putLast(index, reply);
  }

  function putLast(index: ColumnIndex, reply: Reply) {
    show({ ...now, asked: [...now.asked.slice(0, -1), withReply(now.asked.at(-1)!, index, reply)] });
  }

  async function read(roles: MemberRole[], readIn: typeof ids) {
    // Also those that were to be read the last time.
    const chosen = now.unchecked ? now.pair : roles;
    const conversations = await Promise.all(
      now.pair.map((role, index) => {
        const id = chosen.includes(role) && readIn === ids && readIn[index];
        if (!id) return null;
        return asEmployee(role).conversation(id).then(({ questions }) => questions, (error: ApiError) => error);
      }),
    );
    if (readIn !== ids) return;
    let { asked } = now;
    let unchecked: ApiError | null = null;
    conversations.forEach((saved, place) => {
      const index = place as ColumnIndex;
      if (Array.isArray(saved)) asked = renewed(asked, index, saved);
      // The sandbox is over, and its answers with it.
      else if (saved?.status === 404) asked = asked.map((one) => (isAnswer(one.replies[index]) ? withReply(one, index, saved) : one));
      else unchecked ??= saved;
    });
    show({ ...now, asked, unchecked });
  }

  return {
    choose: start,
    startAnew: () => start(now.pair),
    async ask(question: string, standsAlone?: boolean) {
      if (isWaiting(now)) return;
      const one: AskedQuestion = { question, standsAlone, replies: ["waiting", "waiting"] };
      show({ ...now, asked: [...now.asked, one] });
      await (underWay = Promise.all([underWay, send(one, 0), send(one, 1)]));
    },
    /** Asks one employee the last question once more. */
    async askAgain(index: ColumnIndex) {
      putLast(index, "waiting");
      await (underWay = Promise.all([underWay, send(now.asked.at(-1)!, index)]));
    },
    /** Reads the answers of these employees again, because their access changed. Waits for a question that is under way. */
    async readAgain(roles: MemberRole[]) {
      const readIn = ids;
      await (underWay = reading = underWay.then(() => read(roles, readIn)));
    },
  };
}

/** The questions with the answers that the server has for this column now. From the last one backwards, because a question that was asked
 * again is there twice, and one that was not answered is not there. */
function renewed(asked: AskedQuestion[], index: ColumnIndex, saved: Answer[]): AskedQuestion[] {
  let left = saved;
  return asked
    .toReversed()
    .map((one) => {
      const old = one.replies[index];
      if (!isAnswer(old)) return one;
      const place = left.findLastIndex(({ question }) => question === old.question);
      const found = left[place];
      // One that is not there says nothing about those before it.
      if (found) left = left.slice(0, place);
      // The same answer is still readable with all that was behind it, which the server does not send again.
      if (!found || (found.outcome === "answered" && found.text === old.text)) return one;
      return withReply(one, index, { ...found, canAskAgain: found.outcome === "not_found" });
    })
    .toReversed();
}

const withReply = (one: AskedQuestion, index: ColumnIndex, reply: Reply): AskedQuestion => ({
  ...one,
  replies: index === 0 ? [reply, one.replies[1]] : [one.replies[0], reply],
});

export const isAnswer = (reply: Reply | undefined): reply is Exclude<Reply, "waiting" | ApiError> =>
  typeof reply === "object" && "outcome" in reply;

/** One question at a time: a follow-up needs the answer before it. */
export const isWaiting = ({ asked }: Conversations): boolean => asked.at(-1)?.replies.includes("waiting") ?? false;
