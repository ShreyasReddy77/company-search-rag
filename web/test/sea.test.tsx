import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { type Sea, startSea } from "../app/sea";

/** Does nothing: any property is a function that gives another one of these. */
const nothing: object = new Proxy(() => {}, { get: (_, name) => (name === Symbol.toPrimitive ? () => 0 : nothing), apply: () => nothing });

// As the WebGL specification and that of KHR_parallel_shader_compile have it. Any question about a program that is still being made,
// other than whether it is done, holds the page until it is.
let programs: "in the making" | "made" | "refused";
let holds: Set<string>;
let pictures = 0;
/** How often the loops of the noise run, which the program is only told while it draws. */
let noiseLoops = 0;
let scrolls = 0;
/** A new width empties a canvas, as the HTML specification has it. */
let isEmpty = true;
let width = 0;
const canvas = () =>
  Object.defineProperty(element(), "width", { get: () => width, set: (value) => ((width = value), (isEmpty = true)) });
const graphics = new Proxy(
  {
    LINK_STATUS: "LINK_STATUS",
    getExtension: (name: string) => (name === "KHR_parallel_shader_compile" ? { COMPLETION_STATUS_KHR: "done" } : null),
    getProgramParameter(_: object, asked: string) {
      if (asked === "done") return programs !== "in the making";
      ask("getProgramParameter");
      return programs === "made";
    },
    getAttribLocation: () => (ask("getAttribLocation"), 0),
    getUniformLocation: () => (ask("getUniformLocation"), nothing),
    uniform1i: (_: object, times: number) => (noiseLoops = times),
    drawArrays: () => (ask("drawArrays"), (isEmpty = false), pictures++),
  } as Record<string, unknown>,
  { get: (known, name) => known[String(name)] ?? nothing },
);
const ask = (question: string) => programs === "in the making" && holds.add(question);

const HEIGHT = 900;
// As in globals.css: with the water there is more to scroll after the question.
const DIVE_LONGER = 540;
// With long answers the lights make the question's part of the page higher than the screen.
const LIGHTS_LONGER = 90;
let deep: ReturnType<typeof element>;
let said: string[] = [];
let sea: Sea | null;
/** What the page asked to be called for its next picture. */
let next: ((now: number) => void) | null;
let now = 0;
let fontIsThere = () => {};
let listeners: Record<string, () => void> = {};
/** How the browser came to this page. */
let opened: "navigate" | "reload";

const element = (more: object = {}) => ({
  clientWidth: 1440,
  clientHeight: HEIGHT,
  textContent: "Waterline",
  style: { opacity: "", pointerEvents: "" },
  addEventListener: (name: string, listener: () => void) => (listeners[name] = listener),
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }),
  getContext: (kind: string) => (kind === "webgl2" ? graphics : nothing),
  ...more,
});

beforeEach(() => {
  programs = "made";
  holds = new Set();
  said = [];
  next = null;
  now = 0;
  scrolls = 0;
  listeners = {};
  opened = "navigate";
  Object.assign(performance, { getEntriesByType: () => [{ type: opened }] });
  Object.assign(globalThis, {
    devicePixelRatio: 1,
    scrollY: 0,
    scrollBy: ({ top }: { top: number }) => ((globalThis.scrollY += top), (scrolls += 1)),
    location: { hash: "" },
    // As the DOM specification has `once`.
    addEventListener: (name: string, listener: () => void, { once = false } = {}) =>
      (listeners[name] = once ? () => (delete listeners[name], listener()) : listener),
    getComputedStyle: () => ({ fontFamily: "serif", fontSize: "200px" }),
    requestAnimationFrame: (draw: (now: number) => void) => ((next = draw), 1),
    cancelAnimationFrame: () => (next = null),
    ResizeObserver: class {
      observe() {}
      disconnect() {}
    },
    document: {
      hidden: false,
      addEventListener() {},
      createElement: () => element(),
      fonts: { load: () => new Promise<void>((resolve) => (fontIsThere = resolve)) },
    },
  });
});

