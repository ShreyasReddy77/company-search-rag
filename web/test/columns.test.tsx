import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import type { MemberRole } from "../app/api";
import { accessOf, isBusy, type Opened, startColumns, whenOpened } from "../app/columns";
import { TakeAway } from "../app/take-away";
import { press } from "./press";

type Request = { method: string; path: string; employee: string };

const RECRUITER = { id: "recruiter", question: "Who called?", opens_with: ["finance", "engineer"] as [MemberRole, MemberRole] };
const COMPARISON = { id: "comparison", question: "What does it compare?", opens_with: ["sales", "finance"] as [MemberRole, MemberRole] };

let requests: string[] = [];
let shown: Opened;
let reply: (request: Request) => Response | Promise<Response>;
/** What the visitor's sandbox holds: employee and document. */
let takenAway: string[] = [];
let deleted: string[] = [];

const BUSY = "The database is busy. Please try again.";
const busy = () => Response.json({ error: BUSY }, { status: 503, headers: { "Retry-After": "10" } });
const noSavedAnswer = () => Response.json({ error: "There is no saved answer for this now." }, { status: 404 });
const notFound = () => Response.json({ error: "Document not found." }, { status: 404 });
const answer = (text: string, cited: string[], extra: object) =>
  Response.json({
    question: "Who?",
    outcome: cited.length > 0 ? "answered" : "not_found",
    text,
    citations: cited.map((id, place) => ({ name: `D${place + 1}`, document_id: id, title: `About ${id}`, source: "gmail" })),
    ...extra,
  });

/** As the API: every first answer cites an email and a page, and one more is saved for who can't read the email any more. */
function usual({ method, path, employee }: Request): Response {
  const taken = takenAway.filter((one) => one.startsWith(`${employee} `)).map((one) => one.split(" ")[1]!);
  const [, documentId] = path.match(/^documents\/(.*)\/access$/) ?? [];
  if (documentId) {
    const change = `${employee} ${documentId}`;
    if (method === "DELETE" && takenAway.includes(change)) return Response.json({ error: "Document not found." }, { status: 404 });
    takenAway = takenAway.filter((one) => one !== change);
    if (deleted.includes(documentId)) return Response.json({ error: "Document not found." }, { status: 404 });
    if (method === "DELETE") takenAway.push(change);
    return new Response(null, { status: 204 });
  }
  if (method === "DELETE") {
    deleted.push(path.replace("documents/", ""));
    return new Response(null, { status: 204 });
  }
  const gone = [...new Set([...taken, ...deleted])];
  if (path === "readable-documents") {
    return Response.json({ count: 10 - gone.length, taken_away: taken.filter((one) => !deleted.includes(one)) });
  }
  if (path === "ask") return answer(`Live for ${employee}.`, ["report"], { conversation_id: "one" });
  if (gone.length === 0) return answer(`${path.split("/")[1]} for ${employee}.`, ["email", "page"], { after_removal: false });
  return gone.join() === "email" ? answer("Not found.", [], { after_removal: true }) : noSavedAnswer();
}

beforeEach(() => {
  requests = [];
  takenAway = [];
  deleted = [];
  reply = usual;
  globalThis.fetch = async (path, init) => {
    if (path === "/api/cast") return Response.json([]);
    const signIn = String(path).match(/^\/api\/sign-in\/(.*)/)?.[1];
    if (signIn) return Response.json({ token: signIn });
    const request = {
      method: init?.method ?? "GET",
      path: String(path).replace("/api/", ""),
      employee: new Headers(init?.headers).get("Authorization")!.replace("Bearer ", ""),
    };
    requests.push(`${request.employee} ${request.method === "GET" ? "" : `${request.method} `}${request.path}`);
    return reply(request);
  };
});

function start() {
  shown = whenOpened(RECRUITER);
  return startColumns(
    RECRUITER,
    (now) => (shown = now),
    (roles) => requests.push(`(access changed: ${roles.join()})`),
  );
}
async function startLoaded() {
  const columns = start();
  columns.show(RECRUITER.opens_with);
  await settled();
  requests = [];
  return columns;
}
const settled = () => new Promise((resolve) => setTimeout(resolve, 20));
/** From now on the replies that match wait until they are sent. The server has done its part before that. */
function hold(which: (request: Request) => boolean = () => true) {
  const sends: (() => void)[] = [];
  reply = (request) => {
    const answered = usual(request);
    return which(request) ? new Promise((resolve) => sends.push(() => resolve(answered))) : answered;
  };
  return () => sends.splice(0).forEach((send) => send());
}
const isChange = ({ path }: Request) => path.endsWith("/access");
/** The answer in a column, or the words that stand in its place. */
function textOf(role: MemberRole): string | null {
  const column = shown.columns[role];
  if (column?.state === "failed") return `failed: ${column.message}`;
  if (column?.state !== "ready") return column?.state ?? null;
  if (column.asking !== "no") return column.asking === "waiting" ? "asking live" : `not answered: ${column.asking.message}`;
  return column.answer?.text ?? "no saved answer";
}

