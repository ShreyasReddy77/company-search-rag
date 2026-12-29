/** Draws the painted water, the word that stands in it, and one light for each document an employee may read. Hides WebGL, the
 * link between scrolling and depth, and drawing fewer pixels on a slow device. */

import { LIGHT_FRAGMENT, LIGHT_VERTEX, SEA_FRAGMENT, SEA_VERTEX } from "./shaders";

/** The lights of one employee: one for each document that they may read, and a gold one when their answer cites one. */
export type Cloud = { documents: number; holdsAnswer: boolean };
export type Clouds = [Cloud, Cloud];
export type Sea = {
  /** The lights of a cloud that changed gather anew. */
  show(clouds: Clouds): void;
  /** Stops the water; the dive goes on, because the visitor's own scrolling makes it. */
  still(isStill: boolean): void;
  stop(): void;
};
type Parts = {
  canvas: HTMLCanvasElement;
  /** Gets a copy of the deep water when there is no dive. */
  picture: HTMLCanvasElement;
  word: HTMLElement;
  deep: HTMLElement;
  question: HTMLElement;
  /** Leads to the question. */
  link: HTMLElement;
  lamps: [HTMLElement, HTMLElement];
  /** Two still pictures instead of a dive. */
  noMotion: boolean;
  /** The first picture is there, with the word in its own font. Has to change the page at once. */
  onReady: () => void;
  /** The browser took the graphics away. Has to change the page at once, too. */
  onLost: () => void;
};
type Program = { made: WebGLProgram; at: (name: string) => WebGLUniformLocation | null };
type Shape = { array: WebGLVertexArrayObject; fill: (numbers: Float32Array) => void };

// As in globals.css.
const PHONE_WIDTH = 720;
const PHONE_WATERLINE = 0.6;
const WATERLINE = 0.565;
// How many screens of scrolling the dive takes, and between which depths the question appears.
const DIVE_SCREENS = 1.35;
const QUESTION_FROM = 0.74;
const QUESTION_FULL = 0.94;
// Later on a phone, where the lights pass the text on their way to the clouds.
const PHONE_QUESTION_FROM = 0.88;
const PHONE_QUESTION_FULL = 0.99;
// How much of what is left the dive and the lights catch up in a second: 1 - e^-5 and 1 - e^-2.
const DIVE_SPEED = 5;
const GATHER_SPEED = 2;
// Less than anyone can see. The picture can rest then.
const CLOSE_ENOUGH = 0.0004;
// How many times as wide as high.
const WIDEST_CLOUD = 1.3;
const MOST_PIXELS_PER_PIXEL = 1.5;
const START_TIME = 7;
// Long enough that the dive arrives in time on a device that draws only a few pictures a second.
const LONGEST_STEP_SECONDS = 0.25;
// After this many slow pictures, more than those that were not, the next ones have fewer pixels.
const SLOW_PICTURE_MS = 25;
const PAUSED_MS = 500;
const SLOW_PICTURES = 30;
const FEWER_PIXELS = 0.75;
const LOWEST_QUALITY = 0.4;
const RESIZE_WAIT_MS = 120;
// Longer than a browser takes to scroll to the question.
const LONGEST_WAY_MS = 1000;

/** Null without WebGL 2, or when only a slow stand-in for a graphics chip could draw it. When the browser can't make the programs,
 * `onReady` is never called. */