function start({ noMotion = false, hasLongAnswers = false } = {}) {
  const withWater = (more: number) => (said.at(-1) === "ready" ? more : 0);
  const lights = () => withWater(noMotion || hasLongAnswers ? LIGHTS_LONGER : 0);
  const dive = () => withWater(noMotion ? 0 : DIVE_LONGER);
  // The question stays at the top of the screen for as long as there is a dive under it. Still pictures have none.
  const top = () => Math.max(noMotion ? -Infinity : Math.min(0, HEIGHT - scrollY + dive()), HEIGHT - scrollY);
  const bottom = () => HEIGHT - scrollY + HEIGHT + lights() + dive();
  deep = element({
    getBoundingClientRect: () => ({ left: 0, top: top(), width: 100, height: HEIGHT, bottom: top() + HEIGHT + lights() }),
    parentElement: { getBoundingClientRect: () => ({ bottom: bottom() }) },
  });
  const parts = { canvas: canvas(), picture: element(), word: element(), deep, question: element(), link: element(), lamps: [element(), element()] };
  sea = startSea({
    ...(parts as unknown as Parameters<typeof startSea>[0]),
    noMotion,
    onReady: () => said.push("ready"),
    onLost: () => said.push("lost"),
  });
}

const settled = () => new Promise((resolve) => setTimeout(resolve, 5));

/** The browser draws for as long as the page asks for pictures, at most 10 seconds of them. */
async function watch() {
  for (let picture = 0; next && picture < 600; picture++) {
    const draw = next;
    next = null;
    draw((now += 16));
    await null;
  }
  await settled();
}

function scrollTo(top: number) {
  Object.assign(globalThis, { scrollY: top });
  listeners.scroll?.();
}

const CLOUDS: Parameters<Sea["show"]>[0] = [
  { documents: 3, holdsAnswer: true },
  { documents: 2, holdsAnswer: false },
];

test("the question can be read after the dive, also when the font comes later than the employees", async () => {
  start();
  sea!.show(CLOUDS);
  await watch();
  fontIsThere();
  await settled();
  assert.deepEqual(said, ["ready"]);
  scrollTo(2 * HEIGHT);
  await watch();
  assert.equal(deep.style.opacity, "1");
});

test("when the graphics are taken away, the question stays on the plain page", async () => {
  start();
  fontIsThere();
  await settled();
  sea!.still(true);
  await watch();
  sea!.stop();
  sea!.show(CLOUDS);
  await watch();
  assert.equal(deep.style.opacity, "");
});

test("a slow device gets fewer pixels, never less than 0.4 each way, and never an empty picture", async () => {
  start();
  fontIsThere();
  await settled();
  const widths = new Set<number>();
  for (let picture = 0; picture < 300; picture++) {
    const draw = next!;
    next = null;
    draw((now += 40));
    assert.equal(isEmpty, false, `picture ${picture} at ${width} pixels`);
    widths.add(width);
  }
  assert.deepEqual([...widths], [1440, 1080, 810, 608]);
});

// Where the visitor is, and where that is once the page is shorter.
const LOSING = { "in the sky": [300, 300], "at the question": [1350, 900], "in the own conversation": [2040, 1500] };
for (const [where, [read, after]] of Object.entries(LOSING)) {
  test(`who is ${where} when the graphics are taken away keeps the text in its place`, async () => {
    start();
    fontIsThere();
    await settled();
    scrollTo(read!);
    listeners.webglcontextlost!();
    assert.deepEqual([said.at(-1), scrollY], ["lost", after]);
  });
}

// While an answer can be seen, the browser itself keeps it in its place, and any scrolling of ours would come on top.
const PICTURES = {
  "just above the question": [600, 600, 0],
  "at the answers": [1000, 1000, 0],
  "at the box": [1250, 1340, 1],
  "in the own conversation": [1500, 1590, 1],
};
for (const [where, [read, after, ours]] of Object.entries(PICTURES)) {
  test(`who is ${where} when the still pictures come keeps the text in its place`, async () => {
    start({ noMotion: true });
    scrollTo(read!);
    fontIsThere();
    await settled();
    assert.deepEqual([said, scrollY, scrolls], [["ready"], after, ours]);
  });
}

test("still pictures are not drawn again when the visitor scrolls", async () => {
  start({ noMotion: true });
  fontIsThere();
  await settled();
  const before = pictures;
  scrollTo(300);
  await watch();
  assert.ok(before > 0);
  assert.equal(noiseLoops, 1);
  assert.equal(pictures, before);
});