/** How many documents the page says this employee may read. */
function documentsOf(role: MemberRole): number | null {
  const column = shown.columns[role];
  return column?.state === "ready" ? column.documents : null;
}

test("another choice while the page loads loads only the employee who is new", async () => {
  const columns = start();
  const send = hold();
  columns.show(["finance", "engineer"]);
  await settled();
  requests = [];
  columns.show(["finance", "sales"]);
  await settled();
  assert.deepEqual(requests, ["sales readable-documents", "sales starter-answers/recruiter"]);
  send();
  await settled();
  assert.deepEqual(Object.values(shown.columns).map(({ state }) => state), ["ready", "ready", "ready"]);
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
  reply = usual;
  await columns.askLive("finance");
  sendLate();
  await settled();
  assert.equal(textOf("finance"), "Live for finance.");
});

test("after a failure one can try again", async () => {
  const columns = start();
  reply = busy;
  columns.show(["finance", "engineer"]);
  await settled();
  assert.deepEqual(shown.columns.finance, { state: "failed", message: BUSY });
  reply = usual;
  columns.tryAgain(["finance", "engineer"]);
  assert.deepEqual(shown.columns.finance, { state: "loading" });
  await settled();
  // What failed for the one, as the cast does, mostly failed for the other too.
  assert.deepEqual([shown.columns.finance?.state, shown.columns.engineer?.state], ["ready", "ready"]);
});

test("trying again leaves the other column alone when it is loaded", async () => {
  const columns = start();
  reply = (request) => (request.employee === "finance" ? busy() : usual(request));
  columns.show(["finance", "engineer"]);
  await settled();
  requests = [];
  columns.tryAgain(["finance", "engineer"]);
  await settled();
  assert.deepEqual(requests, ["finance readable-documents", "finance starter-answers/recruiter"]);
});

test("the button takes the first cited document away and asks again by itself", async () => {
  const columns = await startLoaded();
  const pressed: Promise<void>[] = [];
  const button = () => (
    <TakeAway
      cast={[{ role: "finance", name: "Laura Bennett", title: "" }]}
      pair={["finance", "engineer"]}
      opened={shown}
      onTakeAway={(role) => pressed.push(columns.takeAway(role))}
      onGiveBack={(role) => pressed.push(columns.giveBack(role))}
    />
  );
  assert.ok(press(button(), "Take away Laura’s access"));
  assert.ok(press(button(), "Asking again…"));
  await Promise.all(pressed);
  assert.deepEqual(requests, [
    "finance DELETE documents/email/access",
    "(access changed: finance)",
    "finance readable-documents",
    "finance starter-answers/recruiter",
  ]);
  assert.equal(textOf("finance"), "Not found.");
  assert.ok(press(button(), "Give Laura access back"));
  await Promise.all(pressed);
  assert.equal(textOf("finance"), "recruiter for finance.");
});

test("taking access away on a starter question never asks a model", async () => {
  const columns = await startLoaded();
  await columns.takeAway("finance");
  assert.ok(requests.length > 0 && !requests.some((one) => one.endsWith(" ask")));
  assert.deepEqual([textOf("finance"), textOf("engineer")], ["Not found.", "recruiter for engineer."]);
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["email"], press: "none" });
});

test("the old answer stays until the new one is there", async () => {
  const columns = await startLoaded();
  let send = hold(isChange);
  const pressed = columns.takeAway("finance");
  await settled();
  assert.deepEqual([textOf("finance"), accessOf(shown, "finance").press], ["recruiter for finance.", "taking"]);
  const sendChange = send;
  send = hold();
  sendChange();
  await settled();
  assert.deepEqual([textOf("finance"), accessOf(shown, "finance").press], ["recruiter for finance.", "taken"]);
  send();
  await pressed;
  assert.equal(textOf("finance"), "Not found.");
});

