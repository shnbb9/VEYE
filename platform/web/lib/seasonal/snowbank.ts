/* The snow on top of one card, with whatever stands on it.

   Each bank is its own small canvas in a layer that scrolls with the page, so
   the browser moves it together with the card. (The mock-up drew all of it on
   one sheet over the window and chased the scroll, which is why the snow came
   away from the cards.) Positions here are measured from the card's own
   top left corner. */

import { COLOUR, berries, clamp, fir, lerp, needles, repeatable, snowman, stackTop, type Ink } from "./art";

const COLUMN = 6, SIDE = 26, FOOT = 14, LOW_HEAD = 34, DEEPEST = 28;

/** One, two or three snowballs. Three make a snowman. */
export type Stack = {
  at: number; size: number; balls: number; dress: number; grow: number;
  hop: number; hopSpeed: number; wag: number; wagSpeed: number; tilt: number; tiltSpeed: number;
  falling: number;
  /** The snowman who lives here comes back after he has been knocked down. */
  resident: boolean;
};
export type LittleTree = { at: number; height: number };
export type BankLook = { christmas: boolean; small: boolean; trim: "snow" | "sprig" };

export const newStack = (at: number, size: number, balls: number, resident = false): Stack => ({
  at, size, balls, resident, dress: balls >= 3 ? 1 : 0, grow: 1, hop: 0, hopSpeed: 0, wag: 0, wagSpeed: 0, tilt: 0, tiltSpeed: 0, falling: 0,
});

export class Snowbank {
  x = 0; y = 0; w = 0;
  stacks: Stack[] = [];
  trees: LittleTree[] = [];
  /** Where a held snowball would land, or null. */
  guide: { at: number; size: number; fits: boolean } | null = null;
  readonly canvas: HTMLCanvasElement;
  private readonly ink: Ink;
  private heights: number[] = [];
  private rest: number[] = [];
  private lumps: { x: number; drop: number }[] = [];
  private changed = true;
  private stir = 0;
  private head = 0; private scale = 0; private wide = 0;
  private sprigWag = 0; private sprigSpeed = 0;

  readonly el: HTMLElement;
  private readonly seed: number;

  constructor(doc: Document, el: HTMLElement, seed: number) {
    this.el = el;
    this.seed = seed;
    this.canvas = doc.createElement("canvas");
    this.canvas.className = "ws-bank";
    this.ink = this.canvas.getContext("2d")!;
  }

  /** Follow the card. Its snow is shaped once for its width, then kept. */
  place(x: number, y: number, w: number, depth: number, settled: boolean) {
    this.x = x; this.y = y;
    this.pin(x, y, w);
    if (Math.abs(w - this.w) <= 1) return;
    this.w = w;
    const columns = Math.max(6, Math.ceil(w / COLUMN) + 1), next = repeatable(this.seed), a = next() * 9, b = next() * 9;
    const amount = depth * (w < 180 ? 0.72 : 1);
    this.rest = Array.from({ length: columns }, (_, i) => {
      const along = (i / (columns - 1)) * w, end = Math.min(1, Math.min(along, w - along) / 22);
      return amount * Math.sin((end * Math.PI) / 2) * (0.62 + 0.27 * Math.sin(along / 83 + a) + 0.11 * Math.sin(along / 31 + b));
    });
    this.heights = this.rest.map((v) => v * (settled ? 1 : 0.85));
    this.lumps = [{ x: 1, drop: 0 }];
    for (let at = 1; at < w - 1;) {
      at = Math.min(w - 1, at + 16 + next() * 46);
      if (w - 1 - at < 14) at = w - 1;
      this.lumps.push({ x: at, drop: 2 + next() * 3.6 });
    }
    this.changed = true;
  }

  /** Sit on the card where it is now, drawn or not. The canvas used to move only
   *  when it was redrawn, and only a card in view is redrawn: one that a
   *  narrower page pushed out of view left its snow behind, across whatever
   *  came there instead (28 Dec 2026). Between two drawings the picture is
   *  stretched to the card's width, so it never hangs over the edge. */
  pin(x: number, y: number, w: number) {
    const stretch = this.wide > 0 ? w / this.wide : 1, style = this.canvas.style;
    if (!this.wide) { style.width = `${w + SIDE * 2}px`; style.height = `${LOW_HEAD + FOOT}px`; } // not drawn yet: blank, and already its own size
    style.left = `${x - SIDE}px`;
    style.top = `${y - (this.head || LOW_HEAD)}px`;
    style.transformOrigin = `${SIDE}px 0`;
    style.transform = Math.abs(w - this.wide) <= 1 || !this.wide ? "" : `scaleX(${stretch})`;
  }