export function startSea(parts: Parts): Sea | null {
  const { canvas, picture, word, deep, question, link, lamps, noMotion, onReady, onLost } = parts;
  const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, failIfMajorPerformanceCaveat: true });
  if (!gl) return null;

  const water = compile(gl, SEA_VERTEX, SEA_FRAGMENT, ["q"]);
  const light = compile(gl, LIGHT_VERTEX, LIGHT_FRAGMENT, ["a", "b"]);
  const screen = shape(gl, [2]);
  // One triangle that is larger than the screen.
  screen.fill(new Float32Array([-1, -1, 3, -1, -1, 3]));
  const lights = shape(gl, [4, 1]);
  const letters = gl.createTexture();

  let waterline = WATERLINE;
  let width = 0;
  let height = 0;
  let pixels = 1;
  let quality = 1;
  let time = START_TIME;
  let depth = 0;
  let lastPicture = 0;
  let slowPictures = 0;
  let nextPicture = 0;
  let isStill = false;
  let shown: Clouds = [
    { documents: 0, holdsAnswer: false },
    { documents: 0, holdsAnswer: false },
  ];
  const gathered: [number, number] = [1, 1];
  const end = new AbortController();
  // After a reload the browser has scrolled to where the visitor was, and that place counts the dive already.
  const openedAt = scrollY;

  function resize() {
    width = canvas.clientWidth;
    // Not `innerHeight`, which changes while a phone hides its address bar.
    height = canvas.clientHeight;
    pixels = Math.min(devicePixelRatio, MOST_PIXELS_PER_PIXEL) * quality;
    waterline = width <= PHONE_WIDTH ? PHONE_WATERLINE : WATERLINE;
    canvas.width = Math.round(width * pixels);
    canvas.height = Math.round(height * pixels);
    drawWord(gl!, letters, word, canvas, { pixels, middle: width / 2, waterline: waterline * height });
    draw();
  }

  /** Place and half size of an element once the question stands still on the screen; after that it leaves with the page. */
  function placeOf(element: HTMLElement): { x: number; y: number; width: number; height: number } {
    const box = element.getBoundingClientRect();
    const top = deep.getBoundingClientRect().top;
    const scrolled = noMotion ? top : Math.max(0, top);
    return {
      x: (box.left + box.width / 2 - width / 2) / height,
      y: (box.top - scrolled + box.height / 2) / height,
      width: box.width / height,
      height: box.height / height,
    };
  }

  const topOfQuestion = () => deep.getBoundingClientRect().top;
  const endOfDive = () => deep.parentElement!.getBoundingClientRect().bottom;

  /** The page gets longer when the water comes, and shorter when it goes. What the visitor reads stays where it is. */
  function keepPlace(change: () => void) {
    // Without a dive the browser does it, except that it holds on to the answer as long as a line of it can be seen.
    if (noMotion && endOfDive() > (height * 2) / 3) return change();
    // Who is past the question reads what comes after it.
    const isPast = topOfQuestion() < 0;
    const edge = isPast ? endOfDive : topOfQuestion;
    const before = edge();
    change();
    // Also by 0, which keeps the browser from holding on to another text.
    scrollBy({ top: edge() - before, behavior: "instant" });
  }

  function drawPicture() {
    const [first, second] = lamps.map((lamp) => {
      const place = placeOf(lamp);
      return [place.x, place.y, Math.min(place.width, place.height * WIDEST_CLOUD), place.height];
    }) as [number[], number[]];
    const asked = placeOf(question);
    const prepare = ({ made, at }: Program, { array }: Shape) => {
      gl!.useProgram(made);
      gl!.bindVertexArray(array);
      gl!.uniform2f(at("R"), canvas.width, canvas.height);
      gl!.uniform1f(at("T"), time);
      gl!.uniform1f(at("Y0"), waterline);
      gl!.uniform4fv(at("L0"), first);
      gl!.uniform4fv(at("L1"), second);
    };
    gl!.viewport(0, 0, canvas.width, canvas.height);
    prepare(water, screen);
    gl!.uniform1f(water.at("S"), depth);
    gl!.uniform1i(water.at("N"), 1);
    gl!.uniform4f(water.at("Q"), asked.x, asked.y, asked.width / 2, asked.height / 2);
    gl!.disable(gl!.BLEND);
    gl!.drawArrays(gl!.TRIANGLES, 0, 3);
    prepare(light, lights);
    gl!.uniform1f(light.at("S0"), depth);
    gl!.uniform2f(light.at("A"), ...gathered);
    gl!.uniform1f(light.at("D"), pixels);
    gl!.enable(gl!.BLEND);
    gl!.blendFunc(gl!.ONE, gl!.ONE_MINUS_SRC_ALPHA);
    gl!.drawArrays(gl!.POINTS, 0, shown[0].documents + shown[1].documents);
  }

  function drawTwoStillPictures() {
    depth = 1;
    drawPicture();
    picture.width = canvas.width;
    picture.height = canvas.height;
    picture.getContext("2d")!.drawImage(canvas, 0, 0);
    depth = 0;
    drawPicture();
  }

  function draw() {
    // Before the first size, depth would be 0 / 0 for good. After `stop` the page is a plain one, and `move` would hide its question.
    if (height === 0 || end.signal.aborted) return;
    if (noMotion) drawTwoStillPictures();
    else if (!nextPicture) nextPicture = requestAnimationFrame(move);
  }

  function move(now: number) {
    nextPicture = 0;
    const isFirst = lastPicture === 0;
    const milliseconds = now - lastPicture;
    const seconds = Math.min(LONGEST_STEP_SECONDS, milliseconds / 1000);
    lastPicture = now;
    const target = Math.min(1, scrollY / (height * DIVE_SCREENS));
    depth = isFirst ? target : closer(depth, target, seconds * DIVE_SPEED);
    gathered[0] = closer(gathered[0], 1, seconds * GATHER_SPEED);
    gathered[1] = closer(gathered[1], 1, seconds * GATHER_SPEED);
    if (!isStill) time += seconds;
    const [from, full] =
      width <= PHONE_WIDTH ? [PHONE_QUESTION_FROM, PHONE_QUESTION_FULL] : [QUESTION_FROM, QUESTION_FULL];
    const visible = Math.min(1, Math.max(0, (depth - from) / (full - from)));
    deep.style.opacity = String(visible);
    deep.style.pointerEvents = visible > 0 ? "auto" : "none";
    const isSlow = milliseconds > SLOW_PICTURE_MS && milliseconds < PAUSED_MS;
    slowPictures = Math.max(0, slowPictures + (isSlow ? 1 : -1));
    if (slowPictures > SLOW_PICTURES && quality * FEWER_PIXELS >= LOWEST_QUALITY) {
      slowPictures = 0;
      quality *= FEWER_PIXELS;
      // Before the picture is drawn, because another size empties the canvas.
      resize();
    }
    drawPicture();
    const isMoving = !isStill || depth !== target || gathered[0] < 1 || gathered[1] < 1;
    if (!document.hidden && isMoving) draw();
  }

  const until = { signal: end.signal, passive: true };
  // Still pictures leave with the page.
  if (!noMotion) addEventListener("scroll", draw, until);
  document.addEventListener("visibilitychange", draw, until);
  // When the browser set out for the question: on opening the page at #question, or on a press. After a reload it goes to where the
  // visitor was instead.
  const [opened] = performance.getEntriesByType("navigation") as [PerformanceNavigationTiming];
  let setOutAt = location.hash === "#question" && opened.type === "navigate" ? performance.now() : -Infinity;
  link.addEventListener("click", () => (setOutAt = performance.now()), until);
  canvas.addEventListener("webglcontextlost", () => keepPlace(onLost), until);
  let waiting = 0;
  const sizes = new ResizeObserver(() => {
    clearTimeout(waiting);
    waiting = window.setTimeout(resize, RESIZE_WAIT_MS);
  });
  const begin = (canDraw: boolean) => {
    if (!canDraw || end.signal.aborted) return;
    resize();
    sizes.observe(canvas);
    const top = topOfQuestion();
    // A page that opens at #question stands there exactly.
    const isWhereItOpened = scrollY === openedAt && Math.abs(top) >= 1;
    if (noMotion || top <= -1) return isWhereItOpened ? onReady() : keepPlace(onReady);
    onReady();
    // The browser on its way to the question would stop where that was, so we end its scroll and go there at once: later a turn of
    // the wheel or a key could come between. The question can only be seen at the end of the dive.
    const isOnTheWay = performance.now() - setOutAt < LONGEST_WAY_MS;
    if (isOnTheWay || (!isWhereItOpened && top < height / 2)) {
      const dive = endOfDive() - deep.getBoundingClientRect().bottom;
      scrollBy({ top: topOfQuestion() + dive, behavior: "instant" });
    }
  };
  // Without its own font the word is drawn in the next best one.
  const font = document.fonts.load(`100px ${getComputedStyle(word).fontFamily}`).catch(() => {});
  void Promise.all([areMade(gl, [water, light]), font]).then(([canDraw]) => begin(canDraw));

  return {
    show(clouds) {
      clouds.forEach((cloud, side) => {
        const before = shown[side as 0 | 1];
        if (cloud.documents !== before.documents || cloud.holdsAnswer !== before.holdsAnswer) gathered[side] = 0;
      });
      if (noMotion) gathered.fill(1);
      shown = clouds;
      lights.fill(lightsOf(clouds));
      draw();
    },
    still(value) {
      isStill = value;
      draw();
    },
    stop() {
      end.abort();
      sizes.disconnect();
      clearTimeout(waiting);
      cancelAnimationFrame(nextPicture);
      deep.style.opacity = "";
      deep.style.pointerEvents = "";
    },
  };
}

