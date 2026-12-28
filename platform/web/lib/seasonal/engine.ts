/* The seasonal look at work on one page: falling snow, the snow on the cards,
   the lights, the branches and the snowy scenes, and what a hand can do to them.

   Rules it keeps, because Veye is a health product first:
   - Decoration only. Every sheet it draws on lets clicks through, a press on a
     real control is never touched, and a finger that scrolls keeps scrolling.
   - Snow passes behind cards and controls and fades before words.
   - With less motion asked for, by the device or by the person, it is one still
     picture. With nobody there it finishes falling and rests.
   - It leaves nothing behind: stop() removes all it added.

   It can run in any window, so the console's preview is this same code inside
   a frame. */

import { BULBS, bulb, clamp, dot, flake, snowball, stackTop, type Ink } from "./art";
import { Branch, keepBehind } from "./garden";
import { levelOf, placeScenes, readPage, type Level, type PageParts } from "./pages";
import { Scene } from "./scene";
import type { SeasonView } from "./settings";
import { Snowbank, ballSize, newStack, type BankLook, type Stack } from "./snowbank";

export type Choice = { paused: boolean; hidden: boolean };
export type SeasonOptions = { choice?: Choice; onChoice?: (choice: Choice) => void };
export type RunningSeason = { stop: () => void; /** For the tests: move time on by hand, and look inside. */ inside: SeasonInside };

type Box = { x: number; y: number; w: number; h: number };
type Flake = { x: number; y: number; r: number; fall: number; sway: number; phase: number; spin: number; push: number; alpha: number };
type Powder = { x: number; y: number; vx: number; vy: number; r: number; life: number };
type Ball = { x: number; y: number; vx: number; vy: number; r: number; rolled: number; thrown: boolean };
type Light = { on: boolean; glow: number; angle: number; speed: number };
type Win = Window & typeof globalThis;

export type SeasonInside = {
  step: (dt: number) => void; draw: () => void; look: () => void;
  banks: Snowbank[]; branches: Branch[]; scenes: Scene[]; lights: Light[];
  flakes: () => Flake[]; balls: () => Ball[]; powder: () => Powder[]; origin: () => { x: number; y: number }; solid: () => Box[];
  /** The size of snowman that would fit at a spot, 0 for none. */
  fits: (bank: Snowbank, at: number) => number;
  sky: HTMLCanvasElement | null;
};

const CONTROL = "a, button, input, select, textarea, label, summary, video, [role=button], [role=tab], [role=slider], [role=menuitem], [contenteditable], .ws-choice";
const REST_AFTER = 45_000, TUCK_AT = 40, HOLD_MS = 170, MOST_STACKS = 4, HOME_AGAIN = 25;
const SNOWFLAKE = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9M9.5 4.6 12 7l2.5-2.4M9.5 19.4 12 17l2.5 2.4M4.6 11.2l3.3-.9-.9-3.3M19.4 12.8l-3.3.9.9 3.3M4.6 12.8l3.3.9-.9 3.3M19.4 11.2l-3.3-.9.9-3.3"/></svg>';

