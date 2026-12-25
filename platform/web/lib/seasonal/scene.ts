/* Snow day: a small hillside with firs, a cabin and a snowman. Tap the snow to
   set down a ball, and tap it again to build him up. Tap a tree to shake it. */

import { COLOUR, cabin, clamp, fir, flake, snowman, stackTop, type Ink } from "./art";
import type { SceneKind } from "./pages";
import { newStack, type Stack } from "./snowbank";

type Tree = { u: number; height: number; far: boolean; snow: number; lit: number; on: number; sway: number; speed: number };
type Speck = { x: number; y: number; r: number; fall: number; phase: number; once?: boolean };
type Person = Stack & { u: number };
export type SceneMood = { christmas: boolean; lively: boolean; still: boolean; play: boolean };

const MOST_PEOPLE = 4;

export class Scene {
  readonly canvas: HTMLCanvasElement;
  readonly people: Person[] = [];
  readonly trees: Tree[] = [];
  private readonly ink: Ink;
  private specks: Speck[] = [];
  private heaps: { u: number; size: number }[] = [];
  w = 0; h = 0;
  private scale = 1;

  readonly el: HTMLElement;
  readonly kind: SceneKind;
  private readonly mood: SceneMood;
  private readonly onTouch: () => void;

  constructor(doc: Document, el: HTMLElement, kind: SceneKind, mood: SceneMood, onTouch: () => void) {
    this.el = el;
    this.kind = kind;
    this.mood = mood;
    this.onTouch = onTouch;
    this.canvas = doc.createElement("canvas");
    el.replaceChildren(this.canvas);
    this.ink = this.canvas.getContext("2d")!;
    // A click, not a press: a finger that is only scrolling past builds nothing.
    this.canvas.addEventListener("click", (event) => {
      if (!mood.play) return;
      const box = this.canvas.getBoundingClientRect();
      this.touch(event.clientX - box.left, event.clientY - box.top);
    });
  }

  get visible() { return this.w > 40 && this.h > 40; }

  fit(scale: number) {
    const box = this.el.getBoundingClientRect();
    if (box.width === this.w && box.height === this.h && scale === this.scale) return;
    const first = this.w === 0;
    this.w = box.width; this.h = box.height; this.scale = scale;
    if (!this.visible) return;
    this.canvas.width = Math.round(this.w * scale);
    this.canvas.height = Math.round(this.h * scale);
    const narrow = this.w < 500;
    const trees: [number, number, boolean?][] = this.kind === "rail" ? [[0.16, 0.46], [0.33, 0.6], [0.86, 0.4, true]]
      : this.kind === "wide" ? (narrow ? [[0.16, 0.4, true], [0.3, 0.5], [0.44, 0.62], [0.92, 0.4, true]] : [[0.36, 0.34, true], [0.395, 0.5], [0.43, 0.72], [0.462, 0.56], [0.505, 0.38, true], [0.08, 0.3, true], [0.12, 0.36, true]])
        : narrow ? [[0.05, 0.2, true], [0.13, 0.15, true], [0.9, 0.16, true]] : [[0.385, 0.24, true], [0.43, 0.38], [0.47, 0.5], [0.515, 0.36], [0.565, 0.26, true], [0.605, 0.2, true], [0.95, 0.28, true]];
    this.trees.length = 0;
    for (const [u, height, far] of trees) this.trees.push({ u, height: height * this.h, far: !!far, snow: 1, lit: 1, on: 1, sway: 0, speed: 0 });
    if (first) {
      if (this.kind === "rail") this.people.push(this.person(0.66, 0.82));
      else if (this.kind === "wide") this.people.push(this.person(narrow ? 0.66 : 0.55, 1));
      else if (!narrow) this.people.push(this.person(0.665, 0.95));
    }
    const count = Math.round(clamp(this.w / 34, 6, 30) * (this.mood.lively ? 2 : 1));
    this.specks = this.mood.still ? [] : Array.from({ length: count }, () => ({ x: Math.random() * this.w, y: Math.random() * this.h, r: 0.9 + Math.random() * 1.8, fall: 9 + Math.random() * 15, phase: Math.random() * 9 }));
  }
  /** The one who is here first hops when tapped; the ones people build can be knocked down. */
  private person(u: number, size: number, balls = 3): Person { return { ...newStack(0, size, balls, balls === 3), u }; }

