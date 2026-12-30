import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import type { ApiError, asEmployee as AsEmployee, listCast as ListCast } from "../app/api";

type Request = { path: string; method: string; token: string | null; body: string | undefined };

let requests: Request[] = [];
let reply: (request: Request) => Response | Promise<Response>;
let asEmployee: typeof AsEmployee;
let listCast: typeof ListCast;
let signIns = 0;

const json = (body: unknown, status = 200, headers?: HeadersInit) => Response.json(body, { status, headers });
const READABLE = { count: 3, taken_away: ["email"] };
const ANSWER = { question: "Q", outcome: "not_found", text: "Nothing.", citations: [] };

function usual({ path }: Request): Response {
  if (path === "/api/cast") return json([]);
  if (path.startsWith("/api/sign-in/")) return json({ token: `${path.split("/").at(-1)} ${++signIns}` });
  return path === "/api/readable-documents" ? json(READABLE) : json(ANSWER);
}

beforeEach(async () => {
  requests = [];
  signIns = 0;
  reply = usual;
  globalThis.fetch = async (path, init) => {
    const request = {
      path: String(path),
      method: init?.method ?? "GET",
      token: new Headers(init?.headers).get("Authorization"),
      body: init?.body as string | undefined,
    };
    requests.push(request);
    return reply(request);
  };
  // As after a reload: no cast and no tokens yet.
  ({ asEmployee, listCast } = await import(`../app/api.ts?${Math.random()}`));
});

const settled = () => new Promise((resolve) => setTimeout(resolve, 20));

test("nothing is asked before the first reply has brought the visitor cookie", async () => {
  let send = () => {};
  reply = (request) =>
    request.path === "/api/cast"
      ? new Promise((resolve) => {
          send = () => resolve(usual(request));
        })
      : usual(request);
  const both = Promise.all([asEmployee("finance").readableDocuments(), asEmployee("engineer").starterAnswer("q")]);
  void listCast();
  await settled();
  assert.deepEqual(requests.map(({ path }) => path), ["/api/cast"]);
  send();
  await both;
  assert.equal(requests.filter(({ path }) => path === "/api/cast").length, 1);
  assert.equal(requests.length, 5);
});

test("each column asks with its own employee's token", async () => {
  await Promise.all([asEmployee("finance").ask("Who?"), asEmployee("engineer").ask("Who?")]);
  await asEmployee("finance").readableDocuments();
  const asked = requests.filter(({ path }) => path === "/api/ask");
  assert.deepEqual(asked.map(({ token }) => token).sort(), ["Bearer engineer 2", "Bearer finance 1"]);
  // Who asks is only in the token.
  assert.deepEqual(asked.map(({ body }) => body), ['{"question":"Who?"}', '{"question":"Who?"}']);
  assert.equal(requests.at(-1)?.token, "Bearer finance 1");
  assert.equal(signIns, 2);
});

test("a token that is over is replaced once, also when two calls find out together", async () => {
  await asEmployee("finance").readableDocuments();
  reply = (request) => (request.token === "Bearer finance 1" ? json({ error: "Sign in again." }, 401) : usual(request));
  const finance = asEmployee("finance");
  assert.deepEqual(await Promise.all([finance.readableDocuments(), finance.starterAnswer("q")]), [READABLE, ANSWER]);
  assert.equal(signIns, 2);
  reply = (request) => (request.token ? json({ error: "Sign in again." }, 401) : usual(request));
  await assert.rejects(finance.readableDocuments(), { status: 401 });
  assert.equal(signIns, 3);
});

test("no reading waits in the browser's cache for another employee's reading of the same address", async (context) => {
  const fetched = context.mock.method(globalThis, "fetch");
  await Promise.all([asEmployee("finance").readableDocuments(), asEmployee("engineer").readableDocuments()]);
  assert.deepEqual([...new Set(fetched.mock.calls.map((call) => call.arguments[1]?.cache))], ["no-store"]);
});

test("a call that never gets a reply ends, and can be asked again", async (context) => {
  await asEmployee("finance").readableDocuments();
  const clock = new AbortController();
  const limit = context.mock.method(AbortSignal, "timeout", () => clock.signal);
  globalThis.fetch = (_, init) =>
    new Promise((_, refuse) => init?.signal?.addEventListener("abort", () => refuse(init.signal!.reason)));
  const asked = asEmployee("finance").ask("Who?");
  await settled();
  clock.abort(new DOMException("Too long.", "TimeoutError"));
  await assert.rejects(asked, { message: "The site can't be reached.", canAskAgain: true });
  assert.deepEqual(limit.mock.calls.map((call) => call.arguments), [[40_000]]);
});

