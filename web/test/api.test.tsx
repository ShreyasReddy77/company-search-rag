import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import type { ApiError, asEmployee as AsEmployee, listCast as ListCast } from "../app/api";

type Request = { path: string; token: string | null; body: string | undefined };

let requests: Request[] = [];
let reply: (request: Request) => Response | Promise<Response>;
let asEmployee: typeof AsEmployee;
let listCast: typeof ListCast;
let signIns = 0;

const json = (body: unknown, status = 200, headers?: HeadersInit) => Response.json(body, { status, headers });
const ANSWER = { question: "Q", outcome: "not_found", text: "Nothing.", citations: [] };

function usual({ path }: Request): Response {
  if (path === "/api/cast") return json([]);
  if (path.startsWith("/api/sign-in/")) return json({ token: `${path.split("/").at(-1)} ${++signIns}` });
  return path === "/api/readable-documents" ? json({ count: 3 }) : json(ANSWER);
}

beforeEach(async () => {
  requests = [];
  signIns = 0;
  reply = usual;
  globalThis.fetch = async (path, init) => {
    const request = {
      path: String(path),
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
  const both = Promise.all([asEmployee("finance").countDocuments(), asEmployee("engineer").starterAnswer("q")]);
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
  await asEmployee("finance").countDocuments();
  const asked = requests.filter(({ path }) => path === "/api/ask");
  assert.deepEqual(asked.map(({ token }) => token).sort(), ["Bearer engineer 2", "Bearer finance 1"]);
  // Who asks is only in the token.
  assert.deepEqual(asked.map(({ body }) => body), ['{"question":"Who?"}', '{"question":"Who?"}']);
  assert.equal(requests.at(-1)?.token, "Bearer finance 1");
  assert.equal(signIns, 2);
});

test("a token that is over is replaced once, also when two calls find out together", async () => {
  await asEmployee("finance").countDocuments();
  reply = (request) => (request.token === "Bearer finance 1" ? json({ error: "Sign in again." }, 401) : usual(request));
  const finance = asEmployee("finance");
  assert.deepEqual(await Promise.all([finance.countDocuments(), finance.starterAnswer("q")]), [3, ANSWER]);
  assert.equal(signIns, 2);
  reply = (request) => (request.token ? json({ error: "Sign in again." }, 401) : usual(request));
  await assert.rejects(finance.countDocuments(), { status: 401 });
  assert.equal(signIns, 3);
});

test("a call that never gets a reply ends, and can be asked again", async (context) => {
  await asEmployee("finance").countDocuments();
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

test("after a failure the next try starts again", async () => {
  reply = () => Promise.reject(new TypeError("no network"));
  await assert.rejects(asEmployee("finance").countDocuments(), { message: "The site can't be reached." });
  reply = (request) => (request.path.startsWith("/api/sign-in/") ? json({ error: "Too many." }, 429) : usual(request));
  await assert.rejects(asEmployee("finance").countDocuments(), { message: "Too many." });
  reply = usual;
  assert.equal(await asEmployee("finance").countDocuments(), 3);
});

test("no saved answer is no failure", async () => {
  reply = (request) =>
    request.path === "/api/starter-answers/q" ? json({ error: "There is no saved answer for this now." }, 404) : usual(request);
  assert.equal(await asEmployee("finance").starterAnswer("q"), null);
});

test("only a refusal in the API's own words is sure to have saved nothing", async () => {
  const mayBeSaved = async (failure: () => Response | Promise<Response>) => {
    reply = (request) => (request.path === "/api/ask" ? failure() : usual(request));
    return asEmployee("finance")
      .ask("Who?")
      .then(
        () => assert.fail("It was answered."),
        (error: ApiError) => error.mayBeSaved,
      );
  };
  assert.equal(await mayBeSaved(() => json({ error: "Stopped." }, 503, { "Retry-After": "10" })), false);
  assert.equal(await mayBeSaved(() => json({ error: "Come back tomorrow." }, 429)), false);
  assert.equal(await mayBeSaved(() => Promise.reject(new TypeError("no network"))), true);
  assert.equal(await mayBeSaved(() => new Response("<html>Gateway timeout</html>", { status: 504 })), true);
  assert.equal(await mayBeSaved(() => json({ error: "Something went wrong." }, 500)), true);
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
