import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { ApiError, type AuditEntry, type CastMember } from "../app/api";
import { type Opened, whenOpened } from "../app/columns";
import { readRecorded, RecordedLists, type RecordedNow } from "../app/recorded";
import { press } from "./press";

const CAST: CastMember[] = [
  { role: "finance", name: "Laura Bennett", title: "" },
  { role: "engineer", name: "Connor O'Brien", title: "" },
  { role: "sales", name: "Avery Johnson", title: "" },
  { role: "people", name: "Kimberly Park", title: "" },
];
const entry = (employee_name: string, action: AuditEntry["action"], document_ids: string[], outcome: AuditEntry["outcome"] = "done"): AuditEntry => ({
  at: "2026-12-28T10:00:00Z",
  request_id: "r",
  employee_id: "e",
  employee_name,
  action,
  document_ids,
  outcome,
});
const OPENED: Opened = {
  ...whenOpened({ id: "q", question: "Who?", opens_with: ["finance", "engineer"] }),
  cited: {
    email: { name: "D1", document_id: "email", title: "Intro: Priya", source: "gmail" },
    note: { name: "", document_id: "note", title: "My note: Tulip", source: "note" },
  },
};
const gave: string[] = [];
const show = (recorded: RecordedNow | ApiError | null, opened = OPENED, gaveBackTo: "sales" | null = null) => (
  <RecordedLists
    recorded={recorded}
    cast={CAST}
    opened={opened}
    gaveBackTo={gaveBackTo}
    onTryAgain={() => gave.push("try again")}
    onGiveBack={(role, documentId) => gave.push(`${documentId} to ${role}`)}
  />
);
const read = (...given: Parameters<typeof show>) =>
  renderToStaticMarkup(show(...given))
    .replace(/<time.*?<\/time> /g, "")
    .replace(/<\/(li|p|h3|button)>/g, "|")
    .replace(/<[^>]*>/g, "")
    .replaceAll("&#x27;", "'")
    .split("|")
    .filter(Boolean);

test("the audit list names the employee, the action and the document", () => {
  const entries = [
    entry("Connor O'Brien", "ask", [], "no_answer"),
    entry("Connor O'Brien", "ask", ["email", "page"]),
    entry("Laura Bennett", "remove", ["email"]),
    entry("Laura Bennett", "open", ["page"], "not_found"),
    entry("Laura Bennett", "delete", ["email"]),
    entry("Laura Bennett", "add", ["note"]),
  ];
  assert.deepEqual(read({ entries, takenAway: [] }).slice(2), [
    "Everything done, newest first",
    "Connor O'Brien",
    "Asked a question. No answer.",
    "Connor O'Brien",
    "Asked a question. Its answer used 2 documents. Done.",
    "Laura Bennett",
    "Access taken away: Email, “Intro: Priya”. Done.",
    "Laura Bennett",
    // Only its ID: this page never showed it.
    "Opened: document page. Not found.",
    "Laura Bennett",
    "Deleted for everyone: Email, “Intro: Priya”. Done.",
    "Laura Bennett",
    "Added a note: Added by you, “My note: Tulip”. Done.",
  ]);
  assert.match(renderToStaticMarkup(show({ entries, takenAway: [] })), /<time dateTime="2026-12-28T10:00:00Z">\w{3},? \d\d:\d\d<\/time>/);
});

test("what is taken away now stands first, and each can be given back", () => {
  const now: RecordedNow = {
    entries: [],
    takenAway: [
      { role: "finance", documentId: "email" },
      { role: "sales", documentId: "page" },
    ],
  };
  assert.deepEqual(read(now).slice(0, 5), [
    "Taken away now",
    "Email, “Intro: Priya”from Laura",
    "Give back",
    "document pagefrom Avery",
    "Give back",
  ]);
  assert.ok(press(show(now), "Give back"));
  // While an answer is being written for Laura.
  const busy: Opened = { ...OPENED, access: { finance: { takenAway: ["email"], press: "giving" } } };
  assert.ok(press(show(now, busy), "Give back"));
  assert.deepEqual(gave, ["email to finance"]);
  const failed: Opened = { ...OPENED, access: { sales: { takenAway: ["page"], press: { stopped: "Busy." } } } };
  assert.equal(read(now, failed, "sales")[1], "Busy.");
  // Once the last one is given back.
  assert.match(read({ entries: [], takenAway: [] }, OPENED, "sales")[1]!, /^Nothing\./);
});

test("loading, a failure and an empty list have their own words", () => {
  assert.deepEqual(read(null), ["Loading…"]);
  assert.deepEqual(read(new ApiError("Busy.", 503, true)), ["Busy.", "Try again"]);
  assert.deepEqual(read({ entries: [], takenAway: [] }), [
    "Taken away now",
    "Nothing. Nobody’s access is taken away.",
    "Everything done, newest first",
    "Nothing yet. Open a document, ask a question or take access away.",
  ]);
});

test("an employee who is in neither column is there too, when something was taken away from them", async () => {
  const asked: string[] = [];
  globalThis.fetch = async (path, init) => {
    if (path === "/api/cast") return Response.json([]);
    const role = String(path).match(/^\/api\/sign-in\/(.*)/)?.[1];
    if (role) return Response.json({ token: role });
    const employee = new Headers(init?.headers).get("Authorization")!.replace("Bearer ", "");
    asked.push(`${employee} ${path}`);
    if (path === "/api/audit-log") {
      return Response.json([entry("Avery Johnson", "remove", ["page"]), entry("Kimberly Park", "remove", ["page"], "not_found")]);
    }
    return Response.json({ count: 1, taken_away: employee === "sales" ? ["page"] : [] });
  };
  const { takenAway } = await readRecorded(CAST, ["finance", "engineer"]);
  assert.deepEqual(takenAway, [{ role: "sales", documentId: "page" }]);
  assert.deepEqual(asked.sort(), [
    "engineer /api/readable-documents",
    "finance /api/audit-log",
    "finance /api/readable-documents",
    "sales /api/readable-documents",
  ]);
});