test("a slow reading is sent a second time and the first reply counts, but a question never is", async (context) => {
  const finance = asEmployee("finance");
  await finance.readableDocuments();
  requests = [];
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const ticks = () => new Promise((resolve) => setImmediate(resolve));
  // The first request of each address hangs.
  reply = (request) =>
    requests.filter(({ path }) => path === request.path).length === 1 ? new Promise(() => {}) : usual(request);
  const readings = Promise.all([finance.readableDocuments(), finance.starterAnswer("q")]);
  void finance.ask("Who?");
  await ticks();
  context.mock.timers.tick(2_999);
  await ticks();
  assert.equal(requests.length, 3);
  context.mock.timers.tick(1);
  await ticks();
  assert.equal(requests.length, 5);
  assert.deepEqual(await readings, [READABLE, ANSWER]);
  assert.equal(requests.filter(({ path }) => path === "/api/ask").length, 1);
  // One that came in time is not sent again.
  requests = [];
  reply = usual;
  await finance.readableDocuments();
  context.mock.timers.tick(3_000);
  await ticks();
  assert.equal(requests.length, 1);
});

test("when a reading was sent twice, a failure waits for the other one and a refusal does not", async (context) => {
  const finance = asEmployee("finance");
  await finance.readableDocuments();
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const ticks = () => new Promise((resolve) => setImmediate(resolve));
  const busy = () => json({ error: "The database is busy." }, 503, { "Retry-After": "10" });
  const none = () => json({ error: "There is no saved answer for this now." }, 404);
  const lost = () => Promise.reject(new TypeError("no network"));
  /** Both requests are out before the first reply. `order`: which of the two gets its reply, one after the other. */
  async function readTwice(order: number[], replies: (() => Response | Promise<Response>)[]) {
    const send: (() => void)[] = [];
    reply = () =>
      new Promise((resolve) => {
        const place = send.length;
        send.push(() => resolve(replies[place]!()));
      });
    const reading = finance.starterAnswer("q").catch((error: ApiError) => error.message);
    await ticks();
    context.mock.timers.tick(3_000);
    await ticks();
    for (const place of order) {
      send[place]!();
      await ticks();
    }
    return reading;
  }
  const answer = () => json(ANSWER);
  assert.deepEqual(await readTwice([0, 1], [busy, answer]), ANSWER);
  assert.deepEqual(await readTwice([1, 0], [answer, busy]), ANSWER);
  assert.deepEqual(await readTwice([1, 0], [answer, lost]), ANSWER);
  assert.equal(await readTwice([1, 0], [busy, busy]), "The database is busy.");
  // That nothing fits is known: the slower one, from before a change, says nothing more.
  assert.equal(await readTwice([1, 0], [answer, none]), null);
});

test("after a failure the next try starts again", async () => {
  reply = () => Promise.reject(new TypeError("no network"));
  await assert.rejects(asEmployee("finance").readableDocuments(), { message: "The site can't be reached." });
  reply = (request) => (request.path.startsWith("/api/sign-in/") ? json({ error: "Too many." }, 429) : usual(request));
  await assert.rejects(asEmployee("finance").readableDocuments(), { message: "Too many." });
  reply = usual;
  assert.deepEqual(await asEmployee("finance").readableDocuments(), READABLE);
});

test("access is taken away and given back with the employee's own token, and a reply without a body is no failure", async () => {
  reply = (request) => (request.path.endsWith("/access") ? new Response(null, { status: 204 }) : usual(request));
  await asEmployee("finance").removeAccess("an email");
  await asEmployee("finance").restoreAccess("an email");
  assert.deepEqual(
    requests.slice(-2).map(({ method, path, token }) => [method, path, token]),
    [
      ["DELETE", "/api/documents/an%20email/access", "Bearer finance 1"],
      ["PUT", "/api/documents/an%20email/access", "Bearer finance 1"],
    ],
  );
  // The server in front of the API replies with an empty page.
  reply = (request) => (request.path.endsWith("/access") ? new Response("") : usual(request));
  await assert.rejects(asEmployee("finance").removeAccess("an email"), { message: "Something went wrong.", mayBeDone: true });
});