  touch() { this.changed = true; }
  depthAt(at: number) { return this.heights[clamp(Math.round(at / COLUMN), 0, this.heights.length - 1)] ?? 0; }
  /** Is this point on the snow? A little above it counts, a little below too. */
  holds(at: number, y: number, up = 20, down = 7) { return at > 4 && at < this.w - 4 && y > -up && y < down; }

  /** Take snow away around a spot. Answers how much came off. */
  dig(at: number, amount: number, reach = 24): number {
    let taken = 0;
    this.near(at, reach, (i, share) => {
      const off = Math.min(this.heights[i], amount * share);
      this.heights[i] -= off;
      taken += off;
    });
    return taken;
  }
  heap(at: number, amount: number, reach = 16) {
    this.near(at, reach, (i, share) => { this.heights[i] = Math.min(this.heights[i] + amount * share, Math.max(DEEPEST, this.heights[i])); });
  }
  private near(at: number, reach: number, act: (column: number, share: number) => void) {
    const first = Math.max(0, Math.floor((at - reach) / COLUMN)), last = Math.min(this.heights.length - 1, Math.ceil((at + reach) / COLUMN));
    for (let i = first; i <= last; i++) {
      const share = 1 - Math.abs(i * COLUMN - at) / reach;
      if (share > 0) act(i, share);
    }
    this.changed = true;
  }
  wave() { this.sprigSpeed = 3; }

  /** The stack under a point, if there is one. */
  stackAt(at: number, y: number, margin = 4): Stack | undefined {
    return this.stacks.find((s) => !s.falling && Math.abs(at - s.at) < 15 * s.size + margin && y < 4 && y > -(stackTop(s.balls) + 6) * s.size - margin);
  }
  /** Three balls and one more: he tumbles into a pile of loose snow. */
  topple(stack: Stack) { if (!stack.falling) stack.falling = 0.01; this.changed = true; }

  step(dt: number) {
    for (let i = 0; i < this.heights.length; i++) {
      const gap = this.rest[i] - this.heights[i];
      // New snow gathers slowly; a pile sinks more slowly still, so it can be used again.
      let move = gap > 0 ? Math.min(gap, 0.55 * dt) : gap * 0.07 * dt;
      if (i > 0) {
        const lean = this.heights[i - 1] - this.heights[i];
        if (Math.abs(lean) > 2.4) move += lean * 0.03;
      }
      this.heights[i] += move;
      this.stir += Math.abs(move);
    }
    if (this.stir > 3) { this.stir = 0; this.changed = true; }
    for (const s of this.stacks) {
      const moving = s.hop || s.hopSpeed > 0 || s.grow < 1 || s.falling || (s.balls >= 3 && s.dress < 1) || Math.abs(s.wag) + Math.abs(s.wagSpeed) + Math.abs(s.tilt) + Math.abs(s.tiltSpeed) > 0.01;
      if (!moving) continue;
      this.changed = true;
      s.hopSpeed -= 420 * dt;
      s.hop = Math.max(0, s.hop + s.hopSpeed * dt);
      if (!s.hop) s.hopSpeed = Math.max(0, s.hopSpeed);
      s.wagSpeed += (-s.wag * 90 - s.wagSpeed * 5) * dt;
      s.wag += s.wagSpeed * dt;
      s.tiltSpeed += (-s.tilt * 130 - s.tiltSpeed * 7) * dt;
      s.tilt += s.tiltSpeed * dt;
      s.grow = Math.min(1, s.grow + dt * 5);
      if (s.balls >= 3 && s.grow >= 1) s.dress = Math.min(1, s.dress + dt * 1.6);
      if (s.falling) s.falling += dt * 4.5;
    }
    for (const s of this.stacks.filter((one) => one.falling >= 1)) {
      this.stacks.splice(this.stacks.indexOf(s), 1);
      this.heap(s.at, 19 * s.size, 40 * s.size);
    }
    if (this.sprigWag || this.sprigSpeed) {
      this.sprigSpeed += (-this.sprigWag * 80 - this.sprigSpeed * 4) * dt;
      this.sprigWag += this.sprigSpeed * dt;
      if (Math.abs(this.sprigWag) + Math.abs(this.sprigSpeed) < 0.004) this.sprigWag = this.sprigSpeed = 0;
      this.changed = true;
    }
  }

