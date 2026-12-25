/* Winter garden: an evergreen branch that leans in from the top corner, with
   fruit, cones or baubles on threads. It is drawn on its own canvas at the top
   of the page, so it scrolls away with the page. */

import { COLOUR, berries, bow, clamp, dot, hanging, lerp, needles, repeatable, type HangingKind, type Ink } from "./art";

type Joint = { rest: number; angle: number; speed: number };
type Twig = { at: number; side: number; length: number; spread: number; snow: number };
type Bit = { at: number; length: number; kind: HangingKind; colour: string; r: number; angle: number; speed: number; x: number; y: number };
type Point = { x: number; y: number; q: number };
type Span = { x0: number; y0: number; x: number; y: number };

export class Branch {
  readonly canvas: HTMLCanvasElement;
  readonly width: number; readonly height: number;
  private readonly ink: Ink;
  private readonly joints: Joint[] = [];
  readonly twigs: Twig[] = [];
  readonly bits: Bit[];
  private points: Point[] = [];
  private spans: Span[] = [];
  readonly side: 1 | -1;
  private readonly k: number;
  private readonly christmas: boolean;
  private readonly length: number;
  private readonly phase: number;

  /** side 1 leans in from the left edge, -1 from the right. */
  constructor(doc: Document, side: 1 | -1, k: number, christmas: boolean) {
    this.side = side;
    this.k = k;
    this.christmas = christmas;
    const next = repeatable(side > 0 ? 77 : 41), drop = side > 0 ? 0.55 : 0.8, joints = 10;
    this.length = (side > 0 ? 270 : 215) * k;
    this.phase = next() * 9;
    for (let i = 0; i < joints; i++) this.joints.push({ rest: i ? 0.055 + drop * 0.035 : 0.1 + drop * 0.22, angle: 0, speed: 0 });
    for (let at = 1; at < joints; at++) for (const s of [-1, 1]) {
      this.twigs.push({ at, side: s, length: (1 - (at / joints) * 0.62) * (0.62 + next() * 0.3), spread: 0.62 + next() * 0.35, snow: next() < 0.72 ? 0.6 + next() * 0.4 : 0 });
    }
    const bit = (at: number, length: number, kind: HangingKind, r: number, colour = ""): Bit => ({ at, length: length * k, kind, colour, r: r * k, angle: 0, speed: 0, x: 0, y: 0 });
    this.bits = side > 0
      ? christmas ? [bit(3, 34, "bauble", 9, COLOUR.gold), bit(6, 46, "orange", 11), bit(8, 24, "bauble", 7, COLOUR.berry)] : [bit(3, 38, "orange", 11), bit(6, 26, "cone", 9)]
      : christmas ? [bit(3, 40, "bauble", 8, COLOUR.lime), bit(5, 25, "orange", 10)] : [bit(4, 30, "orange", 10)];
    this.width = Math.ceil(this.length + 40 * k);
    this.height = Math.ceil(this.length * 0.92 + 30 * k);
    this.canvas = doc.createElement("canvas");
    this.canvas.className = "ws-branch";
    this.canvas.style.width = `${this.width}px`;
    this.canvas.style.height = `${this.height}px`;
    this.ink = this.canvas.getContext("2d")!;
    this.bend();
  }

  private bend() { // the branch's points, from its hinge outwards, in this canvas's own space
    const reach = this.length / this.joints.length;
    let q = 0, last: Point = { x: this.side > 0 ? -8 : this.width + 8, y: 2, q: 0 };
    this.points = [last];
    for (const joint of this.joints) {
      q += joint.rest * 0.55 + joint.angle;
      last = { x: last.x + Math.cos(q) * reach * this.side, y: last.y + Math.sin(q) * reach, q };
      this.points.push(last);
    }
    this.spans = this.twigs.map((twig) => {
      const from = this.points[twig.at], z = (this.points[twig.at + 1] ?? from).q + twig.side * twig.spread, l = this.length * 0.25 * twig.length;
      return { x0: from.x, y0: from.y, x: from.x + Math.cos(z) * l * this.side, y: from.y + Math.sin(z) * l };
    });
    for (const bit of this.bits) {
      const from = this.points[bit.at];
      bit.x = from.x + Math.sin(bit.angle) * bit.length;
      bit.y = from.y + Math.cos(bit.angle) * bit.length;
    }
  }

  /** Push the branch at a point. Answers where snow came off. */
  shake(x: number, y: number, force: number): { x: number; y: number }[] {
    this.joints.forEach((joint, i) => {
      const d = Math.hypot(this.points[i + 1].x - x, this.points[i + 1].y - y);
      if (d < 70) joint.speed += force * (1 - d / 70);
    });
    const fallen: { x: number; y: number }[] = [];
    this.twigs.forEach((twig, i) => {
      const s = this.spans[i], mx = (s.x + s.x0) / 2, my = (s.y + s.y0) / 2;
      if (twig.snow > 0.1 && Math.hypot(mx - x, my - y) < 34) { twig.snow = 0; fallen.push({ x: mx, y: my }); }
    });
    return fallen;
  }
  bitAt(x: number, y: number) { return this.bits.find((bit) => Math.hypot(x - bit.x, y - bit.y - bit.r) < bit.r + 9); }
  touches(x: number, y: number) { return this.points.some((p) => Math.hypot(p.x - x, p.y - y) < 46); }
  middleOfTwig(i: number) { const s = this.spans[i]; return { x: (s.x + s.x0) / 2, y: (s.y + s.y0) / 2 }; }

