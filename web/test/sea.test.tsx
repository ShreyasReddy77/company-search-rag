import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { type Sea, startSea } from "../app/sea";

/** Does nothing: any property is a function that gives another one of these. */
const nothing: object = new Proxy(() => {}, { get: (_, name) => (name === Symbol.toPrimitive ? () => 0 : nothing), apply: () => nothing });

const HEIGHT = 900;
let deep: { style: { opacity: string; pointerEvents: string } };
let said: string[] = [];
let sea: Sea | null;
/** What the page asked to be called for its next picture. */
let next: ((now: number) => void) | null;
let now = 0;
let fontIsThere = () => {};
let listeners: Record<string, () => void> = {};

const element = (more: object = {}) => ({
  clientWidth: 1440,
  clientHeight: HEIGHT,
  textContent: "Waterline",
  style: { opacity: "", pointerEvents: "" },
  addEventListener: (name: string, listener: () => void) => (listeners[name] = listener),
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }),
  getContext: () => nothing,
  ...more,
});

beforeEach(() => {
  said = [];
  next = null;
  now = 0;
  listeners = {};
  Object.assign(globalThis, {
    devicePixelRatio: 1,
    scrollY: 0,
    addEventListener: (name: string, listener: () => void) => (listeners[name] = listener),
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

function start() {
  deep = element();
  const parts = { canvas: element(), picture: element(), word: element(), deep, question: element(), lamps: [element(), element()] };
  sea = startSea({
    ...(parts as unknown as Parameters<typeof startSea>[0]),
    noMotion: false,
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

function scrollToTheQuestion() {
  Object.assign(globalThis, { scrollY: 2 * HEIGHT });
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
  scrollToTheQuestion();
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