export function runSeason(win: Win, path: string, view: SeasonView, options: SeasonOptions = {}): RunningSeason {
  const doc = win.document, root = doc.documentElement;
  const level: Level = view.season === "off" ? "off" : levelOf(path);
  const undo: (() => void)[] = [];
  let choice: Choice = options.choice ?? { paused: false, hidden: false };

  // Sprout's hat needs nothing but these: the stylesheet does the rest.
  if (view.season !== "off" && !choice.hidden) {
    root.dataset.wsSeason = view.season;
    root.dataset.wsLook = view.look;
    root.dataset.wsPlace = view.place;
  }
  undo.push(() => { delete root.dataset.wsSeason; delete root.dataset.wsLook; delete root.dataset.wsPlace; });

  const christmas = view.season === "xmas", full = level === "full";
  const lessMotion = typeof win.matchMedia === "function" ? win.matchMedia("(prefers-reduced-motion: reduce)") : null;
  const still = () => !full || view.still || choice.paused || !!lessMotion?.matches;
  const play = view.play && full;
  const small = () => win.innerWidth < 700;

  let parts: PageParts | null = null, layer: HTMLElement | null = null;
  let sky: HTMLCanvasElement | null = null, air: Ink | null = null;
  let banks: Snowbank[] = [], branches: Branch[] = [], scenes: Scene[] = [];
  let lights: Light[] = [], wire: HTMLCanvasElement | null = null, wireInk: Ink | null = null, wireBox: Box = { x: 0, y: 0, w: 0, h: 0 };
  let flakes: Flake[] = [], powder: Powder[] = [], balls: Ball[] = [], held: Ball | null = null, from: Snowbank | null = null;
  let solid: Box[] = [], words: Box[] = [], field: Box = { x: 0, y: 0, w: 0, h: 0 };
  let origin = { x: 0, y: 0 }, W = 0, H = 0, scale = 1;
  let frame = 0, last = 0, time = 0, touched = 0, looked = 0, ticks = 0, stopped = false;
  const goneHome = new Map<Snowbank, { at: number; size: number; back: number }>();
  const alongFoot = new Set<HTMLElement>(); // the pictures the snow lies under rather than on
  let chasing = 0; // the frame that keeps the snow on its cards while the page is changing shape
  const hand = { x: -999, y: -999, vx: 0, vy: 0, t: 0, on: false };

  const now = () => win.performance.now();
  const awake = () => now() - touched < REST_AFTER;
  const canvas = (name: string) => {
    const el = doc.createElement("canvas");
    el.className = `ws ${name}`;
    el.setAttribute("aria-hidden", "true");
    return el;
  };
  const bankLook = (): BankLook => ({ christmas, small: small() || view.place === "console", trim: view.look === "garden" ? "sprig" : "snow" });
  const fullSize = () => (small() ? 0.84 : view.place === "console" ? 0.76 : view.place === "site" ? 1.2 : 1.05);

  /* ---- building it on the page ---- */

  function build(): boolean {
    parts = readPage(doc, view.place);
    if (!parts) return false;
    layer = doc.createElement("div");
    layer.className = "ws ws-layer";
    layer.setAttribute("aria-hidden", "true");
    parts.host.append(layer);
    undo.push(() => layer?.remove());

    if (full && !still()) addSky();
    for (const { el, kind } of full ? placeScenes(doc, view, path) : []) {
      scenes.push(new Scene(doc, el, kind, { christmas, lively: view.lively, still: still(), play }, () => { wake(); if (still()) paint(); }));
      undo.push(() => el.remove());
    }
    if (view.look === "garden") plant();
    if (christmas && view.lights && full && view.look !== "garden" && parts.header) hang(parts.header);
    look();
    seed();
    return true;
  }
  function addSky() {
    sky = canvas("ws-sky");
    air = sky.getContext("2d");
    (view.place === "site" ? parts!.host : doc.body).append(sky);
    undo.push(() => sky?.remove());
  }
  function plant() {
    const k = view.place === "console" ? 0.5 : small() ? 0.66 : view.place === "portal" ? 1.12 : parts!.painted.length ? 0.72 : 1; // a page's title is drawn into its banner
    const sides: (1 | -1)[] = view.place === "site" ? [1, -1] : [1]; // the portal and the console keep their controls on the right
    for (const side of sides) {
      const branch = new Branch(doc, side, side > 0 ? k : k * 0.92 * (small() ? 0.8 : 1), christmas);
      branches.push(branch);
      if (view.place === "console" && parts!.header) {
        branch.canvas.classList.add("ws", "ws-tuck");
        parts!.header.append(branch.canvas);
        undo.push(() => branch.canvas.remove());
      } else layer!.append(branch.canvas);
    }
  }
  /* The lights belong to the bar they hang from, so they never trail behind it. */
  function hang(header: HTMLElement) {
    wire = canvas("ws-lights ws-tuck");
    wireInk = wire.getContext("2d");
    header.append(wire);
    undo.push(() => wire?.remove());
  }

  /* ---- where things are ---- */

  const boxOf = (el: Element): Box => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; };
  const wordsOf = (el: Element): Box => { // the words themselves, not the full width of their block
    const range = doc.createRange();
    range.selectNodeContents(el);
    const r = range.getBoundingClientRect();
    return { x: r.left, y: r.top, w: r.width, h: r.height };
  };
  const onPage = (box: Box): Box => ({ ...box, x: box.x - origin.x, y: box.y - origin.y });
  const findOrigin = () => { if (layer) { const r = layer.getBoundingClientRect(); origin = { x: r.left, y: r.top }; } };
  /* Where the cards the snow lies on are, to the nearest two pixels, measured
     from the layer as it is now. Compared once a second with where they were
     when the snow was laid: a layout that moved without any event the page
     listens for (25 Dec 2026: a zoomed window left the snow across the home
     page's figures) is caught within a second. */
  let laidOn = "";
  const ledgeShape = () => {
    if (!parts || !layer) return "";
    const at = layer.getBoundingClientRect();
    return parts.ledges.map(({ el }) => { const r = el.getBoundingClientRect(); return [r.left - at.left, r.top - at.top, r.width, r.height].map((n) => Math.round(n / 2)).join(","); }).join("|");
  };

  /** Read the page again: cards come and go as people use Veye. */
  function look() {
    const fresh = readPage(doc, view.place);
    if (!fresh || !layer) return;
    parts = fresh;
    const sharpness = scale;
    measure();
    if (scale !== sharpness) for (const bank of banks) bank.touch(); // zoomed: drawn again at the new sharpness
    looked = now();
    findOrigin();
    findField();
    solid = parts.solid.map((el) => onPage(boxOf(el))).filter((b) => b.w > 0 && b.h > 0);
    words = [
      ...parts.words.map((el) => onPage(wordsOf(el))),
      ...parts.painted.map(({ el, ...at }) => { const b = onPage(boxOf(el)); return { x: b.x + b.w * at.x, y: b.y + b.h * at.y, w: b.w * at.w, h: b.h * at.h }; }),
    ].filter((b) => b.w > 0 && b.h > 0);
    placeBanks();
    placeBranches();
    placeLights();
    for (const scene of scenes) scene.fit(scale);
    laidOn = ledgeShape();
  }
  function measure() {
    W = win.innerWidth; H = win.innerHeight; scale = Math.min(2, win.devicePixelRatio || 1);
    if (sky && (sky.width !== Math.round(W * scale) || sky.height !== Math.round(H * scale))) { sky.width = Math.round(W * scale); sky.height = Math.round(H * scale); }
  }

  /* While the page changes shape (a window being dragged, a menu opening, a card
     lifting) the snow rides its card in every frame, and loose snow shakes off.
     Waiting for the page to stop first left it hanging in mid-air for as long as
     the change lasted (28 Dec 2026: 99 of 103 frames of a drag). Positions only;
     look() lays it properly a few times a second meanwhile, and once at the end. */
  let calm = 0;
  function ride() {
    if (!parts || !layer) return;
    findOrigin();
    for (const bank of banks) {
      const at = onPage(boxOf(bank.el)), y = alongFoot.has(bank.el) ? at.y + at.h : at.y;
      const moved = Math.abs(at.x - bank.x) + Math.abs(y - bank.y) + Math.abs(at.w - bank.w) > 3;
      bank.canvas.style.visibility = at.w > 120 && at.h > 34 ? "" : "hidden";
      bank.pin(at.x, y, at.w);
      if (moved && !still() && Math.random() < 0.12) puff(origin.x + at.x + Math.random() * at.w, origin.y + y, 1, 0, 14, 22);
    }
  }
  function chase() {
    calm = 0;
    if (chasing || stopped || choice.hidden || !layer) return;
    let shape = ledgeShape();
    const next = () => {
      chasing = 0;
      if (stopped || !layer) return;
      const is = ledgeShape();
      calm = is === shape ? calm + 1 : 0;
      shape = is;
      if (calm < 12) {
        measure();
        ride();
        findField();
        placeLights();
        placeBranches();
        paint(true);
        chasing = win.requestAnimationFrame(next);
      } else { look(); paint(true); clearTheSwitch(); } // it has stopped: laid for good, and the snowman may come back
    };
    chasing = win.requestAnimationFrame(next);
  }
  undo.push(() => { if (chasing) win.cancelAnimationFrame(chasing); chasing = 0; });

  function findField() {
    const area = boxOf(parts!.field), top = parts!.header ? boxOf(parts!.header) : null;
    const y = Math.max(0, area.y, top ? top.y + top.h : 0), x = Math.max(0, area.x);
    field = { x, y, w: Math.min(W, area.x + area.w) - x, h: Math.min(H, area.y + area.h) - y };
  }
  function placeBanks() {
    // "Snow day" has its own scenes; elsewhere it is one card with a snowman and two firs.
    const oneCard = view.look === "day" && !scenes.some((s) => s.visible || s.el.getBoundingClientRect().width > 40);
    const wanted = view.look === "day" && !oneCard ? [] : parts!.ledges.filter(({ el }) => { const b = boxOf(el); return b.w > 120 && b.h > 34; });
    const depth = (small() ? 11 : view.place === "site" ? 13 : 15) * (view.place === "console" ? 0.72 : 1);
    const kept: Snowbank[] = [];
    wanted.forEach(({ el, man, foot }, i) => {
      let bank = banks.find((one) => one.el === el);
      if (!bank) {
        bank = new Snowbank(doc, el, 11 + i * 7);
        if (man !== undefined) goneHome.set(bank, { at: man, size: 0, back: 0 });
        layer!.append(bank.canvas);
      }
      const b = onPage(boxOf(el));
      if (foot) alongFoot.add(el);
      bank.canvas.style.visibility = "";
      bank.place(b.x, foot ? b.y + b.h : b.y, b.w, depth, still());
      kept.push(bank);
    });
    for (const gone of banks) if (!kept.includes(gone)) { gone.canvas.remove(); goneHome.delete(gone); }
    banks = kept;
    inside.banks = banks;
    if (view.look === "garden") { // a sprig on one card, not on all of them
      for (const bank of banks) bank.canvas.style.display = goneHome.has(bank) || bank === banks[0] && ![...goneHome.keys()].some((b) => banks.includes(b)) ? "" : "none";
    } else { seeHomeless(); if (!chasing) settleIn(); }
    if (oneCard) for (const bank of banks) bank.canvas.style.display = bank.stacks.length ? "" : "none";
  }

  /* The snowman stands only where he covers nothing: his own spot if it is
     free, otherwise the first free one, a little smaller if he must be. */
  function room(bank: Snowbank, at: number, size: number, overlap = 0, self?: Stack): boolean {
    if (at < 16 || at > bank.w - 16) return false;
    const box = { x: bank.x + at - 21 * size, y: bank.y - 62 * size, w: 42 * size, h: 58 * size - 1 };
    if (box.x < field.x - origin.x || box.x + box.w > field.x - origin.x + field.w || (bank.y - 62 * size < startOfPage())) return false;
    const own = (b: Box) => Math.abs(b.x - bank.x) < 1 && Math.abs(b.y - bank.y) < 1;
    const hit = (b: Box, spare: number) => box.x < b.x + b.w && box.x + box.w > b.x && box.y + spare < b.y + b.h && box.y + box.h > b.y + 1;
    return !solid.some((b) => !own(b) && hit(b, overlap)) && !words.some((b) => hit(b, 0)) && !bank.stacks.some((s) => s !== self && Math.abs(s.at - at) < 24 * (s.size + size) * 0.75);
  }
  /** Where the page begins under its bar, when it is scrolled to the top. */
  const startOfPage = () => {
    if (view.place !== "site") return view.place === "console" && parts?.header ? boxOf(parts.header).h : 0;
    const next = parts?.header?.nextElementSibling;
    return next ? boxOf(next).y - origin.y : 0;
  };
  /** The card under a snowman became too narrow, or something moved to where he
   *  stands: he leaves, and settleIn() finds him a new place once the page rests. */
  function seeHomeless() {
    for (const bank of banks) for (const one of [...bank.stacks]) {
      if (one.falling || (one.resident ? room(bank, one.at, one.size, 0, one) : one.at <= bank.w - 16)) continue;
      bank.stacks.splice(bank.stacks.indexOf(one), 1);
      if (one.resident) { bank.trees = []; const home = goneHome.get(bank); if (home) home.back = Math.max(time, 0.001); }
      bank.touch();
    }
  }
  function settleIn() {
    if (view.look === "garden") return;
    const big = fullSize(), waiting = [...goneHome].filter(([bank, home]) => banks.includes(bank) && !bank.stacks.some((s) => s.resident) && home.back <= time);
    for (const [bank, home] of waiting) {
      const own = home.at > 0 && home.at < 1 ? bank.w * home.at : bank.w - (small() ? 46 : 70);
      const spots = [own, bank.w - 30, bank.w * 0.5, 40], others = banks.filter((one) => one !== bank && one.w > 100);
      const tries: [Snowbank, number, number][] = [
        ...[big, big * 0.8, big * 0.58].flatMap((size) => spots.map((at): [Snowbank, number, number] => [bank, at, size])),
        ...others.flatMap((one) => [one.w - 30, one.w * 0.72].map((at): [Snowbank, number, number] => [one, at, big])),
      ];
      const spot = tries.find(([one, at, size]) => room(one, at, size));
      if (!spot) continue;
      const [on, at, size] = spot, man = newStack(at, size, 3, true);
      if (home.back > 0 && !still()) man.grow = 0;
      on.stacks.push(man);
      if (on !== bank) { goneHome.delete(bank); goneHome.set(on, { ...home, at: -1 }); }
      if (view.look === "day") on.trees = [[-46, 50], [-74, 36]].map(([away, height]) => ({ at: at + away * size, height: height * size })).filter((t) => t.at > 20 && room(on, t.at, t.height / 62));
      on.touch();
    }
  }
  function placeBranches() {
    for (const branch of branches) {
      const x = branch.side > 0 ? field.x - origin.x : field.x - origin.x + field.w - branch.width;
      if (view.place === "console") { branch.canvas.style.left = "0"; branch.canvas.style.top = "3px"; continue; }
      branch.canvas.style.left = `${x}px`;
      branch.canvas.style.top = `${startOfPage() + (view.place === "portal" ? 6 : 0)}px`;
    }
  }
  function placeLights() {
    if (!wire || !parts?.header) return;
    const bar = boxOf(parts.header), inBar = view.place === "console";
    const tools = inBar ? parts.header.querySelector(".topbar__tools") : null;
    const menu = inBar ? parts.header.querySelector("#railToggleSm") : null, button = menu ? boxOf(menu) : null;
    const x = Math.max(bar.x, field.x, button && button.w > 0 ? button.x + button.w + 10 : 0), end = tools ? boxOf(tools).x - 16 : bar.x + bar.w;
    wireBox = { x: x - bar.x, y: inBar ? bar.h - 26 : bar.h, w: Math.max(0, end - x), h: 34 };
    wire.style.left = `${wireBox.x}px`;
    wire.style.top = `${wireBox.y}px`;
    wire.style.width = `${wireBox.w}px`;
    wire.style.height = `${wireBox.h}px`;
    const wide = Math.round(wireBox.w * scale), high = Math.round(wireBox.h * scale);
    if (wire.width !== wide || wire.height !== high) { wire.width = wide; wire.height = high; }
    const count = wireBox.w < 90 ? 0 : Math.max(3, Math.round(wireBox.w / (small() ? 46 : 62)));
    if (lights.length !== count) lights = Array.from({ length: count }, () => ({ on: true, glow: 1, angle: 0, speed: 0 }));
    inside.lights = lights;
  }

  /* ---- snow in the air ---- */

  function seed() {
    flakes = [];
    if (!sky || still() || view.look === "day") return;
    let count = view.look === "garden" ? 7 : clamp(Math.round((field.w * field.h) / (view.place === "site" ? 24000 : 18000)), 12, 52);
    if (view.place === "console") count = Math.round(count * 0.5);
    if (view.lively) count *= 2;
    flakes = Array.from({ length: count }, () => newFlake(true));
  }
  function newFlake(anywhere: boolean): Flake {
    const crystal = Math.random() < 0.13, r = crystal ? 5.6 + Math.random() * 2.6 : 1.3 + Math.random() * 2.3;
    return {
      x: field.x + Math.random() * field.w, y: anywhere ? field.y + Math.random() * field.h : field.y - 12, r,
      fall: crystal ? 17 + Math.random() * 9 : 15 + r * 8, sway: 8 + Math.random() * 16, phase: Math.random() * 9,
      spin: Math.random() * 6, push: 0, alpha: crystal ? 0.85 : 0.95,
    };
  }
  function puff(x: number, y: number, count: number, vx = 0, vy = 0, spread = 60) {
    if (still()) return;
    for (let i = 0; i < count && powder.length < 260; i++) {
      const q = Math.random() * Math.PI * 2, s = Math.random() * spread;
      powder.push({ x, y, vx: vx * (0.4 + Math.random() * 0.7) + Math.cos(q) * s, vy: vy * (0.4 + Math.random() * 0.6) + Math.sin(q) * s - 18, r: 0.8 + Math.random() * 2, life: 0.5 + Math.random() * 0.8 });
    }
  }
  /** The bank under a point of the window, with the point measured on it. */
  function bankAt(x: number, y: number, up = 20, down = 7): { bank: Snowbank; at: number; dy: number } | undefined {
    if (view.look !== "snow" || y < field.y) return undefined;
    for (const bank of banks) {
      const at = x - origin.x - bank.x, dy = y - origin.y - bank.y;
      if (bank.holds(at, dy, up, down)) return { bank, at, dy };
    }
    return undefined;
  }
  function stackAt(x: number, y: number, margin = 4): { bank: Snowbank; stack: Stack } | undefined {
    if (y < field.y) return undefined;
    for (const bank of banks) {
      const stack = bank.stackAt(x - origin.x - bank.x, y - origin.y - bank.y, margin);
      if (stack) return { bank, stack };
    }
    return undefined;
  }

  /* ---- time passing ---- */

  function step(dt: number) {
    time += dt;
    const keepFalling = awake();
    findOrigin();
    flakes = flakes.filter((f) => {
      f.y += f.fall * dt;
      f.push *= 1 - 1.6 * dt;
      f.x += (Math.sin(time * 0.7 + f.phase) * f.sway + f.push) * dt;
      f.spin += dt * 0.35;
      if (hand.on) { // a hand moving through the air stirs it
        const dx = f.x - hand.x, dy = f.y - hand.y, d = Math.hypot(dx, dy);
        if (d < 95) { f.push += ((dx / (d + 1)) * 190 + hand.vx * 0.25) * dt * (1 - d / 95) * 3; f.y += (dy / (d + 1)) * 26 * dt; }
      }
      const under = f.y > 0 ? bankAt(f.x, f.y, 9, 6) : undefined;
      if (under) under.bank.heap(under.at, f.r > 5 ? 1.1 : 0.5, 14);
      if (under || f.y > field.y + field.h + 12) { if (!keepFalling) return false; Object.assign(f, newFlake(false)); }
      if (f.x < field.x - 14) f.x = field.x + field.w + 10; else if (f.x > field.x + field.w + 14) f.x = field.x - 10;
      return true;
    });
    powder = powder.filter((p) => { p.life -= dt; p.vy += 190 * dt; p.vx *= 1 - 1.8 * dt; p.x += p.vx * dt; p.y += p.vy * dt; return p.life > 0; });
    for (const bank of banks) bank.step(dt);
    if ([...goneHome.values()].some((home) => home.back > 0 && home.back <= time)) settleIn();
    balls = balls.filter((ball) => !moveBall(ball, dt));
    lights.forEach((light) => {
      light.speed += (-light.angle * 60 - light.speed * 2.6) * dt;
      light.angle += light.speed * dt;
      light.glow += ((light.on ? 1 : 0) - light.glow) * Math.min(1, dt * 6);
    });
    for (const branch of branches) branch.step(dt, time);
    for (const scene of scenes) scene.step(dt, time, keepFalling);
    hand.vx *= 1 - 5 * dt;
    hand.vy *= 1 - 5 * dt;
  }

  /** Answers true once the ball has landed or left. */
  function moveBall(ball: Ball, dt: number): boolean {
    const before = ball.y;
    ball.vy += 760 * dt;
    ball.x += ball.vx * dt;
    ball.y += ball.vy * dt;
    if (ball.y > H + 30 || ball.x < -40 || ball.x > W + 40) return true;
    const met = stackAt(ball.x, ball.y, ball.r);
    if (met) {
      const top = origin.y + met.bank.y - stackTop(met.stack.balls) * met.stack.size;
      if (ball.vy > 0 && before <= top + 16) { stackOn(met.bank, met.stack, ball); return true; }
      met.stack.tiltSpeed += clamp(ball.vx * 0.012, -5, 5); // a hit from the side only rocks him
      met.stack.wagSpeed += 6;
      puff(ball.x, ball.y, 14, -ball.vx * 0.15, -30, 80);
      return true;
    }
    const under = ball.vy > 0 ? bankAt(ball.x, ball.y, 8, 16) : undefined;
    if (!under) return false;
    land(under.bank, under.at, ball);
    return true;
  }
  function stackOn(bank: Snowbank, stack: Stack, ball: Ball) {
    if (stack.balls >= 3) { knockDown(bank, stack); return; }
    stack.balls++;
    stack.grow = 0;
    stack.dress = 0;
    stack.tiltSpeed += clamp(ball.vx * 0.004, -1.5, 1.5);
    puff(ball.x, ball.y, 6, 0, -10, 34);
    bank.touch();
  }
  function knockDown(bank: Snowbank, stack: Stack) {
    if (stack.resident) goneHome.set(bank, { at: bank.w ? clamp(stack.at / bank.w, 0.01, 0.99) : -1, size: 0, back: time + HOME_AGAIN });
    bank.topple(stack);
    puff(origin.x + bank.x + stack.at, origin.y + bank.y - 24 * stack.size, 34, 0, -40, 90);
  }
  /** Set down gently it stays, ready for the next one. Thrown, it bursts. */
  function land(bank: Snowbank, at: number, ball: Ball) {
    const size = ball.thrown ? 0 : sizeFor(bank, at);
    if (size) {
      const mine = banks.flatMap((one) => one.stacks.filter((s) => !s.resident && !s.falling).map((s) => ({ one, s })));
      if (mine.length >= MOST_STACKS) mine[0].one.topple(mine[0].s);
      const stack = newStack(at, size, 1);
      stack.grow = 0.4;
      bank.stacks.push(stack);
      bank.touch();
      puff(ball.x, ball.y, 5, 0, -8, 30);
      return;
    }
    bank.heap(at, 4 + ball.r * 0.55, 26);
    puff(ball.x, ball.y, 16, ball.vx * 0.2, -60, 90);
  }
  /** The largest snowman that would fit here, or 0. One you build may lean a little over the space at the foot of the card above. */
  function sizeFor(bank: Snowbank, at: number): number {
    const big = Math.min(1, fullSize());
    return [big, big * 0.8, big * 0.62].find((size) => room(bank, at, size, 18)) ?? 0;
  }

  /* ---- drawing ---- */

  function paint(all = false) {
    if (!layer || choice.hidden) return;
    findOrigin();
    const showing = (y: number, h: number) => y + h > field.y - 20 && y < H + 20;
    for (const bank of banks) if (still() || showing(origin.y + bank.y - 90, 110)) bank.draw(bankLook(), scale);
    for (const branch of branches) {
      const inBar = view.place === "console", at = inBar ? boxOf(branch.canvas) : { x: origin.x + parseFloat(branch.canvas.style.left), y: origin.y + parseFloat(branch.canvas.style.top) };
      if (!still() && !showing(at.y, branch.height)) continue;
      const bar = inBar && parts?.header ? [...parts.header.querySelectorAll<HTMLElement>(".icon-btn, .topbar__tools")].map(boxOf).filter((b) => b.w > 0) : [];
      const boxes = [...solid.map((b) => ({ ...b, x: b.x + origin.x, y: b.y + origin.y })), ...bar, ...words.map((b) => ({ x: b.x + origin.x - 6, y: b.y + origin.y - 4, w: b.w + 12, h: b.h + 8 }))];
      branch.draw(scale, boxes.map((b) => ({ ...b, x: b.x - at.x, y: b.y - at.y })));
    }
    for (const scene of scenes) scene.draw(time);
    if (wireInk && lights.length && (all || still() || ticks % 2 === 0)) drawLights(wireInk);
    if (sky && air) drawSky(air);
  }
  function drawSky(c: Ink) {
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, W, H);
    if (flakes.length) {
      c.save();
      c.beginPath();
      c.rect(field.x, field.y, field.w, field.h);
      c.clip();
      keepBehind(c, W, H, solid.map((b) => ({ ...b, x: b.x + origin.x, y: b.y + origin.y })));
      for (const f of flakes) {
        let alpha = f.alpha;
        for (const b of words) {
          const x = b.x + origin.x, y = b.y + origin.y;
          alpha *= clamp(Math.hypot(Math.max(x - f.x, 0, f.x - x - b.w), Math.max(y - f.y, 0, f.y - y - b.h)) / 26, 0, 1);
          if (alpha < 0.02) break;
        }
        if (alpha >= 0.02) flake(c, f.x, f.y, f.r, alpha, f.spin);
      }
      c.restore();
    }
    for (const p of powder) {
      c.globalAlpha = clamp(p.life * 1.6, 0, 1);
      dot(c, p.x, p.y + 0.5, p.r + 0.7, "rgba(150,185,195,.7)");
      dot(c, p.x, p.y, p.r, "#FFFFFF");
    }
    c.globalAlpha = 1;
    for (const ball of held ? [...balls, held] : balls) snowball(c, ball.x, ball.y, ball.r);
  }
  const sag = (u: number) => 3 + (small() ? 5 : 8) * Math.abs(Math.sin((u * Math.PI * lights.length) / 4));
  function drawLights(c: Ink) {
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, wireBox.w, wireBox.h);
    c.save();
    if (wire && view.place === "portal") { // the lights end where the round buttons begin
      const at = boxOf(wire);
      keepBehind(c, wireBox.w, wireBox.h, solid.map((b) => ({ ...b, x: b.x + origin.x - at.x, y: b.y + origin.y - at.y })));
    }
    c.beginPath();
    for (let i = 0; i <= lights.length * 6; i++) { const u = i / (lights.length * 6); if (i) c.lineTo(u * wireBox.w, sag(u)); else c.moveTo(0, sag(0)); }
    c.strokeStyle = "#4C6B3A";
    c.lineWidth = 1.3;
    c.stroke();
    lights.forEach((light, i) => {
      const u = (i + 0.5) / lights.length, twinkle = still() ? 1 : 0.8 + 0.2 * Math.sin(time * 0.9 + i * 2.1);
      bulb(c, u * wireBox.w, sag(u), light.angle, BULBS[i % BULBS.length], light.glow * twinkle, light.on);
    });
    c.restore();
  }

  /* ---- the clock ---- */

  const busy = () => awake() || flakes.length > 0 || powder.length > 0 || balls.length > 0 || held !== null || scenes.some((s) => s.busy);
  function tick(at: number) {
    frame = 0;
    if (stopped) return;
    ticks++;
    const dt = Math.min(0.05, (at - last) / 1000 || 0.016);
    last = at;
    if (at - looked > 900) look(); // a card that moved without telling anyone is found within a second
    step(dt);
    paint();
    if (!still() && !doc.hidden && !choice.hidden && busy()) frame = win.requestAnimationFrame(tick);
  }
  function wake() {
    touched = now();
    if (frame || still() || choice.hidden || stopped || !layer) return;
    last = touched;
    if (!flakes.length) seed();
    frame = win.requestAnimationFrame(tick);
  }
  const rest = () => { if (frame) win.cancelAnimationFrame(frame); frame = 0; };

  /* ---- hands ---- */

  const onControl = (target: EventTarget | null) => target instanceof (win.Element as typeof Element) && target.closest(CONTROL) !== null;
  const tucked = () => root.classList.contains("ws-tucked");
  function lightAt(x: number, y: number, reach: number): Light | undefined {
    if (!wire || !lights.length || tucked()) return undefined;
    const box = boxOf(wire), i = Math.floor(((x - box.x) / wireBox.w) * lights.length);
    if (i < 0 || i >= lights.length) return undefined;
    const u = (i + 0.5) / lights.length;
    return Math.hypot(x - box.x - u * wireBox.w, y - box.y - sag(u) - 8) < reach ? lights[i] : undefined;
  }
  const onBranch = (branch: Branch, x: number, y: number) => { const box = boxOf(branch.canvas); return { x: x - box.x, y: y - box.y, box }; };
  const pointer = (kind: string) => { root.style.cursor = kind; };

  function move(event: PointerEvent) {
    const x = event.clientX, y = event.clientY, at = now(), dt = Math.max(8, at - hand.t) / 1000;
    if (hand.on) { hand.vx = clamp((x - hand.x) / dt, -900, 900); hand.vy = clamp((y - hand.y) / dt, -900, 900); }
    Object.assign(hand, { x, y, t: at, on: event.pointerType !== "touch" || held !== null });
    if (hold && Math.hypot(x - hold.x, y - hold.y) > 9) letGoOfHold(); // it was a scroll
    wake();
    if (!play || choice.hidden) return;
    if (held) { carry(x, y); event.preventDefault(); return; }
    if (still() || event.pointerType === "touch") return;
    const light = lightAt(x, y, 18);
    if (light) light.speed += clamp(hand.vx * 0.012, -5, 5);
    if (view.look === "snow") {
      const free = !onControl(event.target), snow = free ? bankAt(x, y) : undefined, stack = free ? stackAt(x, y) : undefined;
      if (snow && !stack && Math.hypot(hand.vx, hand.vy) > 40) {
        const off = snow.bank.dig(snow.at, 2.1);
        if (off > 1) puff(x, y - snow.dy - 5, Math.min(6, 1 + off * 0.5), hand.vx * 0.28, Math.min(-20, hand.vy * 0.2), 34);
      }
      pointer(snow || stack ? "grab" : "");
    }
    if (view.look === "garden") {
      let over = false;
      for (const branch of branches) {
        const p = onBranch(branch, x, y), force = clamp(hand.vy * 0.0009 + Math.abs(hand.vx) * 0.0004, -0.5, 0.5);
        for (const spot of branch.shake(p.x, p.y, force)) puff(p.box.x + spot.x, p.box.y + spot.y, 5, 0, 10, 22);
        const bit = branch.bitAt(p.x, p.y);
        if (bit) { bit.speed += clamp(hand.vx * 0.003, -1.4, 1.4); over = true; }
      }
      pointer(over ? "pointer" : "");
    }
  }
  /** Rolling a held ball through snow makes it bigger, and shows where it would go. */
  function carry(x: number, y: number) {
    const ball = held!, snow = bankAt(x, y);
    ball.x = x;
    ball.y = y;
    if (snow) { ball.rolled = Math.min(60, ball.rolled + snow.bank.dig(snow.at, 0.9, 18)); ball.r = ballSize(ball.rolled); }
    for (const bank of banks) if (bank.guide) { bank.guide = null; bank.touch(); }
    const below = banks
      .map((bank) => ({ bank, at: x - origin.x - bank.x, gap: origin.y + bank.y - y }))
      .filter(({ bank, at, gap }) => at > 12 && at < bank.w - 12 && gap > -8 && gap < 170)
      .sort((a, b) => a.gap - b.gap)[0];
    if (!below) return;
    const near = below.bank.stacks.find((s) => !s.falling && Math.abs(s.at - below.at) < 26 * s.size), size = near ? near.size : sizeFor(below.bank, below.at);
    below.bank.guide = { at: near ? near.at : below.at, size: size || 0.7, fits: size > 0 };
    below.bank.touch();
  }
  function scoop(x: number, y: number): boolean {
    const met = stackAt(x, y);
    if (met && met.stack.balls < 3) { // pick the top one up again
      met.stack.balls--;
      met.stack.dress = 0;
      if (!met.stack.balls) met.bank.stacks.splice(met.bank.stacks.indexOf(met.stack), 1);
      met.bank.touch();
      held = { x, y, vx: 0, vy: 0, r: 11, rolled: 42, thrown: false };
      from = met.bank;
      return true;
    }
    if (met) return false;
    const snow = bankAt(x, y);
    if (!snow) return false;
    const rolled = 16 + Math.min(20, snow.bank.dig(snow.at, 9, 22));
    held = { x, y, vx: 0, vy: 0, r: ballSize(rolled), rolled, thrown: false };
    from = snow.bank;
    return true;
  }
  let hold: { x: number; y: number; timer: number } | null = null;
  const letGoOfHold = () => { if (hold) win.clearTimeout(hold.timer); hold = null; };

  function down(event: PointerEvent) {
    if (!play || view.look !== "snow" || still() || choice.hidden || event.button > 0 || onControl(event.target)) return;
    const x = event.clientX, y = event.clientY;
    wake();
    if (event.pointerType === "touch") { // a finger must rest on the snow first; a swipe still scrolls the page
      if (!bankAt(x, y) && !stackAt(x, y)) return;
      hold = { x, y, timer: win.setTimeout(() => { hold = null; if (scoop(x, y)) { Object.assign(hand, { x, y, vx: 0, vy: 0, on: true }); wake(); } }, HOLD_MS) };
      return;
    }
    if (scoop(x, y)) { pointer("grabbing"); carry(x, y); event.preventDefault(); }
  }
  function up() {
    letGoOfHold();
    if (!held) return;
    const speed = Math.hypot(hand.vx, hand.vy), ball = held, quiet = now() - hand.t > 90;
    held = null;
    pointer("");
    const guided = banks.find((bank) => bank.guide?.fits);
    const aim = guided?.guide ? origin.x + guided.x + guided.guide.at : ball.x;
    for (const bank of banks) if (bank.guide) { bank.guide = null; bank.touch(); }
    ball.thrown = !quiet && speed > 260;
    if (ball.thrown) { ball.vx = clamp(hand.vx * 0.8, -820, 820); ball.vy = clamp(hand.vy * 0.8, -900, 500); }
    else {
      if (Math.abs(aim - ball.x) < 30) ball.x = aim; // let go close enough and it finds its place
      const bank = guided ?? from;
      if (bank && ball.y > origin.y + bank.y - 10) ball.y = origin.y + bank.y - 10; // picked up and let go on the spot
    }
    balls.push(ball);
    from = null;
    wake();
  }
  function click(event: MouseEvent) {
    if (!play || choice.hidden || onControl(event.target) || event.button > 0) return;
    const x = event.clientX, y = event.clientY;
    const light = lightAt(x, y, 20);
    if (light) {
      light.on = !light.on;
      if (still()) { light.glow = light.on ? 1 : 0; paint(); } else light.speed += 4;
      wake();
      return;
    }
    if (still()) return;
    const met = stackAt(x, y);
    if (met && met.stack.balls >= 3) { met.stack.hopSpeed = 125; met.stack.wagSpeed = 9; met.bank.touch(); puff(x, origin.y + met.bank.y - 6, 10, 0, -20, 50); return; }
    if (view.look !== "garden") return;
    for (const branch of branches) {
      const p = onBranch(branch, x, y), bit = branch.bitAt(p.x, p.y);
      if (bit) { bit.speed += (Math.random() < 0.5 ? -1 : 1) * 3.4; return; }
      if (branch.touches(p.x, p.y)) { for (const spot of branch.shake(p.x, p.y, 1.1)) puff(p.box.x + spot.x, p.box.y + spot.y, 5, 0, 10, 22); return; }
    }
    for (const bank of banks) if (bank.canvas.style.display !== "none" && Math.abs(x - origin.x - bank.x - bank.w + 34) < 40 && Math.abs(y - origin.y - bank.y + 10) < 26) bank.wave();
  }

  /* ---- the person's own switch ---- */

  let choiceBox: HTMLElement | null = null;
  function addChoice() {
    const box = doc.createElement("div");
    box.className = "ws ws-choice";
    box.innerHTML = `<div class="ws-choice__menu" id="wsChoiceMenu" hidden><button type="button" data-ws="pause"></button><button type="button" data-ws="hide"></button></div><button type="button" class="ws-choice__open" aria-expanded="false" aria-controls="wsChoiceMenu" aria-label="Seasonal look options">${SNOWFLAKE}</button>`;
    const menu = box.firstElementChild as HTMLElement, open = box.lastElementChild as HTMLButtonElement;
    const [pause, hide] = [...menu.children] as HTMLButtonElement[];
    const show = (on: boolean) => {
      pause.textContent = choice.paused ? "Start the movement" : "Stop the movement";
      hide.textContent = choice.hidden ? "Show the seasonal look" : "Hide the seasonal look";
      pause.hidden = choice.hidden || view.still || !!lessMotion?.matches;
      menu.hidden = !on;
      open.setAttribute("aria-expanded", String(on));
    };
    open.addEventListener("click", () => show(menu.hidden !== false));
    menu.addEventListener("click", (event) => {
      const what = (event.target as HTMLElement).dataset.ws;
      if (what) options.onChoice?.({ paused: what === "pause" ? !choice.paused : choice.paused, hidden: what === "hide" ? !choice.hidden : choice.hidden });
    });
    box.addEventListener("keydown", (event) => { if (event.key === "Escape" && menu.hidden === false) { show(false); open.focus(); } });
    show(false);
    doc.body.append(box);
    choiceBox = box;
    undo.push(() => box.remove());
  }
  /** The switch steps aside, or away, whenever a real control is under it. */
  function clearTheSwitch() {
    const box = choiceBox;
    if (!box || box.contains(doc.activeElement) || typeof doc.elementsFromPoint !== "function") return;
    for (const side of ["right", "left", "away"] as const) {
      box.dataset.side = side;
      if (side === "away") return;
      const r = boxOf(box.lastElementChild!), points = [[0.5, 0.5], [0.05, 0.05], [0.95, 0.05], [0.05, 0.95], [0.95, 0.95]];
      if (!points.some(([u, v]) => doc.elementsFromPoint(r.x + r.w * u, r.y + r.h * v).some((el) => !box.contains(el) && el.closest(CONTROL)))) return;
    }
  }

  /* ---- listening ---- */

  function listen() {
    const on = <K extends keyof WindowEventMap>(name: K, act: (event: WindowEventMap[K]) => void, opts?: AddEventListenerOptions) => {
      win.addEventListener(name, act, opts);
      undo.push(() => win.removeEventListener(name, act, opts));
    };
    let soon = 0, due = 0;
    // Asked again while one is waiting, the sooner of the two stands: a stream of
    // changes is laid as it goes, not once after it has ended.
    const lookSoon = (wait = 120) => {
      chase();
      const at = now() + wait;
      if (soon && due <= at) return;
      win.clearTimeout(soon);
      due = at;
      soon = win.setTimeout(() => { soon = 0; if (stopped) return; look(); if (still() || !frame) paint(); clearTheSwitch(); }, wait);
    };
    undo.push(() => win.clearTimeout(soon));
    if (full) {
      on("pointermove", move, { passive: false });
      on("pointerdown", down);
      on("pointerup", up);
      on("pointercancel", up);
      on("click", click);
      on("touchmove", (event) => { if (held && event.cancelable) event.preventDefault(); }, { passive: false });
      on("contextmenu", (event) => { if (held) event.preventDefault(); });
      on("blur", () => { hand.on = false; up(); });
      doc.documentElement.addEventListener("pointerleave", leave);
      doc.addEventListener("selectstart", noSelecting);
      undo.push(() => { doc.documentElement.removeEventListener("pointerleave", leave); doc.removeEventListener("selectstart", noSelecting); });
    }
    let quietened = 0;
    on("scroll", (event) => {
      const el = event.target === doc ? doc.scrollingElement : (event.target as Element);
      if (el === doc.scrollingElement || el === parts?.host) root.classList.toggle("ws-tucked", (el?.scrollTop ?? 0) > TUCK_AT);
      if (view.place === "site" || view.place === "console") findField();
      wake();
      win.clearTimeout(quietened);
      quietened = win.setTimeout(clearTheSwitch, 160);
    }, { capture: true, passive: true });
    undo.push(() => { win.clearTimeout(quietened); root.classList.remove("ws-tucked"); });
    on("resize", () => lookSoon(110));
    on("load", () => lookSoon(0));
    const seen = () => { if (doc.hidden) rest(); else wake(); };
    doc.addEventListener("visibilitychange", seen);
    // Cards fade and slide in when a page opens, and lift a little under the pointer.
    const ours = (node: Node | null): boolean => !!node && node.nodeType === 1 && (node as Element).closest(".ws, .ws-layer") !== null;
    const settled = (event: Event) => { if (!ours(event.target as Node)) lookSoon(40); };
    const setOff = (event: Event) => { if (!ours(event.target as Node)) chase(); };
    const ENDS = ["animationend", "transitionend"], STARTS = ["animationstart", "transitionrun"];
    for (const name of ENDS) doc.addEventListener(name, settled, true);
    for (const name of STARTS) doc.addEventListener(name, setOff, true);
    undo.push(() => {
      doc.removeEventListener("visibilitychange", seen);
      for (const name of ENDS) doc.removeEventListener(name, settled, true);
      for (const name of STARTS) doc.removeEventListener(name, setOff, true);
    });
    const changes = new win.MutationObserver((list) => {
      if (list.every((m) => ours(m.target) || (m.addedNodes.length + m.removedNodes.length > 0 && [...m.addedNodes, ...m.removedNodes].every((n) => ours(n) || (n.nodeType === 1 && (n as Element).classList.contains("ws")))))) return;
      if (!layer) { if (build()) start(); return; }
      lookSoon();
    });
    changes.observe(doc.body, { childList: true, subtree: true });
    undo.push(() => changes.disconnect());
    if (win.ResizeObserver) {
      const sizes = new win.ResizeObserver(() => { ride(); lookSoon(); }); // before this frame is drawn
      for (const el of [doc.body, doc.querySelector(".content"), doc.querySelector(".public-site"), doc.querySelector("#main-content")]) if (el) sizes.observe(el);
      undo.push(() => sizes.disconnect());
    }
    lessMotion?.addEventListener?.("change", again);
    undo.push(() => lessMotion?.removeEventListener?.("change", again));
    void doc.fonts?.ready.then(() => { if (!stopped) lookSoon(0); });
    const drift = win.setInterval(() => { if (!stopped && !doc.hidden && laidOn && ledgeShape() !== laidOn) lookSoon(0); }, 1000);
    undo.push(() => win.clearInterval(drift));
  }
  const leave = () => { hand.on = false; };
  const noSelecting = (event: Event) => { if (held) event.preventDefault(); };
  /** The device's own setting changed while the page was open. */
  function again() {
    rest();
    flakes = []; powder = []; balls = []; held = null;
    if (!sky && full && !still() && parts) addSky();
    look();
    seed();
    paint();
    wake();
  }
  function start() {
    touched = now();
    paint();
    clearTheSwitch();
    if (!still()) wake();
  }

  const inside: SeasonInside = {
    step, draw: paint, look, banks, branches, scenes, lights, sky: null,
    flakes: () => flakes, balls: () => balls, powder: () => powder, origin: () => origin, solid: () => solid, fits: sizeFor,
  };
  function open() {
    if (level === "off") return;
    if (full && options.onChoice) addChoice();
    if (!choice.hidden) {
      if (build()) start();
      inside.sky = sky;
      listen();
    } else {
      // Only the way back is left on the page.
      const placed = win.setTimeout(clearTheSwitch, 300);
      const onScroll = () => clearTheSwitch();
      win.addEventListener("scroll", onScroll, { capture: true, passive: true });
      undo.push(() => { win.clearTimeout(placed); win.removeEventListener("scroll", onScroll, { capture: true }); });
    }
  }
  function stop() {
    if (stopped) return;
    stopped = true;
    rest();
    letGoOfHold();
    if (root.style.cursor) root.style.cursor = "";
    for (const act of undo.reverse()) act();
  }
  try {
    open();
  } catch (reason) { // half a decoration is worse than none
    stop();
    throw reason;
  }
  return { inside, stop };
}