/** One step from `now` towards `target`, a larger one the more is left. */
function closer(now: number, target: number, step: number): number {
  const next = now + (target - now) * (1 - Math.exp(-step));
  return Math.abs(target - next) < CLOSE_ENOUGH ? target : next;
}

/** For each light: three random numbers for its place, its cloud, and whether it is gold. The same ones each time. */
function lightsOf(clouds: Clouds): Float32Array {
  const numbers: number[] = [];
  clouds.forEach(({ documents, holdsAnswer }, side) => {
    // Each cloud has its own start, so that a change in one does not move the other.
    let seed = 9 + side;
    const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let light = 1; light <= documents; light++) {
      numbers.push(random(), random(), random(), side, holdsAnswer && light === documents ? 1 : 0);
    }
  });
  return new Float32Array(numbers);
}

/** Only starts the work, see `areMade`. `inputs`: their names, in the order in which their numbers lie in a `Shape`. */
function compile(gl: WebGL2RenderingContext, vertex: string, fragment: string, inputs: string[]): Program {
  const made = gl.createProgram();
  for (const [type, source] of [
    [gl.VERTEX_SHADER, vertex],
    [gl.FRAGMENT_SHADER, fragment],
  ] as const) {
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(made, shader);
  }
  // Asking for the places would wait for the program.
  inputs.forEach((name, place) => gl.bindAttribLocation(made, place, name));
  gl.linkProgram(made);
  return { made, at: (name) => gl.getUniformLocation(made, name) };
}