test("without a saved answer the button asks live", async () => {
  takenAway = ["finance page"];
  const columns = start();
  columns.show(["finance", "engineer"]);
  await settled();
  // Opening the page never does it.
  assert.equal(textOf("finance"), "no saved answer");
  await columns.askLive("finance");
  requests = [];
  const send = hold(({ path }) => path === "ask");
  const pressed = columns.takeAway("finance");
  await settled();
  assert.deepEqual([textOf("finance"), accessOf(shown, "finance").press], ["asking live", "taken"]);
  send();
  await pressed;
  assert.deepEqual([textOf("finance"), accessOf(shown, "finance").press], ["Live for finance.", "none"]);
});

test("giving access back restores all that was taken from this employee", async () => {
  takenAway = ["finance email", "finance page", "engineer email"];
  const columns = await startLoaded();
  await columns.giveBack("finance");
  assert.deepEqual(takenAway, ["engineer email"]);
  assert.equal(textOf("finance"), "recruiter for finance.");
  assert.ok(!requests.includes("finance POST ask"));
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: [], press: "none" });
});

test("pressed twice, it is taken away once", async () => {
  const columns = await startLoaded();
  await Promise.all([columns.takeAway("finance"), columns.takeAway("finance"), columns.giveBack("finance")]);
  assert.deepEqual(requests.filter((one) => one.includes("documents/")), ["finance DELETE documents/email/access"]);
});

test("what another tab took away already is what was wanted", async () => {
  const columns = await startLoaded();
  takenAway = ["finance email"];
  await columns.takeAway("finance");
  assert.equal(textOf("finance"), "Not found.");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["email"], press: "none" });
});

test("what another tab deleted can't be given back or taken away, and the page says that it was deleted", async () => {
  takenAway = ["finance email"];
  const columns = await startLoaded();
  deleted = ["email"];
  await columns.giveBack("finance");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: [], press: "deleted" });
  // Deleted for everyone, and then taken from this employee.
  [takenAway, deleted] = [[], []];
  const again = await startLoaded();
  deleted = ["email"];
  reply = (request) => (isChange(request) ? notFound() : usual(request));
  await again.takeAway("finance");
  assert.equal(textOf("finance"), "Not found.");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: [], press: "deleted" });
  // It is no press that is under way.
  assert.equal(isBusy(shown, "finance"), false);
  [reply, deleted] = [usual, []];
  await again.changeOne("finance", "email", false);
  // Nobody knows that when nothing can be read.
  deleted = ["email"];
  reply = (request) => (isChange(request) ? usual(request) : busy());
  await again.takeAway("finance");
  assert.equal(textOf("finance"), `failed: ${BUSY}`);
});

test("when the reply to the removal is lost, the page shows what is true", async () => {
  const columns = await startLoaded();
  const lost = () => Promise.reject(new TypeError("no network"));
  reply = (request) => {
    const answered = usual(request);
    return isChange(request) ? lost() : answered;
  };
  await columns.takeAway("finance");
  assert.equal(textOf("finance"), "Not found.");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["email"], press: "none" });
  // This time the request itself was lost.
  takenAway = [];
  reply = (request) => (isChange(request) ? lost() : usual(request));
  const again = await startLoaded();
  await again.takeAway("finance");
  assert.equal(textOf("finance"), "recruiter for finance.");
  const stopped = "The site can't be reached. Nothing has changed.";
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: [], press: { stopped } });
  // And this time nobody knows.
  reply = lost;
  await again.takeAway("finance");
  assert.equal(textOf("finance"), "recruiter for finance.");
  assert.deepEqual(accessOf(shown, "finance").press, { stopped: "The site can't be reached." });
});

test("a removal that failed changes nothing and says so, and the next press starts again", async () => {
  const columns = await startLoaded();
  reply = busy;
  await columns.takeAway("finance");
  assert.equal(textOf("finance"), "recruiter for finance.");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: [], press: { stopped: `${BUSY} Nothing has changed.` } });
  reply = usual;
  await columns.takeAway("finance");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["email"], press: "none" });
});

test("when only one of two could be given back, the page knows which one is still gone", async () => {
  takenAway = ["finance email", "finance page"];
  const columns = await startLoaded();
  reply = (request) => (request.path === "documents/page/access" ? busy() : usual(request));
  await columns.giveBack("finance");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["page"], press: { stopped: BUSY } });
  // Nobody pays for an answer that the next press replaces.
  assert.ok(!requests.includes("finance POST ask"));
});

