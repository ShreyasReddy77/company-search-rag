import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { type Columns, startColumns } from "../app/columns";

type Request = { path: string; employee: string };

let requests: string[] = [];
let shown: Columns = {};
let reply: (request: Request) => Response | Promise<Response>;

const answer = (text: string) => Response.json({ question: "Who?", outcome: "answered", text, citations: [] });
const usual = ({ path, employee }: Request) =>
  path === "/api/readable-documents" ? Response.json({ count: 3 }) : answer(`Saved for ${employee}.`);

beforeEach(() => {
  requests = [];
  shown = {};
  reply = usual;
  globalThis.fetch = async (path, init) => {
    if (path === "/api/cast") return Response.json([]);
    const signIn = String(path).match(/^\/api\/sign-in\/(.*)/)?.[1];
    if (signIn) return Response.json({ token: signIn });
    const request = { path: String(path), employee: new Headers(init?.headers).get("Authorization")!.replace("Bearer ", "") };
    requests.push(`${request.employee} ${request.path.replace("/api/", "")}`);
    return reply(request);
  };
});

const start = () => startColumns({ id: "q", question: "Who?" }, (now) => (shown = now));
const settled = () => new Promise((resolve) => setTimeout(resolve, 20));
/** From now on the replies wait until they are sent. */
function hold() {
  const sends: (() => void)[] = [];
  reply = (request) => new Promise((resolve) => sends.push(() => resolve(usual(request))));
  return () => sends.splice(0).forEach((send) => send());
}

test("another choice while the page loads loads only the employee who is new", async () => {
  const columns = start();
  const send = hold();
  columns.show(["finance", "engineer"]);
  await settled();
  requests = [];
  columns.show(["finance", "sales"]);
  await settled();
  assert.deepEqual(requests, ["sales readable-documents", "sales starter-answers/q"]);
  send();
  await settled();
  assert.deepEqual(Object.values(shown).map(({ state }) => state), ["ready", "ready", "ready"]);
  // Choosing someone again asks nothing.
  requests = [];
  columns.show(["engineer", "finance"]);
  assert.deepEqual(requests, []);
});

test("a late reply does not replace the answer that was asked live", async () => {
  const columns = start();
  const sendFirst = hold();
  columns.show(["finance", "engineer"]);
  await settled();
  const sendLate = hold();
  columns.show(["finance", "sales"]);
  await settled();
  sendFirst();
  await settled();
  reply = () => answer("Live.");
  await columns.askLive("finance");
  sendLate();
  await settled();
  const { finance } = shown;
  assert.equal(finance?.state === "ready" && finance.answer?.text, "Live.");
});

test("after a failure one can try again", async () => {
  const columns = start();
  reply = () => Response.json({ error: "Busy." }, { status: 503 });
  columns.show(["finance", "engineer"]);
  await settled();
  assert.deepEqual(shown.finance, { state: "failed", message: "Busy." });
  reply = usual;
  columns.tryAgain(["finance", "engineer"]);
  assert.deepEqual(shown.finance, { state: "loading" });
  await settled();
  // What failed for the one, as the cast does, mostly failed for the other too.
  assert.deepEqual([shown.finance?.state, shown.engineer?.state], ["ready", "ready"]);
});

test("trying again leaves the other column alone when it is loaded", async () => {
  const columns = start();
  reply = (request) =>
    request.employee === "finance" ? Response.json({ error: "Busy." }, { status: 503 }) : usual(request);
  columns.show(["finance", "engineer"]);
  await settled();
  requests = [];
  columns.tryAgain(["finance", "engineer"]);
  await settled();
  assert.deepEqual(requests, ["finance readable-documents", "finance starter-answers/q"]);
});