/** Waits until the browser has made the programs, and tells whether it could. The first time that takes Windows 6 to 20 seconds
 * (NOTES.md), and any other question about a program would hold the page for as long. */
async function areMade(gl: WebGL2RenderingContext, programs: Program[]): Promise<boolean> {
  const parallel = gl.getExtension("KHR_parallel_shader_compile");
  const isDone = ({ made }: Program) => !parallel || gl.getProgramParameter(made, parallel.COMPLETION_STATUS_KHR);
  while (!programs.every(isDone)) await new Promise(requestAnimationFrame);
  return programs.every(({ made }) => gl.getProgramParameter(made, gl.LINK_STATUS));
}

/** `sizes`: how many numbers each input of the program takes. */
function shape(gl: WebGL2RenderingContext, sizes: number[]): Shape {
  const array = gl.createVertexArray();
  const buffer = gl.createBuffer();
  const bytes = Float32Array.BYTES_PER_ELEMENT;
  const each = sizes.reduce((sum, size) => sum + size, 0);
  gl.bindVertexArray(array);
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  let before = 0;
  sizes.forEach((size, place) => {
    gl.enableVertexAttribArray(place);
    gl.vertexAttribPointer(place, size, gl.FLOAT, false, each * bytes, before * bytes);
    before += size;
  });
  return {
    array,
    fill(list) {
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, list, gl.STATIC_DRAW);
    },
  };
}

/** Puts the word into the texture where the page has it: red for the letters, green for the same ones without their outline. */
function drawWord(
  gl: WebGL2RenderingContext,
  texture: WebGLTexture,
  word: HTMLElement,
  { width, height }: HTMLCanvasElement,
  place: { pixels: number; middle: number; waterline: number },
) {
  const style = getComputedStyle(word);
  const size = parseFloat(style.fontSize);
  // The letters stand a little in the water. globals.css puts the real, invisible word at the same place.
  const base = place.waterline + size * 0.03;
  const layer = (colour: string) => {
    const layerCanvas = document.createElement("canvas");
    layerCanvas.width = width;
    layerCanvas.height = height;
    const context = layerCanvas.getContext("2d")!;
    context.scale(place.pixels, place.pixels);
    context.font = `${size}px ${style.fontFamily}`;
    context.letterSpacing = "-0.03em";
    context.textAlign = "center";
    context.fillStyle = colour;
    context.fillText(word.textContent, place.middle, base);
    return context;
  };
  const red = layer("#f00");
  const green = layer("#0f0");
  green.globalCompositeOperation = "destination-out";
  green.lineWidth = Math.max(2, size * 0.016);
  green.strokeText(word.textContent, place.middle, base);
  red.setTransform(1, 0, 0, 1, 0, 0);
  red.globalCompositeOperation = "lighter";
  red.drawImage(green.canvas, 0, 0);
  red.globalCompositeOperation = "destination-over";
  red.fillStyle = "#000";
  red.fillRect(0, 0, width, height);
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, red.canvas);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
}