test("removed but not answered, it can still be given back, and trying again only loads", async () => {
  const columns = await startLoaded();
  reply = (request) => (isChange(request) ? usual(request) : busy());
  await columns.takeAway("finance");
  assert.equal(textOf("finance"), `failed: ${BUSY}`);
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["email"], press: "none" });
  reply = usual;
  requests = [];
  columns.tryAgain(["finance", "engineer"]);
  await settled();
  assert.deepEqual(requests, ["finance readable-documents", "finance starter-answers/recruiter"]);
  assert.equal(textOf("finance"), "Not found.");
});

test("giving back waits for an answer that is being written", async () => {
  takenAway = ["finance page"];
  const columns = await startLoaded();
  const send = hold(({ path }) => path === "ask");
  const asked = columns.askLive("finance");
  await settled();
  await columns.giveBack("finance");
  assert.deepEqual(requests, ["finance POST ask"]);
  send();
  await asked;
  await columns.giveBack("finance");
  assert.equal(textOf("finance"), "recruiter for finance.");
});

test("another starter question opens with its own two employees", async () => {
  const columns = await startLoaded();
  columns.open(COMPARISON);
  assert.equal(shown.starter.question, "What does it compare?");
  assert.deepEqual(Object.keys(shown.columns), ["sales", "finance"]);
  await settled();
  assert.deepEqual([textOf("sales"), textOf("finance")], ["comparison for sales.", "comparison for finance."]);
});

test("a late reply to a question that was left does not get into the one that is open", async () => {
  const columns = start();
  const sendOld = hold();
  columns.show(["finance", "engineer"]);
  await settled();
  columns.open(COMPARISON);
  await settled();
  // The same question again is another opening of it.
  reply = usual;
  columns.open(RECRUITER);
  await settled();
  await columns.askLive("finance");
  sendOld();
  await settled();
  assert.deepEqual([textOf("finance"), textOf("engineer")], ["Live for finance.", "recruiter for engineer."]);
  assert.deepEqual(Object.keys(shown.columns), ["finance", "engineer"]);

  const sendLive = hold(({ path }) => path === "ask");
  const asked = columns.askLive("engineer");
  await settled();
  columns.open(COMPARISON);
  await settled();
  sendLive();
  await asked;
  assert.deepEqual(Object.keys(shown.columns), ["sales", "finance"]);
});

test("a late answer to a press on a question that was left does not end the press on this one", async () => {
  takenAway = ["finance page"];
  const columns = await startLoaded();
  await columns.askLive("finance");
  // No saved answer fits without both, so this press asks live.
  const sendFirst = hold(({ path }) => path === "ask");
  const first = columns.takeAway("finance");
  await settled();
  columns.open(COMPARISON);
  await settled();
  const sendSecond = hold(isChange);
  const second = columns.giveBack("finance");
  await settled();
  sendFirst();
  await first;
  assert.equal(accessOf(shown, "finance").press, "giving");
  sendSecond();
  await second;
});

test("a question that is opened during a removal is read after it", async () => {
  const columns = await startLoaded();
  // This one reaches the server late.
  let arrive = () => {};
  reply = (request) =>
    isChange(request) ? new Promise((resolve) => (arrive = () => resolve(usual(request)))) : usual(request);
  const pressed = columns.takeAway("finance");
  await settled();
  columns.open(COMPARISON);
  await settled();
  assert.deepEqual([textOf("sales"), textOf("finance")], ["comparison for sales.", "loading"]);
  arrive();
  await pressed;
  await settled();
  assert.equal(textOf("finance"), "Not found.");
  assert.deepEqual(accessOf(shown, "finance"), { takenAway: ["email"], press: "none" });
  // And the button works for this question.
  reply = usual;
  await columns.giveBack("finance");
  assert.equal(textOf("finance"), "comparison for finance.");
});

test("a second removal on another question is read after the first one, too", async () => {
  const columns = await startLoaded();
  const arrivals: (() => void)[] = [];
  reply = (request) =>
    isChange(request) ? new Promise((resolve) => arrivals.push(() => resolve(usual(request)))) : usual(request);
  const first = columns.changeOne("finance", "email", true);
  await settled();
  columns.open(COMPARISON);
  const second = columns.changeOne("finance", "page", true);
  await settled();
  arrivals[1]!();
  await settled();
  arrivals[0]!();
  await Promise.all([first, second]);
  await settled();
  assert.deepEqual([textOf("finance"), accessOf(shown, "finance").takenAway], ["no saved answer", ["page", "email"]]);
});