  step(dt: number, time: number) {
    this.joints.forEach((joint, i) => {
      const breeze = Math.sin(time * 0.8 + this.phase + i * 0.5) * 0.035, pull = i ? this.joints[i - 1].speed * 0.5 : 0;
      joint.speed += (-joint.angle * 46 - joint.speed * 3.1 + pull + breeze) * dt;
      joint.angle = clamp(joint.angle + joint.speed * dt, -0.09, 0.09);
    });
    for (const twig of this.twigs) if (twig.snow < 0.55) twig.snow += dt * 0.012;
    for (const bit of this.bits) {
      bit.speed += (-Math.sin(bit.angle) * 26 - bit.speed * 0.7) * dt - this.joints[bit.at].speed * 0.16;
      bit.angle = clamp(bit.angle + bit.speed * dt, -1, 1);
    }
    this.bend();
  }

  /** `clear` lists boxes the branch must stay behind, in this canvas's space. */
  draw(scale: number, clear: { x: number; y: number; w: number; h: number }[]) {
    const c = this.ink, k = this.k, wide = Math.round(this.width * scale), high = Math.round(this.height * scale);
    if (this.canvas.width !== wide || this.canvas.height !== high) { this.canvas.width = wide; this.canvas.height = high; }
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, this.width, this.height);
    c.save();
    keepBehind(c, this.width, this.height, clear);
    c.lineCap = "round";
    c.lineJoin = "round";
    c.beginPath();
    this.points.slice(0, -1).forEach((p, i) => (i ? c.lineTo(p.x, p.y) : c.moveTo(p.x, p.y)));
    c.strokeStyle = COLOUR.bark;
    c.lineWidth = 3.2 * k;
    c.stroke();
    c.lineWidth = 1.35 * k;
    this.spans.forEach((s, i) => needles(c, s.x0, s.y0, s.x, s.y, 10 * k, i * 13 + 5));
    for (let i = 3; i < this.points.length; i++) needles(c, this.points[i - 1].x, this.points[i - 1].y, this.points[i].x, this.points[i].y, 11 * k, i * 31);
    this.twigs.forEach((twig, i) => this.snowOn(c, twig, this.spans[i], i));
    for (const i of [2, 5, 7]) berries(c, this.points[i].x, this.points[i].y, 3.7 * k, [[-5 * k, 3.75 * k], [3.75 * k, 6.25 * k], [0, -2.5 * k]], this.christmas);
    for (const bit of this.bits) {
      const from = this.points[bit.at];
      c.beginPath();
      c.moveTo(from.x, from.y);
      c.lineTo(bit.x, bit.y);
      c.strokeStyle = this.christmas ? "#A98B45" : "#9A8767";
      c.lineWidth = 1;
      c.stroke();
      hanging(c, bit.x, bit.y, bit.r, bit.kind, bit.colour, -bit.angle * 0.7);
    }
    if (this.christmas) bow(c, this.points[1].x + 9 * this.side * k, this.points[1].y + 7 * k, 14 * k);
    c.restore();
  }

  private snowOn(c: Ink, twig: Twig, s: Span, i: number) { // uneven clumps: thick above, a dusting below
    if (twig.snow < 0.06) return;
    const next = repeatable(i * 17 + 3), upper = twig.side < 0, much = (upper ? 1 : 0.5) * twig.snow * this.k, clumps = upper ? 5 : 3;
    const spots = Array.from({ length: clumps }, (_, n) => {
      const u = (upper ? 0.3 : 0.36) + ((n + next() * 0.5) / clumps) * (upper ? 0.66 : 0.5);
      return { x: lerp(s.x0, s.x, u), y: lerp(s.y0, s.y, u) - (upper ? 2.2 : 1.6) * this.k, r: (1.9 + next() * 2.1) * much * (1.15 - u * 0.5) };
    });
    for (const p of spots) dot(c, p.x + 0.3, p.y + 1, p.r + 0.7, "rgba(140,172,182,.75)");
    for (const p of spots) dot(c, p.x, p.y, p.r, COLOUR.snow);
  }
}

/** Everything drawn after this shows only where no box is. */
export function keepBehind(c: Ink, width: number, height: number, boxes: { x: number; y: number; w: number; h: number }[]) {
  for (const box of boxes) {
    if (box.x > width || box.y > height || box.x + box.w < 0 || box.y + box.h < 0) continue;
    c.beginPath();
    c.rect(0, 0, width, height);
    c.rect(box.x, box.y, box.w, box.h);
    c.clip("evenodd");
  }
}
