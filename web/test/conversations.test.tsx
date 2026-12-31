import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { ApiError } from "../app/api";
import { type Conversations, startConversations } from "../app/conversations";

type Asked = { employee: string; question: string; conversation_id?: string; stands_alone?: boolean };

let asked: Asked[] = [];
let shown: Conversations;
/** Replies to a question, and names the conversation after the employee and how many of them there were. */
let reply: (request: Asked) => Response | Promise<Response>;
/** What the server has of a conversation now. */
let conversation: (id: string) => Response | Promise<Response>;
let conversationsRead: string[] = [];

const answer = ({ employee, question, conversation_id }: Asked) =>
  Response.json({
    conversation_id: conversation_id ?? `${employee} ${asked.filter((one) => one.employee === employee).length}`,
    question,
    outcome: "not_found",
    text: `Nothing for ${employee}.`,
    citations: [],
  });
const stopped = () => Response.json({ error: "Stopped." }, { status: 503, headers: { "Retry-After": "10" } });

beforeEach(() => {
  asked = [];
  reply = answer;
  conversationsRead = [];
  globalThis.fetch = async (path, init) => {
    if (path === "/api/cast") return Response.json([]);
    const read = String(path).match(/^\/api\/conversations\/(.*)/)?.[1];
    if (read) return conversation(read);
    if (path !== "/api/ask") return Response.json({ token: String(path).split("/").at(-1) });
    const employee = new Headers(init?.headers).get("Authorization")!.replace("Bearer ", "");
    const request = { employee, ...JSON.parse(init?.body as string) };
    asked.push(request);
    return reply(request);
  };
});

const start = () => startConversations(["finance", "engineer"], (now) => (shown = now));
/** Who was asked in which conversation, since the last time. */
const conversationsAsked = () => {
  const list = asked.map(({ employee, conversation_id }) => `${employee}: ${conversation_id ?? "new"}`).sort();
  asked = [];
  return list;
};
const replies = () =>
  shown.asked.map((one) => one.replies.map((given) => (given instanceof ApiError ? given.message : given === "waiting" ? given : given.text)));

test("a follow-up goes to each employee's own conversation", async () => {
  const own = start();
  await own.ask("Who?");
  assert.deepEqual(conversationsAsked(), ["engineer: new", "finance: new"]);
  await own.ask("And why?");
  assert.deepEqual(conversationsAsked(), ["engineer: engineer 1", "finance: finance 1"]);
  assert.deepEqual(shown.asked.map(({ question }) => question), ["Who?", "And why?"]);
  assert.deepEqual(replies()[1], ["Nothing for finance.", "Nothing for engineer."]);
});

test("a question that stands alone says so, also when it is asked again, and the next one does not", async () => {
  const own = start();
  await own.ask("Who?");
  reply = (request) => (request.employee === "engineer" ? stopped() : answer(request));
  await own.ask("What is in my note?", true);
  assert.deepEqual(replies()[1], ["Nothing for finance.", "Stopped."]);
  reply = answer;
  await own.askAgain(1);
  await own.ask("And why?");
  assert.deepEqual(asked.map(({ question, stands_alone }) => [question, stands_alone]), [
    ["Who?", undefined],
    ["Who?", undefined],
    ["What is in my note?", true],
    ["What is in my note?", true],
    ["What is in my note?", true],
    ["And why?", undefined],
    ["And why?", undefined],
  ]);
  assert.deepEqual(conversationsAsked().slice(0, 3), ["engineer: engineer 1", "engineer: engineer 1", "engineer: engineer 1"]);
});

test("a question that stands alone still does so after its answer was taken away and is asked for again", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("What is in my note?", true);
  keep(["What is in my note?"], [0]);
  await own.readAgain(["finance"]);
  asked = [];
  await own.askAgain(0);
  assert.deepEqual(asked.map(({ stands_alone }) => stands_alone), [true]);
});

test("choosing another employee starts a new conversation for both", async () => {
  const own = start();
  await own.ask("Who?");
  own.choose(["finance", "sales"]);
  assert.deepEqual(shown, { pair: ["finance", "sales"], asked: [], unchecked: null });
  conversationsAsked();
  await own.ask("And why?");
  assert.deepEqual(conversationsAsked(), ["finance: new", "sales: new"]);
});