test("a document that is taken away where it is opened never asks a model by itself, also when no saved answer fits", async () => {
  const columns = await startLoaded();
  columns.remember({ name: "D2", document_id: "page", title: "Weekly status", source: "confluence" });
  await columns.changeOne("finance", "page", true);
  assert.deepEqual(requests, [
    "finance DELETE documents/page/access",
    "(access changed: finance)",
    "finance readable-documents",
    "finance starter-answers/recruiter",
  ]);
  assert.equal(textOf("finance"), "no saved answer");
  assert.deepEqual([accessOf(shown, "finance").takenAway, shown.cited.page?.title], [["page"], "Weekly status"]);
  await columns.changeOne("finance", "page", false);
  assert.equal(textOf("finance"), "recruiter for finance.");
  // Also for an employee who is in neither column, from the list of what was recorded.
  takenAway = ["sales email"];
  await columns.changeOne("sales", "email", false);
  assert.deepEqual(takenAway, []);
});

test("a reading that is older than a change does not bring back what is gone", async () => {
  for (const change of ["take", "delete"]) {
    [takenAway, deleted] = [[], []];
    const columns = start();
    const sendOld = hold(({ employee, path }) => employee === "engineer" && path.startsWith("starter-answers"));
    columns.show(["finance", "engineer"]);
    await settled();
    assert.deepEqual([textOf("finance"), textOf("engineer")], ["recruiter for finance.", "loading"]);
    reply = usual;
    await (change === "take" ? columns.changeOne("engineer", "email", true) : columns.deleteForAll("finance", "email"));
    sendOld();
    await settled();
    assert.equal(textOf("engineer"), "Not found.");
    const column = shown.columns.engineer;
    assert.equal(column?.state === "ready" && column.documents, 9);
    assert.deepEqual(accessOf(shown, "engineer").takenAway, change === "take" ? ["email"] : []);
  }
});

test("when a change and the reading after it fail while a column loads, one can try again", async () => {
  const columns = start();
  const sendOld = hold(({ employee }) => employee === "engineer");
  columns.show(["finance", "engineer"]);
  await settled();
  reply = busy;
  await columns.changeOne("engineer", "email", true);
  sendOld();
  await settled();
  assert.equal(textOf("engineer"), `failed: ${BUSY}`);
  assert.deepEqual(accessOf(shown, "engineer"), { takenAway: [], press: { stopped: `${BUSY} Nothing has changed.` } });
  reply = usual;
  columns.tryAgain(["finance", "engineer"]);
  await settled();
  assert.equal(textOf("engineer"), "recruiter for engineer.");
});

test("an employee who is chosen during a deletion is read after it", async () => {
  const columns = await startLoaded();
  // This one reaches the server late.
  let arrive = () => {};
  reply = (request) =>
    request.method === "DELETE" ? new Promise((resolve) => (arrive = () => resolve(usual(request)))) : usual(request);
  const pressed = columns.deleteForAll("finance", "email");
  await settled();
  columns.show(["finance", "sales"]);
  await settled();
  assert.equal(textOf("sales"), "loading");
  arrive();
  await pressed;
  await settled();
  assert.deepEqual([textOf("finance"), textOf("sales")], ["Not found.", "Not found."]);
});

test("an employee who is chosen during two deletions is read after both", async () => {
  const columns = await startLoaded();
  // The first deletion reaches the server only when it is sent on, after the reply to the second one.
  let arrive = () => {};
  reply = (request) =>
    request.path === "documents/email" ? new Promise((resolve) => (arrive = () => resolve(usual(request)))) : usual(request);
  const pressed = [columns.deleteForAll("finance", "email"), columns.deleteForAll("finance", "report")];
  columns.show(["sales", "engineer"]);
  await settled();
  arrive();
  await Promise.all(pressed);
  await settled();
  const column = shown.columns.sales;
  assert.equal(column?.state === "ready" && column.documents, 8);
});