test("the page is never held while the water is still being made", async () => {
  programs = "in the making";
  start();
  sea!.show(CLOUDS);
  fontIsThere();
  await settled();
  await watch();
  assert.deepEqual([[...holds], said], [[], []]);
  programs = "made";
  await watch();
  assert.deepEqual([[...holds], said], [[], ["ready"]]);
});

test("the plain page stays when the browser can't make the water", async () => {
  programs = "refused";
  start();
  fontIsThere();
  await settled();
  await watch();
  assert.deepEqual(said, []);
});

test("a page that is left before the water is there gets none", async () => {
  start();
  sea!.stop();
  fontIsThere();
  await settled();
  assert.deepEqual(said, []);
});

// Where the visitor is, and where that is once the page is longer. The question has its place on the screen when it stands at the top.
const READING = {
  "in the sky": [300, 300],
  "at the question": [900, 1440],
  "just above the question": [600, 1440],
  "in the own conversation": [1500, 2040],
};
for (const [where, [read, after]] of Object.entries(READING)) {
  test(`who is already reading ${where} when the water comes keeps the text in its place`, async () => {
    programs = "in the making";
    start();
    fontIsThere();
    await settled();
    scrollTo(read!);
    programs = "made";
    next!(16);
    await settled();
    assert.equal(scrollY, after);
    next!(32);
    assert.equal(deep.style.opacity, where === "in the sky" ? "0" : "1");
  });
}

test("a page that opens at the question shows it, also when the water is there at once", async () => {
  scrollTo(900);
  start();
  fontIsThere();
  await settled();
  assert.equal(scrollY, 1440);
  next!(16);
  assert.equal(deep.style.opacity, "1");
});

// "See it happen" was pressed on the plain page, so the browser scrolls to where the question is there. Neither a key nor a turn of
// the wheel may leave the visitor in the water without the question.
for (const [when, scrolled] of Object.entries({ "before the browser moves": 0, "on the way": 100 })) {
  test(`who goes to the question while the water comes, ${when}, gets there, also with a turn of the wheel`, async () => {
    start();
    location.hash = "#question";
    listeners.click?.();
    if (scrolled) scrollTo(scrolled);
    fontIsThere();
    await settled();
    // The wheel has its own `scrollend`. The browser's own scroll goes on after it, unless ours has ended it.
    listeners.scrollend?.();
    if (scrolls === 0) scrollTo(900);
    listeners.scrollend?.();
    assert.equal(scrollY, 1440);
  });
}

test("who goes to a question with long answers while the water comes sees all of the question", async () => {
  start({ hasLongAnswers: true });
  listeners.click!();
  fontIsThere();
  await settled();
  assert.deepEqual([scrollY, deep.getBoundingClientRect().top], [1440, 0]);
});

for (const [type, after] of [["navigate", 1440], ["reload", 0]] as const) {
  test(`a page at the address of the question that has not been scrolled when the water comes, ${type}, ends at ${after}`, async () => {
    opened = type;
    location.hash = "#question";
    start();
    fontIsThere();
    await settled();
    // The browser sets out only now. After a reload it stays where the visitor was, here in the sky.
    if (type === "navigate" && scrolls === 0) scrollTo(900);
    assert.equal(scrollY, after);
  });
}

test("who went to the question and came back is not taken there again when the water comes", async (t) => {
  start();
  location.hash = "#question";
  listeners.click?.();
  t.mock.method(performance, "now", () => Infinity);
  fontIsThere();
  await settled();
  assert.equal(scrollY, 0);
});

test("who scrolls to the middle of the dive when the water is there stays there, also at the address of the question", async () => {
  opened = "reload";
  location.hash = "#question";
  start();
  fontIsThere();
  await settled();
  scrollTo(900);
  listeners.scrollend?.();
  assert.equal(scrollY, 900);
});

for (const [where, openedAt, noMotion] of [
  ["in the dive", 600, false],
  ["further down", 1440, false],
  ["further down with still pictures", 1440, true],
] as const) {
  test(`a page that opens ${where}, as after a reload, is not scrolled`, async () => {
    scrollTo(openedAt);
    start({ noMotion });
    fontIsThere();
    await settled();
    assert.deepEqual([said, scrollY], [["ready"], openedAt]);
  });
}