  draw(look: BankLook, scale: number) {
    if (!this.changed || this.w < 20) return;
    this.changed = false;
    this.fit(scale, look);
    const c = this.ink;
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, this.w + SIDE * 2, this.head + FOOT);
    c.translate(SIDE, this.head);
    if (look.trim === "sprig") { this.sprig(c, look); return; }
    for (const tree of this.trees) fir(c, tree.at, 3, tree.height);
    this.bank(c);
    for (const s of this.stacks) {
      const sunk = Math.min(7, this.depthAt(s.at) * 0.55);
      snowman(c, s.at, 1 - sunk, s.size, {
        balls: s.balls, dress: s.dress, grow: s.grow, hop: s.hop, wag: s.wag, tilt: s.tilt, squash: Math.min(1, s.falling),
        scarf: look.christmas ? COLOUR.berry : COLOUR.sage,
      });
    }
    if (this.guide) this.landing(c, this.guide);
  }

  /** The canvas is only as tall as what stands on it. */
  private fit(scale: number, look: BankLook) {
    const tallest = Math.max(0, ...this.stacks.map((s) => (stackTop(3) + 16) * s.size + 20), ...this.trees.map((t) => t.height + 6), this.guide ? 86 * this.guide.size : 0);
    const head = look.trim === "sprig" ? 46 : Math.max(LOW_HEAD, Math.ceil(tallest / 10) * 10);
    if (head !== this.head || scale !== this.scale || this.w !== this.wide) {
      this.head = head; this.scale = scale; this.wide = this.w;
      this.canvas.width = Math.round((this.w + SIDE * 2) * scale);
      this.canvas.height = Math.round((head + FOOT) * scale);
      this.canvas.style.width = `${this.w + SIDE * 2}px`;
      this.canvas.style.height = `${head + FOOT}px`;
    }
    this.pin(this.x, this.y, this.w);
  }

  private outline(c: Ink, dy: number) { // a rounded bank above, soft uneven lumps over the edge
    const n = this.heights.length, w = this.w, top = (i: number) => 2 - this.heights[i] + dy, across = (i: number) => Math.min(i * COLUMN, w);
    c.beginPath();
    c.moveTo(1, 3 + dy);
    c.quadraticCurveTo(1, top(1), (across(1) + across(2)) / 2, (top(1) + top(2)) / 2);
    for (let i = 2; i < n - 2; i++) c.quadraticCurveTo(across(i), top(i), (across(i) + across(i + 1)) / 2, (top(i) + top(i + 1)) / 2);
    c.quadraticCurveTo(w - 1, top(n - 2), w - 1, 3 + dy);
    for (let k = this.lumps.length - 1; k > 0; k--) {
      const right = this.lumps[k], left = this.lumps[k - 1], span = right.x - left.x;
      const drop = Math.min(right.drop, this.depthAt((right.x + left.x) / 2) * 0.55);
      c.bezierCurveTo(right.x - span * 0.18, 3 + drop + dy, left.x + span * 0.18, 3 + drop + dy, left.x, 2 + dy);
    }
    c.closePath();
  }
  private bank(c: Ink) {
    this.outline(c, 2.2);
    c.fillStyle = "rgba(96,132,142,.2)";
    c.fill();
    this.outline(c, 0);
    const shade = c.createLinearGradient(0, -18, 0, 8);
    shade.addColorStop(0, "#FFFFFF");
    shade.addColorStop(0.6, "#FAFDFD");
    shade.addColorStop(1, "#D3E3E7");
    c.fillStyle = shade;
    c.fill();
    c.lineWidth = 0.9;
    c.strokeStyle = "rgba(140,174,184,.42)";
    c.stroke();
  }
  /* A soft ring where the ball would go: solid if it can stay there. */
  private landing(c: Ink, guide: NonNullable<Snowbank["guide"]>) {
    const under = this.stacks.find((s) => Math.abs(s.at - guide.at) < 2 && !s.falling);
    const y = under ? -stackTop(under.balls) * under.size : -this.depthAt(guide.at);
    c.beginPath();
    c.ellipse(guide.at, y, 12 * guide.size, 3.6, 0, 0, Math.PI * 2);
    c.setLineDash(guide.fits ? [] : [3, 4]);
    c.lineWidth = 1.6;
    c.strokeStyle = guide.fits ? "rgba(47,158,124,.85)" : "rgba(120,150,160,.7)";
    c.stroke();
    c.setLineDash([]);
  }
  private sprig(c: Ink, look: BankLook) { // Winter garden: evergreen pinned to the corner of a card
    const k = look.small ? 0.72 : 1.1, at = this.w - 34 * k;
    c.lineCap = "round";
    c.lineWidth = 1.3 * k;
    for (const [q, length] of [[-2.75, 46], [-2.35, 32], [-0.45, 30], [-0.95, 24]]) {
      const z = q + this.sprigWag;
      needles(c, at, 1, at + Math.cos(z) * length * k, 1 + Math.sin(z) * length * k * 0.72, 9 * k, Math.round(length));
    }
    berries(c, at, 1, 3.8 * k, [[-4 * k, -3 * k], [4 * k, -3 * k], [0, -9 * k]], look.christmas, false);
  }
}

/** The snow a ball has rolled up, as its size. */
export const ballSize = (rolled: number) => lerp(6.5, 13, clamp(rolled / 60, 0, 1));