  /** Height of the snow at a point across, as a share of the scene. */
  private ground(u: number, layer: 0 | 1 | 2) {
    const a = u * 6.2, wide = this.kind === "wide";
    if (layer === 0) return (wide ? 0.5 : 0.54) + 0.07 * Math.sin(a * 1.15 + 0.6) + 0.03 * Math.sin(a * 2.7);
    if (layer === 1) return (wide ? 0.62 : 0.66) + 0.055 * Math.sin(a * 0.9 + 2.6) + 0.018 * Math.sin(a * 3.1 + 1);
    return (wide ? 0.74 : this.kind === "rail" ? 0.79 : 0.735) + 0.035 * Math.sin(a * 1.25 + 4.4);
  }
  /** Where somebody stands: a little into the snow, and clear of the dashboard's cards below. */
  private feet(u: number) { return this.ground(u, 2) * this.h + (this.kind === "welcome" ? -this.h * 0.02 : this.h * 0.05); }
  private base() { return this.kind === "rail" ? 0.98 : this.w < 500 ? 0.92 : 1.12; }

  touch(x: number, y: number) {
    this.onTouch();
    const { w, h, mood } = this;
    for (const man of this.people) {
      const feet = this.feet(man.u), tall = (stackTop(man.balls) + 14) * this.base() * man.size;
      if (man.falling || Math.abs(x - man.u * w) > 24 || y < feet - tall || y > feet + 16) continue;
      if (man.balls >= 3 && man.resident) { man.hopSpeed = 120; man.wagSpeed = 9; }
      else if (man.balls >= 3) man.falling = 0.01; // one ball too many: a pile of snow
      else {
        man.balls++;
        man.grow = mood.still ? 1 : 0;
        man.dress = mood.still && man.balls >= 3 ? 1 : 0;
      }
      if (mood.still) this.settle();
      return;
    }
    for (const tree of this.trees) {
      const foot = this.ground(tree.u, 1) * h;
      if (tree.far || Math.abs(x - tree.u * w) > tree.height * 0.28 || y < foot - tree.height || y > foot + 4) continue;
      if (mood.christmas) { tree.on = tree.on ? 0 : 1; if (mood.still) tree.lit = tree.on; }
      tree.speed += 0.9;
      if (tree.snow > 0.3 && !mood.still) for (let i = 0; i < 16; i++) {
        this.specks.push({ x: x + (Math.random() - 0.5) * tree.height * 0.5, y: foot - tree.height * (0.3 + Math.random() * 0.5), r: 1 + Math.random() * 1.8, fall: 60 + Math.random() * 50, phase: 0, once: true });
      }
      tree.snow = 0.12;
      return;
    }
    if (y > this.ground(x / w, 1) * h) {
      if (this.people.length >= MOST_PEOPLE) this.people.splice(this.people.findIndex((one) => !one.resident), 1);
      const man = this.person(clamp(x / w, 0.03, 0.97), 0.8 + Math.random() * 0.25, 1);
      man.grow = mood.still ? 1 : 0;
      this.people.push(man);
    }
  }
  private settle() { for (const man of this.people.filter((one) => one.falling)) { this.people.splice(this.people.indexOf(man), 1); this.heaps.push({ u: man.u, size: 1 }); } }

  step(dt: number, time: number, awake: boolean) {
    this.specks = this.specks.filter((f) => {
      f.y += f.fall * dt;
      f.x += Math.sin(time + f.phase) * 7 * dt;
      if (f.y <= this.h * 0.8) return true;
      if (f.once || !awake) return false;
      f.y = -4;
      f.x = Math.random() * this.w;
      return true;
    });
    for (const tree of this.trees) {
      tree.speed += (-tree.sway * 70 - tree.speed * 4) * dt;
      tree.sway += tree.speed * dt * 0.35;
      tree.snow = Math.min(1, tree.snow + dt * 0.012);
      tree.lit += (tree.on - tree.lit) * Math.min(1, dt * 5);
    }
    for (const man of this.people) {
      man.hopSpeed -= 420 * dt;
      man.hop = Math.max(0, man.hop + man.hopSpeed * dt);
      if (!man.hop) man.hopSpeed = Math.max(0, man.hopSpeed);
      man.wagSpeed += (-man.wag * 90 - man.wagSpeed * 5) * dt;
      man.wag += man.wagSpeed * dt;
      man.grow = Math.min(1, man.grow + dt * 5);
      if (man.balls >= 3 && man.grow >= 1) man.dress = Math.min(1, man.dress + dt * 1.6);
      if (man.falling) man.falling += dt * 4.5;
    }
    for (const man of this.people.filter((one) => one.falling >= 1)) { this.people.splice(this.people.indexOf(man), 1); this.heaps.push({ u: man.u, size: 1 }); }
    for (const heap of this.heaps) heap.size -= dt * 0.045;
    this.heaps = this.heaps.filter((heap) => heap.size > 0.05);
  }
  /** Is anything still settling, after everyone has gone quiet? */
  get busy() { return this.specks.length > 0; }