test("a document is deleted, a conversation read and the audit log listed with the employee's own token", async () => {
  reply = (request) => (request.method === "DELETE" ? new Response(null, { status: 204 }) : usual(request));
  const finance = asEmployee("finance");
  await finance.deleteDocument("an email");
  await finance.conversation("12ab");
  await finance.auditLog();
  assert.deepEqual(
    requests.slice(-3).map(({ method, path, token }) => [method, path, token]),
    [
      ["DELETE", "/api/documents/an%20email", "Bearer finance 1"],
      ["GET", "/api/conversations/12ab", "Bearer finance 1"],
      ["GET", "/api/audit-log", "Bearer finance 1"],
    ],
  );
});

test("a note is sent once, with the token of the employee who is signed in and the readers in the body", async (context) => {
  const added = { id: "12ab", title: "My note: Tulip" };
  const finance = asEmployee("finance");
  await finance.readableDocuments();
  requests = [];
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const ticks = () => new Promise((resolve) => setImmediate(resolve));
  let send = () => {};
  reply = () => new Promise((resolve) => (send = () => resolve(json(added, 201))));
  const adding = finance.addNote("Tulip", ["engineer", "sales"]);
  await ticks();
  // A slow reading is sent again by now. A second note would count, and be there twice.
  context.mock.timers.tick(3_000);
  await ticks();
  send();
  assert.deepEqual(await adding, added);
  assert.deepEqual(requests, [
    { path: "/api/notes", method: "POST", token: "Bearer finance 1", body: '{"text":"Tulip","readers":["engineer","sales"]}' },
  ]);
});

test("no saved answer is no failure", async () => {
  reply = (request) =>
    request.path === "/api/starter-answers/q" ? json({ error: "There is no saved answer for this now." }, 404) : usual(request);
  assert.equal(await asEmployee("finance").starterAnswer("q"), null);
});

test("only a refusal in the API's own words is sure to have changed nothing", async () => {
  const mayBeDone = async (failure: () => Response | Promise<Response>) => {
    reply = (request) => (request.path === "/api/ask" ? failure() : usual(request));
    return asEmployee("finance")
      .ask("Who?")
      .then(
        () => assert.fail("It was answered."),
        (error: ApiError) => error.mayBeDone,
      );
  };
  assert.equal(await mayBeDone(() => json({ error: "Stopped." }, 503, { "Retry-After": "10" })), false);
  assert.equal(await mayBeDone(() => json({ error: "Come back tomorrow." }, 429)), false);
  assert.equal(await mayBeDone(() => Promise.reject(new TypeError("no network"))), true);
  assert.equal(await mayBeDone(() => new Response("<html>Gateway timeout</html>", { status: 504 })), true);
  assert.equal(await mayBeDone(() => json({ error: "Something went wrong." }, 500)), true);
});

test("ask again is offered only when it can help", async () => {
  const canAskAgain = async (failure: () => Response | Promise<Response>) => {
    reply = (request) => (request.path === "/api/ask" ? failure() : usual(request));
    return asEmployee("finance")
      .ask("Who?")
      .then(
        () => assert.fail("It was answered."),
        (error: ApiError) => error.canAskAgain,
      );
  };
  const refused = (headers?: HeadersInit) => () => json({ error: "No." }, 503, headers);
  assert.equal(await canAskAgain(refused({ "Retry-After": "10" })), true);
  // A cap: until midnight.
  assert.equal(await canAskAgain(refused({ "Retry-After": "40000" })), false);
  // The pot is empty.
  assert.equal(await canAskAgain(refused()), false);
  assert.equal(await canAskAgain(() => Promise.reject(new TypeError("no network"))), true);
  assert.equal(await canAskAgain(() => new Response("<html>Bad gateway</html>", { status: 502 })), true);
  // The API's reply to an error of its own.
  assert.equal(await canAskAgain(() => json({ error: "Something went wrong." }, 500)), true);
  // Too many requests from one network: at most 10 minutes.
  assert.equal(await canAskAgain(() => json({ error: "Too many requests from your network. Try again in 10 minutes." }, 429, { "Retry-After": "600" })), true);
});
