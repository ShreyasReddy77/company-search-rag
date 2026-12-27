import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { ApiError } from "../app/api";
import { type Conversations, startConversations } from "../app/conversations";

type Asked = { employee: string; question: string; conversation_id?: string };

let asked: Asked[] = [];
let shown: Conversations;
/** Replies to a question, and names the conversation after the employee and how many of them there were. */
let reply: (request: Asked) => Response | Promise<Response>;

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
  globalThis.fetch = async (path, init) => {
    if (path === "/api/cast") return Response.json([]);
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

test("choosing another employee starts a new conversation for both", async () => {
  const own = start();
  await own.ask("Who?");
  own.choose(["finance", "sales"]);
  assert.deepEqual(shown, { pair: ["finance", "sales"], asked: [] });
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
  assert.deepEqual(shown, { pair: ["finance", "engineer"], asked: [] });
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