test("a new conversation is empty for both, and a late reply to the old one does not get into it", async () => {
  const own = start();
  let send = () => {};
  reply = (request) => new Promise((resolve) => (send = () => resolve(answer(request))));
  const old = own.ask("Who?");
  await new Promise((resolve) => setTimeout(resolve, 20));
  own.startAnew();
  assert.deepEqual(shown, { pair: ["finance", "engineer"], asked: [], unchecked: null });
  reply = answer;
  conversationsAsked();
  await own.ask("Something else?");
  const now = shown;
  send();
  await Promise.race([old, new Promise((resolve) => setTimeout(resolve, 20))]);
  assert.equal(shown, now);
  assert.deepEqual(conversationsAsked(), ["engineer: new", "finance: new"]);
  await own.ask("And why?");
  assert.deepEqual(conversationsAsked(), ["engineer: engineer 1", "finance: finance 1"]);
});

test("ask again asks only the employee who got no answer", async () => {
  const own = start();
  reply = (request) => (request.employee === "engineer" ? stopped() : answer(request));
  await own.ask("Who?");
  assert.deepEqual(replies(), [["Nothing for finance.", "Stopped."]]);
  conversationsAsked();
  reply = answer;
  const again = own.askAgain(1);
  assert.deepEqual(replies(), [["Nothing for finance.", "waiting"]]);
  await again;
  assert.deepEqual(conversationsAsked(), ["engineer: new"]);
  assert.deepEqual(replies(), [["Nothing for finance.", "Nothing for engineer."]]);
});

test("ask again in both columns asks both at once", async () => {
  const own = start();
  reply = stopped;
  await own.ask("Who?");
  conversationsAsked();
  const sends: (() => void)[] = [];
  reply = (request) => new Promise((resolve) => sends.push(() => resolve(answer(request))));
  const both = [own.askAgain(0), own.askAgain(1)];
  await new Promise((resolve) => setTimeout(resolve, 20));
  // Neither has its answer yet.
  assert.deepEqual(conversationsAsked(), ["engineer: new", "finance: new"]);
  sends.forEach((send) => send());
  await Promise.all(both);
  assert.deepEqual(replies().flat().includes("waiting"), false);
});

test("a question without an answer does not end the conversation", async () => {
  const own = start();
  await own.ask("Who?");
  reply = (request) => (request.employee === "engineer" ? stopped() : answer(request));
  await own.ask("And why?");
  reply = answer;
  conversationsAsked();
  await own.ask("And when?");
  assert.deepEqual(conversationsAsked(), ["engineer: engineer 1", "finance: finance 1"]);
});

test("while one column waits, no other question is asked", async () => {
  const own = start();
  let send = () => {};
  reply = (request) =>
    request.employee === "engineer" ? new Promise((resolve) => (send = () => resolve(answer(request)))) : answer(request);
  const first = own.ask("Who?");
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.deepEqual(replies(), [["Nothing for finance.", "waiting"]]);
  void own.ask("Too early?");
  assert.equal(shown.asked.length, 1);
  assert.equal(asked.length, 2);
  send();
  await first;
});

/** The server keeps these questions, each with the number of the answer. A hidden one reads as if nothing was found. */
function keep(questions: string[], hidden: number[] = []) {
  conversation = (id) => {
    conversationsRead.push(id);
    return Response.json({
      conversation_id: id,
      questions: questions.map((question, place) => ({
        question,
        outcome: hidden.includes(place) ? "not_found" : "answered",
        text: hidden.includes(place) ? "Nothing now." : `Answer ${place} for ${id.split(" ")[0]}.`,
        citations: [],
      })),
    });
  };
}
/** As the server answers a question that it keeps at this place. */
const answered = (place: number) => (request: Asked) =>
  Response.json({
    conversation_id: `${request.employee} 1`,
    question: request.question,
    outcome: "answered",
    text: `Answer ${place} for ${request.employee}.`,
    citations: [],
    behind: { given: [], held_back: null },
  });
const canAskAgain = () => shown.asked.map((one) => one.replies.map((given) => given !== "waiting" && given.canAskAgain === true));

test("after a change the old answers are read again, and come back when access is given back", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("Who?");
  reply = answered(1);
  await own.ask("And why?");

  keep(["Who?", "And why?"], [0, 1]);
  await own.readAgain(["engineer", "sales"]);
  // Nobody else's access changed.
  assert.deepEqual(conversationsRead, ["engineer 1"]);
  assert.deepEqual(replies(), [
    ["Answer 0 for finance.", "Nothing now."],
    ["Answer 1 for finance.", "Nothing now."],
  ]);
  assert.deepEqual(canAskAgain()[1], [false, true]);

  keep(["Who?", "And why?"]);
  await own.readAgain(["finance", "engineer"]);
  assert.deepEqual(replies(), [
    ["Answer 0 for finance.", "Answer 0 for engineer."],
    ["Answer 1 for finance.", "Answer 1 for engineer."],
  ]);
  assert.deepEqual(canAskAgain()[1], [false, false]);
  // What stands behind an answer stays with it, but nobody knows it any more once the answer was gone.
  assert.deepEqual(shown.asked[1]!.replies.map((given) => typeof given === "object" && "behind" in given), [true, false]);
});