  draw(time: number) {
    if (!this.visible) return;
    const { ink: c, w, h, mood } = this, christmas = mood.christmas;
    c.setTransform(this.scale, 0, 0, this.scale, 0, 0);
    c.clearRect(0, 0, w, h);
    const roomForWords = this.kind === "wide" && w > 700;
    // On Veye's dark design the scene is the same scene at dusk: the hills
    // keep their shapes and step down to moonlit snow, so a bright white band
    // does not sit across a dark page. Read each frame, so a change of
    // appearance shows at once.
    const night = this.canvas.ownerDocument.documentElement.dataset.theme === "dark";
    for (const f of this.specks) if (f.y < h * 0.8 && !(roomForWords && f.x > w * 0.66)) flake(c, f.x, f.y, f.r, 0.9, 0);
    this.hill(0, night ? "#2C383C" : "#E6EFEF", night ? "#344246" : "#F1F6F4", 0.5);
    for (const t of this.trees) if (t.far) fir(c, t.u * w, this.ground(t.u, 0) * h + 3, t.height, { far: true, sway: t.sway, night });
    this.hill(1, night ? "#45565C" : "#F4F9F9", night ? "#3C4C52" : "#E4EEF0", 0.6);
    if (this.kind !== "rail" && w > 700) {
      const at = this.kind === "wide" ? 0.235 : 0.335;
      cabin(c, w * at, this.ground(at, 1) * h + 3, h * 0.23, christmas);
    }
    for (const t of this.trees) if (!t.far) fir(c, t.u * w, this.ground(t.u, 1) * h + 5, t.height, { snow: t.snow, sway: t.sway, lights: christmas ? t.lit : undefined, time: mood.still ? undefined : time });
    this.hill(2, night ? "#7D9198" : "#FFFFFF", night ? "#6B7F86" : "#F3F8F8", 0.62);
    for (const heap of this.heaps) this.pile(heap.u, heap.size);
    for (const man of this.people) this.stand(man, christmas);
    if (this.kind !== "rail") { // the snow melts into the page it sits on
      const melt = c.createLinearGradient(0, h * 0.84, 0, h);
      melt.addColorStop(0, "rgba(0,0,0,0)");
      melt.addColorStop(1, "rgba(0,0,0,1)");
      c.globalCompositeOperation = "destination-out";
      c.fillStyle = melt;
      c.fillRect(0, h * 0.84, w, h * 0.17);
      c.globalCompositeOperation = "source-over";
    }
  }
  private hill(layer: 0 | 1 | 2, top: string, bottom: string, line: number) {
    const { ink: c, w, h } = this, ridge = () => { for (let i = 0; i <= 60; i++) c.lineTo((i / 60) * w, this.ground(i / 60, layer) * h); };
    c.beginPath();
    c.moveTo(0, h);
    ridge();
    c.lineTo(w, h);
    c.closePath();
    const shade = c.createLinearGradient(0, h * 0.45, 0, h);
    shade.addColorStop(0, top);
    shade.addColorStop(1, bottom);
    c.fillStyle = shade;
    c.fill();
    c.beginPath();
    ridge();
    c.strokeStyle = `rgba(150,182,190,${line})`;
    c.lineWidth = 1;
    c.stroke();
  }
  private pile(u: number, size: number) {
    const { ink: c, w } = this, y = this.feet(u) + 2, r = 24 * this.base() * (0.5 + size * 0.5), tall = 15 * size;
    c.beginPath();
    c.moveTo(u * w - r, y);
    c.bezierCurveTo(u * w - r * 0.6, y - tall * 1.1, u * w - r * 0.1, y - tall * 1.5, u * w + r * 0.15, y - tall);
    c.bezierCurveTo(u * w + r * 0.45, y - tall * 1.05, u * w + r * 0.7, y - tall * 0.3, u * w + r, y);
    c.closePath();
    c.fillStyle = "#FFFFFF";
    c.fill();
    c.strokeStyle = "rgba(140,174,184,.75)";
    c.lineWidth = 1;
    c.stroke();
  }
  private stand(man: Person, christmas: boolean) {
    const { ink: c, w } = this, feet = this.feet(man.u), size = this.base() * man.size;
    c.globalAlpha = 0.28;
    c.beginPath();
    c.ellipse(man.u * w + 5, feet + 1, 15 * size, 3.2, 0, 0, Math.PI * 2);
    c.fillStyle = "#7FA3AD";
    c.fill();
    c.globalAlpha = 1;
    snowman(c, man.u * w, feet + 1, size, { balls: man.balls, dress: man.dress, grow: man.grow, hop: man.hop, wag: man.wag, squash: Math.min(1, man.falling), scarf: christmas ? COLOUR.berry : COLOUR.sage });
  }
}