test("a deletion counts for an employee in neither column whose access is just being given back", async () => {
  takenAway = ["sales email"];
  const columns = await startLoaded();
  const sendOld = hold(({ employee, path }) => employee === "sales" && path.startsWith("starter-answers"));
  const givenBack = columns.changeOne("sales", "email", false);
  await settled();
  reply = usual;
  await columns.deleteForAll("finance", "email");
  sendOld();
  await givenBack;
  columns.show(["sales", "engineer"]);
  await settled();
  assert.deepEqual([textOf("sales"), accessOf(shown, "sales").press], ["Not found.", "none"]);
});

test("that a document was deleted already is said until the visitor does something else", async () => {
  for (const next of ["change", "delete", "choose"]) {
    [takenAway, deleted, reply] = [[], [], usual];
    const columns = await startLoaded();
    deleted = ["email"];
    reply = (request) => (isChange(request) && request.employee === "finance" ? notFound() : usual(request));
    await columns.takeAway("finance");
    assert.equal(accessOf(shown, "finance").press, "deleted");
    if (next === "change") await columns.changeOne("engineer", "page", true);
    else if (next === "delete") await columns.deleteForAll("engineer", "page");
    else columns.show(["sales", "engineer"]);
    assert.equal(accessOf(shown, "finance").press, "none", next);
  }
});

test("an employee who is chosen while their access is given back can be changed again", async () => {
  takenAway = ["sales email"];
  const columns = await startLoaded();
  const send = hold(({ employee }) => employee === "sales");
  const givenBack = columns.changeOne("sales", "email", false);
  await settled();
  send();
  await settled();
  columns.show(["sales", "engineer"]);
  await settled();
  reply = usual;
  send();
  await givenBack;
  await settled();
  assert.deepEqual([textOf("sales"), accessOf(shown, "sales")], ["recruiter for sales.", { takenAway: [], press: "none" }]);
});

test("a deletion counts for both columns, and nobody can give it back", async () => {
  takenAway = ["finance email"];
  const columns = await startLoaded();
  const pressed = columns.deleteForAll("engineer", "email");
  await settled();
  await pressed;
  assert.deepEqual(requests.slice(0, 2), ["engineer DELETE documents/email", "(access changed: finance,engineer)"]);
  assert.deepEqual([textOf("finance"), textOf("engineer")], ["Not found.", "Not found."]);
  assert.deepEqual(accessOf(shown, "finance").takenAway, []);
});

test("deleting what another tab deleted already is what was wanted, but not what it only took away", async () => {
  const columns = await startLoaded();
  deleted = ["email"];
  reply = (request) => (request.method === "DELETE" ? notFound() : usual(request));
  await columns.deleteForAll("finance", "email");
  assert.deepEqual([textOf("finance"), textOf("engineer")], ["Not found.", "Not found."]);
  [takenAway, deleted] = [["finance email"], []];
  await assert.rejects(columns.deleteForAll("finance", "email"), { message: "Document not found." });
  assert.deepEqual([accessOf(shown, "finance").takenAway, textOf("engineer")], [["email"], "recruiter for engineer."]);
});

test("a deletion that failed says why, and the columns show what is true", async () => {
  const columns = await startLoaded();
  reply = (request) => (request.method === "DELETE" ? busy() : usual(request));
  await assert.rejects(columns.deleteForAll("finance", "email"), { message: BUSY });
  assert.equal(textOf("finance"), "recruiter for finance.");
  // Only the reply was lost.
  reply = (request) => {
    const answered = usual(request);
    return request.method === "DELETE" ? Promise.reject(new TypeError("no network")) : answered;
  };
  await assert.rejects(columns.deleteForAll("finance", "email"), { mayBeDone: true });
  assert.equal(textOf("finance"), "Not found.");
});

test("a note is one document more for each of its readers who is loaded, and nothing is read again", async () => {
  const columns = await startLoaded();
  await columns.askLive("finance");
  requests = [];
  columns.addDocument(["finance", "sales"]);
  assert.deepEqual([documentsOf("finance"), documentsOf("engineer"), documentsOf("sales")], [11, 10, null]);
  assert.equal(textOf("finance"), "Live for finance.");
  await settled();
  assert.deepEqual(requests, []);
});

test("a note that is added while an answer is being written still counts after it", async () => {
  const columns = await startLoaded();
  const send = hold(({ path }) => path === "ask");
  const asked = columns.askLive("finance");
  await settled();
  columns.addDocument(["finance"]);
  send();
  await asked;
  assert.deepEqual([textOf("finance"), documentsOf("finance")], ["Live for finance.", 11]);
});