test("an answer read again finds its question, although the server has one twice and another not at all", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("Who?");
  // Not on the server.
  reply = stopped;
  await own.ask("Who?");
  // Asked once more after a change, so the server has it twice.
  reply = answered(1);
  await own.ask("And why?");
  reply = answered(2);
  await own.askAgain(0);
  await own.askAgain(1);
  keep(["Who?", "And why?", "And why?"], [0, 2]);
  await own.readAgain(["finance", "engineer"]);
  assert.deepEqual(replies().map(([first]) => first), ["Nothing now.", "Stopped.", "Nothing now."]);
});

test("an answer that the server does not have leaves none of the earlier ones as they were", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("Who?");
  await own.ask("And why?");
  keep(["Who?"], [0]);
  await own.readAgain(["finance", "engineer"]);
  assert.deepEqual(replies().map(([first]) => first), ["Nothing now.", "Answer 0 for finance."]);
});

test("a question waits for a reading that is under way, and is not asked when its conversation is over by then", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("Who?");
  let send = () => {};
  const read = () => {
    keep(["Who?"], [0]);
    const response = conversation("finance 1");
    conversation = () => new Promise((resolve) => (send = () => resolve(response)));
    return own.readAgain(["finance"]);
  };
  const reading = read();
  await new Promise((resolve) => setTimeout(resolve, 20));
  conversationsAsked();
  // The same words again: without waiting, the page could not tell the two answers apart.
  reply = answered(1);
  const asking = own.ask("Who?");
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.deepEqual([replies().at(-1), asked], [["waiting", "waiting"], []]);
  send();
  await Promise.all([reading, asking]);
  assert.deepEqual(replies().map(([first]) => first), ["Nothing now.", "Answer 1 for finance."]);

  void read();
  await new Promise((resolve) => setTimeout(resolve, 20));
  conversationsAsked();
  const left = own.ask("And why?");
  own.startAnew();
  send();
  await left;
  assert.deepEqual(asked, []);
});

test("reading again waits for a question that is under way", async () => {
  const own = start();
  let send = () => {};
  reply = (request) =>
    request.employee === "engineer" ? new Promise((resolve) => (send = () => resolve(answered(0)(request)))) : answered(0)(request);
  const asking = own.ask("Who?");
  await new Promise((resolve) => setTimeout(resolve, 20));
  keep(["Who?"], [0]);
  const reading = own.readAgain(["finance", "engineer"]);
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.deepEqual([conversationsRead, replies()], [[], [["Answer 0 for finance.", "waiting"]]]);
  send();
  await Promise.all([asking, reading]);
  assert.deepEqual(replies(), [["Nothing now.", "Nothing now."]]);
});

test("when the answers can't be read again, the page says so, and the next reading reads all of them", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("Who?");
  conversation = stopped;
  await own.readAgain(["finance"]);
  assert.equal(shown.unchecked?.message, "Stopped.");
  assert.deepEqual(replies(), [["Answer 0 for finance.", "Answer 0 for engineer."]]);
  keep(["Who?"], [0]);
  await own.readAgain(["engineer"]);
  assert.equal(shown.unchecked, null);
  assert.deepEqual(replies(), [["Nothing now.", "Nothing now."]]);
});

test("after a day the old conversation is gone, and a reading that comes after a new one began changes nothing", async () => {
  const own = start();
  reply = answered(0);
  await own.ask("Who?");
  const gone = () => Response.json({ error: "Conversation not found." }, { status: 404 });
  conversation = gone;
  await own.readAgain(["finance"]);
  assert.deepEqual([replies(), shown.unchecked], [[["Conversation not found.", "Answer 0 for engineer."]], null]);
  let send = () => {};
  conversation = () => new Promise((resolve) => (send = () => resolve(gone())));
  const late = own.readAgain(["engineer"]);
  await new Promise((resolve) => setTimeout(resolve, 20));
  own.startAnew();
  await own.ask("Something else?");
  send();
  await late;
  assert.deepEqual(replies(), [["Answer 0 for finance.", "Answer 0 for engineer."]]);
});
