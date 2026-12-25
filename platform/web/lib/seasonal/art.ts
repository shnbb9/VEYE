/* The drawings of the seasonal look. Every shape is drawn here in Veye's own
   colours, so there is no artwork to download and nothing borrowed. Each
   function takes a canvas context and draws one thing; none of them remember
   anything or read the page. */

export type Ink = CanvasRenderingContext2D;

const TAU = Math.PI * 2;
export const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
export const lerp = (from: number, to: number, t: number) => from + (to - from) * t;

/** Numbers that look random and come out the same every time, so a card keeps
 *  the shape of its snow from one visit to the next. */
export function repeatable(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const COLOUR = {
  snow: "#FFFFFF", snowEdge: "#A9C4CB", crystal: "#8FB3BC",
  pine: "#2F5524", pineMid: "#4D7A2E", pineLight: "#7A9C5A", bark: "#7A5B3C",
  leaf: "#5FC9A0", leafDark: "#2F9E7C", carrot: "#E08A3C", coal: "#34402A",
  berry: "#B3392F", berryDark: "#7E211A", gold: "#E9B949", lime: "#8DC412", warm: "#FFE9B0", sage: "#8FB77A",
};
export const BULBS = [COLOUR.gold, COLOUR.berry, COLOUR.lime, "#F6D98B"];

export function dot(c: Ink, x: number, y: number, r: number, fill: string | CanvasGradient) {
  c.beginPath();
  c.arc(x, y, Math.max(0, r), 0, TAU);
  c.fillStyle = fill;
  c.fill();
}

/* White snow on a cream page needs a cool edge, or it cannot be seen. */
export function flake(c: Ink, x: number, y: number, r: number, alpha: number, spin: number) {
  if (r <= 5) {
    c.globalAlpha = alpha * 0.55;
    dot(c, x + 0.3, y + 0.6, r + 0.9, COLOUR.snowEdge);
    c.globalAlpha = alpha;
    dot(c, x, y, r, COLOUR.snow);
    c.globalAlpha = 1;
    return;
  }
  c.save();
  c.globalAlpha = alpha;
  c.translate(x, y);
  c.rotate(spin);
  c.lineCap = "round";
  for (const [width, colour] of [[2.6, COLOUR.snow], [1.15, COLOUR.crystal]] as const) {
    c.lineWidth = width;
    c.strokeStyle = colour;
    c.beginPath();
    for (let arm = 0; arm < 6; arm++) {
      const q = (arm * TAU) / 6, ax = Math.cos(q), ay = Math.sin(q);
      c.moveTo(0, 0);
      c.lineTo(ax * r, ay * r);
      for (const side of [-1, 1]) {
        const b = q + side * 0.8;
        c.moveTo(ax * r * 0.55, ay * r * 0.55);
        c.lineTo(ax * r * 0.55 + Math.cos(b) * r * 0.34, ay * r * 0.55 + Math.sin(b) * r * 0.34);
      }
    }
    c.stroke();
  }
  c.restore();
}

export function snowball(c: Ink, x: number, y: number, r: number) {
  const shine = c.createRadialGradient(x - r * 0.35, y - r * 0.4, Math.min(1, r * 0.1), x, y, r * 1.05);
  shine.addColorStop(0, "#FFFFFF");
  shine.addColorStop(0.62, "#F6FAFA");
  shine.addColorStop(1, "#C9DCE0");
  dot(c, x, y, r, shine);
  c.lineWidth = 0.8;
  c.strokeStyle = "rgba(130,165,175,.75)";
  c.stroke();
}

/* ---- the snowman ------------------------------------------------------------
   Three balls. He wears Sprout's two leaves, so he is Veye's and nobody
   else's. `balls` is how many there are, `grow` lets the newest one settle in,
   and `dress` brings on his arms, face, scarf and leaves once there are three. */

export const BALLS = [{ y: -12, r: 13 }, { y: -30, r: 9.6 }, { y: -43.5, r: 7.6 }];
export type Snowman = { balls: number; dress: number; grow?: number; hop?: number; tilt?: number; wag?: number; squash?: number; scarf?: string };

/** How high the stack stands, before it is scaled. */
export const stackTop = (balls: number) => (balls ? -(BALLS[balls - 1].y - BALLS[balls - 1].r) : 0);

export function snowman(c: Ink, x: number, y: number, size: number, man: Snowman) {
  const dress = man.balls >= 3 ? man.dress : 0, grow = man.grow ?? 1, squash = man.squash ?? 0;
  c.save();
  c.translate(x, y - (man.hop ?? 0));
  c.rotate(man.tilt ?? 0);
  c.scale(size * (1 + squash * 0.7), size * (1 - squash * 0.85));
  const settle = (index: number) => (index === man.balls - 1 ? 0.55 + 0.45 * grow : 1);
  const ball = (index: number) => snowball(c, 0, BALLS[index].y, BALLS[index].r * settle(index));

  if (man.balls >= 1) ball(0);
  if (man.balls >= 2) ball(1);
  if (dress > 0.25) {
    c.strokeStyle = COLOUR.bark;
    c.lineWidth = 1.5;
    c.lineCap = "round";
    c.beginPath();
    for (const [from, to] of [[[-8.5, -32], [-18, -38]], [[-15, -36.2], [-17.5, -33.6]], [[8.5, -32], [18, -40]], [[15, -37.4], [19, -36.4]]]) {
      c.moveTo(from[0], from[1]);
      c.lineTo(to[0], to[1]);
    }
    c.stroke();
    dot(c, 0, -31, 1.1, COLOUR.coal);
    dot(c, 0, -27, 1.1, COLOUR.coal);
  }
  if (man.balls >= 3) ball(2);
  if (dress > 0.45) face(c);
  if (dress > 0.6) scarf(c, man.scarf ?? COLOUR.sage);
  if (dress > 0.6) leaves(c, man.wag ?? 0, clamp((dress - 0.6) / 0.4, 0, 1));
  c.restore();
}

function face(c: Ink) {
  dot(c, -2.6, -45.2, 1.05, COLOUR.coal);
  dot(c, 2.8, -45.2, 1.05, COLOUR.coal);
  c.beginPath();
  c.moveTo(-0.4, -43.6);
  c.lineTo(8.2, -42);
  c.lineTo(-0.2, -41.4);
  c.closePath();
  c.fillStyle = COLOUR.carrot;
  c.fill();
  c.beginPath();
  c.arc(0.2, -41.6, 3.4, 0.55, 2.2);
  c.strokeStyle = COLOUR.coal;
  c.lineWidth = 0.9;
  c.stroke();
}

function scarf(c: Ink, colour: string) {
  c.fillStyle = colour;
  c.beginPath();
  c.moveTo(-7.4, -38.6);
  c.quadraticCurveTo(0, -34.4, 7.4, -38.6);
  c.lineTo(7, -35.4);
  c.quadraticCurveTo(0, -31.2, -7, -35.4);
  c.closePath();
  c.fill();
  c.beginPath();
  c.moveTo(3.4, -35.2);
  c.lineTo(8.2, -34.8);
  c.lineTo(9, -25.6);
  c.lineTo(5, -25.2);
  c.closePath();
  c.fill();
  c.strokeStyle = "rgba(255,255,255,.75)";
  c.lineWidth = 0.9;
  c.beginPath();
  c.moveTo(4.9, -28);
  c.lineTo(8.8, -28.4);
  c.stroke();
}

function leaves(c: Ink, wag: number, size: number) {
  c.save();
  c.translate(0, -50.6);
  c.rotate(wag);
  c.scale(size, size);
  c.strokeStyle = COLOUR.leafDark;
  c.lineWidth = 1.3;
  c.beginPath();
  c.moveTo(0, 1);
  c.lineTo(0, -5);
  c.stroke();
  for (const side of [-1, 1]) {
    c.beginPath();
    c.moveTo(0, -4.6);
    c.bezierCurveTo(side * 2, -11.4, side * 9, -12.4, side * 11, -9.8);
    c.bezierCurveTo(side * 9, -4.4, side * 4, -2.6, 0, -4.6);
    c.fillStyle = side < 0 ? COLOUR.leafDark : COLOUR.leaf;
    c.fill();
  }
  c.restore();
}

/* ---- trees, the cabin ------------------------------------------------------- */

export type Fir = { far?: boolean; snow?: number; sway?: number; /** 0 to 1; left out, the tree has no lights. */ lights?: number; time?: number;
  /** Drawn on Veye's dark design: the far trees are a dusk green, not a pale one. */ night?: boolean };
const TREE_LIGHTS = [[-0.3, -0.1], [-0.05, -0.06], [0.26, -0.12], [-0.18, -0.26], [0.12, -0.24], [-0.2, -0.38], [0.03, -0.42], [0.17, -0.36], [-0.09, -0.56], [0.09, -0.55], [0, -0.72]];

export function fir(c: Ink, x: number, y: number, h: number, tree: Fir = {}) {
  const w = h * 0.5, snow = tree.snow ?? 1;
  c.save();
  c.translate(x, y);
  c.transform(1, 0, -(tree.sway ?? 0), 1, 0, 0);
  const dusk = tree.far && tree.night;
  c.fillStyle = dusk ? "#3E4A36" : tree.far ? "#A9B79A" : COLOUR.bark;
  c.fillRect(-h * 0.035, -h * 0.1, h * 0.07, h * 0.12);
  const greens = dusk ? ["#33472C", "#3B5133", "#435A3A"] : tree.far ? ["#BFD0B4", "#CFDDC6", "#D9E5D1"] : [COLOUR.pine, "#3C6A2A", COLOUR.pineMid];
  for (let i = 0; i < 3; i++) {
    const by = -h * (0.07 + i * 0.25), tw = w * (1 - i * 0.25), th = h * (0.44 - i * 0.02);
    const tier = () => {
      c.beginPath();
      c.moveTo(0, by - th);
      c.quadraticCurveTo(tw * 0.16, by - th * 0.42, tw * 0.52, by);
      c.quadraticCurveTo(tw * 0.26, by + h * 0.045, 0, by + h * 0.02);
      c.quadraticCurveTo(-tw * 0.26, by + h * 0.045, -tw * 0.52, by);
      c.quadraticCurveTo(-tw * 0.16, by - th * 0.42, 0, by - th);
    };
    tier();
    c.fillStyle = greens[i];
    c.fill();
    c.save();
    tier();
    c.clip();
    c.fillStyle = "rgba(20,45,15,.17)";
    c.fillRect(h * 0.02, by - th, tw, th * 1.2);
    c.restore();
    if (snow > 0.03) {
      c.beginPath();
      c.moveTo(0, by - th - 1);
      c.quadraticCurveTo(-tw * 0.15, by - th * 0.45, -tw * 0.47 * snow, by - h * 0.015);
      c.quadraticCurveTo(-tw * 0.3, by - h * 0.085, -tw * 0.17, by - h * 0.04);
      c.quadraticCurveTo(-tw * 0.05, by - h * 0.12, tw * 0.09 * snow, by - th * 0.5);
      c.quadraticCurveTo(tw * 0.05, by - th * 0.7, 0, by - th - 1);
      c.fillStyle = dusk ? "rgba(214,226,230,.45)" : tree.far ? "rgba(255,255,255,.75)" : "#F7FBFB";
      c.fill();
    }
  }
  if (tree.lights !== undefined) {
    const lit = tree.lights;
    TREE_LIGHTS.forEach(([px, py], i) => {
      const on = lit * (tree.time === undefined ? 1 : 0.72 + 0.28 * Math.sin(tree.time * 1.1 + i * 1.7));
      const lx = px * w * 1.15, ly = py * h;
      if (on > 0.05) {
        c.globalAlpha = 0.3 * on;
        dot(c, lx, ly, h * 0.05, COLOUR.warm);
      }
      c.globalAlpha = 1;
      dot(c, lx, ly, Math.max(1.3, h * 0.021), lit > 0.05 ? BULBS[i % 4] : "#C7CDB9");
    });
    star(c, 0, -h * 1.01, h * 0.075, lit);
  }
  c.restore();
}

function star(c: Ink, x: number, y: number, r: number, lit: number) {
  if (lit > 0.05) {
    c.globalAlpha = 0.35 * lit;
    dot(c, x, y, r * 1.9, COLOUR.warm);
    c.globalAlpha = 1;
  }
  c.beginPath();
  for (let i = 0; i < 10; i++) {
    const q = -Math.PI / 2 + (i * TAU) / 10, reach = i % 2 ? r * 0.45 : r;
    c.lineTo(x + Math.cos(q) * reach, y + Math.sin(q) * reach);
  }
  c.closePath();
  c.fillStyle = COLOUR.gold;
  c.fill();
  c.lineWidth = 0.7;
  c.strokeStyle = "#B98A22";
  c.stroke();
}

export function cabin(c: Ink, x: number, y: number, h: number, christmas: boolean) {
  const w = h * 1.35;
  c.fillStyle = "#A6815A";
  c.fillRect(x - w / 2, y - h * 0.58, w, h * 0.6);
  c.strokeStyle = "rgba(80,55,30,.35)";
  c.lineWidth = 1;
  for (let i = 1; i < 4; i++) {
    c.beginPath();
    c.moveTo(x - w / 2, y - h * 0.58 + i * h * 0.15);
    c.lineTo(x + w / 2, y - h * 0.58 + i * h * 0.15);
    c.stroke();
  }
  c.fillStyle = "#7E5F40";
  c.fillRect(x + w * 0.2, y - h * 1.12, w * 0.13, h * 0.34);
  c.beginPath();
  c.moveTo(x - w * 0.66, y - h * 0.54);
  c.lineTo(x, y - h * 1.08);
  c.lineTo(x + w * 0.66, y - h * 0.54);
  c.quadraticCurveTo(x + w * 0.5, y - h * 0.46, x + w * 0.4, y - h * 0.52);
  c.quadraticCurveTo(x, y - h * 0.45, x - w * 0.4, y - h * 0.52);
  c.quadraticCurveTo(x - w * 0.56, y - h * 0.45, x - w * 0.66, y - h * 0.54);
  c.fillStyle = "#FFFFFF";
  c.fill();
  c.strokeStyle = "rgba(140,172,182,.8)";
  c.stroke();
  if (christmas) {
    c.globalAlpha = 0.4;
    dot(c, x - w * 0.2, y - h * 0.26, h * 0.3, COLOUR.warm);
    c.globalAlpha = 1;
  }
  c.fillStyle = christmas ? "#FFD978" : "#DCE9EC";
  c.fillRect(x - w * 0.32, y - h * 0.4, w * 0.24, h * 0.24);
  c.strokeStyle = "#6E5236";
  c.strokeRect(x - w * 0.32, y - h * 0.4, w * 0.24, h * 0.24);
  c.fillStyle = "#5E7F45";
  c.fillRect(x + w * 0.1, y - h * 0.42, w * 0.19, h * 0.44);
  if (christmas) {
    c.beginPath();
    c.arc(x + w * 0.195, y - h * 0.28, h * 0.065, 0, TAU);
    c.strokeStyle = COLOUR.pine;
    c.lineWidth = h * 0.04;
    c.stroke();
    dot(c, x + w * 0.195, y - h * 0.205, h * 0.028, COLOUR.berry);
  }
}

/* ---- evergreens, fruit, ribbon ---------------------------------------------- */

export function needles(c: Ink, x0: number, y0: number, x1: number, y1: number, length: number, seed: number) {
  const count = Math.max(5, Math.round(Math.hypot(x1 - x0, y1 - y0) / 3.1));
  const direction = Math.atan2(y1 - y0, x1 - x0), next = repeatable(seed);
  [COLOUR.pine, COLOUR.pineMid, COLOUR.pineLight].forEach((colour, shade) => {
    c.beginPath();
    for (let i = shade; i < count; i += 3) {
      const u = i / count, x = lerp(x0, x1, u), y = lerp(y0, y1, u), l = length * (1 - u * 0.45) * (0.82 + next() * 0.3);
      for (const side of [-1, 1]) {
        const q = direction + side * (0.62 + next() * 0.22);
        c.moveTo(x, y);
        c.lineTo(x + Math.cos(q) * l, y + Math.sin(q) * l);
      }
    }
    c.strokeStyle = colour;
    c.stroke();
  });
}

export function berries(c: Ink, x: number, y: number, r: number, spots: [number, number][], red: boolean, shine = true) {
  for (const [dx, dy] of spots) {
    dot(c, x + dx, y + dy, r, red ? COLOUR.berry : "#F4F1E4");
    c.lineWidth = 0.7;
    c.strokeStyle = red ? COLOUR.berryDark : "#B4B79C";
    c.stroke();
    if (shine) dot(c, x + dx - r * 0.3, y + dy - r * 0.35, r * 0.26, "rgba(255,255,255,.9)");
  }
}

export type HangingKind = "orange" | "cone" | "bauble";
export function hanging(c: Ink, x: number, y: number, r: number, kind: HangingKind, colour: string, turn: number) {
  c.save();
  c.translate(x, y + r * 0.8);
  c.rotate(turn);
  if (kind === "orange") {
    dot(c, 0, 0, r, "#D98032");
    dot(c, 0, 0, r * 0.86, "#F7DDAE");
    for (let i = 0; i < 9; i++) {
      const q = (i * TAU) / 9 + 0.2;
      c.beginPath();
      c.moveTo(Math.cos(q) * r * 0.13, Math.sin(q) * r * 0.13);
      c.arc(0, 0, r * 0.76, q - 0.27, q + 0.27);
      c.closePath();
      c.fillStyle = i % 2 ? "#EFA145" : "#EB9437";
      c.fill();
    }
  } else if (kind === "cone") {
    for (let i = 5; i >= 0; i--) {
      const y = -r * 0.8 + i * r * 0.36, w = r * (0.42 + 0.5 * Math.sin(((i + 1) / 7) * Math.PI));
      for (let j = -1; j <= 1; j++) {
        c.beginPath();
        c.ellipse(j * w * 0.56, y, w * 0.44, r * 0.27, 0, 0, TAU);
        c.fillStyle = (i + j) % 2 ? "#8A6642" : "#74522F";
        c.fill();
      }
    }
  } else {
    const shine = c.createRadialGradient(-r * 0.35, -r * 0.4, r * 0.1, 0, 0, r);
    shine.addColorStop(0, "#FFF6DC");
    shine.addColorStop(0.35, colour);
    shine.addColorStop(1, colour);
    dot(c, 0, 0, r, shine);
    c.lineWidth = 0.8;
    c.strokeStyle = "rgba(60,40,10,.35)";
    c.stroke();
    c.fillStyle = "#B98A22";
    c.fillRect(-r * 0.2, -r * 1.18, r * 0.4, r * 0.26);
    c.beginPath();
    c.arc(0, 0, r * 0.72, 2.5, 3.8);
    c.strokeStyle = "rgba(255,255,255,.65)";
    c.lineWidth = r * 0.13;
    c.stroke();
  }
  c.restore();
}

export function bow(c: Ink, x: number, y: number, s: number) {
  c.save();
  c.translate(x, y);
  for (const side of [-1, 1]) {
    c.beginPath();
    c.moveTo(0, 0);
    c.lineTo(side * s * 0.75, s * 1.5);
    c.lineTo(side * s * 0.42, s * 1.36);
    c.lineTo(side * s * 0.3, s * 1.62);
    c.closePath();
    c.fillStyle = "#8E2A22";
    c.fill();
    c.beginPath();
    c.moveTo(0, 0);
    c.bezierCurveTo(side * s * 0.4, -s * 0.95, side * s * 1.3, -s * 0.8, side * s * 1.15, 0);
    c.bezierCurveTo(side * s * 1.1, s * 0.6, side * s * 0.4, s * 0.4, 0, 0);
    c.fillStyle = side < 0 ? COLOUR.berry : "#C24A3E";
    c.fill();
  }
  dot(c, 0, 0, s * 0.24, "#8E2A22");
  c.restore();
}

/** One bulb of the string of lights, hanging from (x, y). */
export function bulb(c: Ink, x: number, y: number, turn: number, colour: string, glow: number, on: boolean) {
  c.save();
  c.translate(x, y);
  c.rotate(turn);
  if (glow > 0.04) {
    const halo = c.createRadialGradient(0, 8, 1, 0, 8, 17);
    halo.addColorStop(0, colour);
    halo.addColorStop(1, "rgba(255,233,176,0)");
    c.globalAlpha = 0.42 * glow;
    dot(c, 0, 8, 17, halo);
    c.globalAlpha = 1;
  }
  c.fillStyle = "#3F5A30";
  c.fillRect(-1.9, 0, 3.8, 3.6);
  c.beginPath();
  c.ellipse(0, 8.2, 3.5, 5.2, 0, 0, TAU);
  c.fillStyle = on ? colour : "#D5D9C8";
  c.fill();
  c.lineWidth = 0.6;
  c.strokeStyle = "rgba(60,70,30,.4)";
  c.stroke();
  c.globalAlpha = 0.75;
  c.beginPath();
  c.ellipse(-1.1, 6.6, 0.9, 1.7, 0.2, 0, TAU);
  c.fillStyle = "#fff";
  c.fill();
  c.restore();
}
