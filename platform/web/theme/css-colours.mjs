/* A small CSS reader for the dark-theme generator (theme/build.mjs).

   Enough of CSS to re-emit colour declarations faithfully: comments, strings
   and url() are opaque; at-rules with blocks (@media, @supports, @container,
   @layer) nest; @keyframes and @font-face are kept whole and never re-emitted.
   No CSS nesting is supported, and a nested rule throws rather than being
   misread. Plus the colour arithmetic the generator and its test need:
   parsing literals, OKLCH, and WCAG contrast. */

/* ---- parsing ------------------------------------------------------------- */

function skipComment(text, i) {
  const end = text.indexOf("*/", i + 2);
  if (end === -1) throw new Error(`unclosed comment at ${i}`);
  return end + 2;
}

function skipString(text, i) {
  const quote = text[i];
  let j = i + 1;
  while (j < text.length && text[j] !== quote) j += text[j] === "\\" ? 2 : 1;
  return j + 1;
}

/** Read from `i` until one of `stops` at depth 0; returns [text, index of stop]. */
function readUntil(text, i, stops) {
  let depth = 0;
  let out = "";
  while (i < text.length) {
    const c = text[i];
    if (c === "/" && text[i + 1] === "*") { i = skipComment(text, i); out += " "; continue; }
    if (c === '"' || c === "'") { const j = skipString(text, i); out += text.slice(i, j); i = j; continue; }
    if (c === "(") depth += 1;
    if (c === ")") depth -= 1;
    if (depth === 0 && stops.includes(c)) return [out, i];
    out += c;
    i += 1;
  }
  return [out, i];
}

const BLOCK_AT = /^@(media|supports|container|layer|document|-moz-document)\b/i;

/** Parse a stylesheet into nodes:
 *   { type: "rule", selector, decls: [{ prop, value, important }] }
 *   { type: "at", prelude, children }      (conditional group rules)
 *   { type: "opaque", prelude }            (@keyframes, @font-face, @page …)
 *   { type: "statement", text }            (@import, @charset …) */
export function parseCss(text) {
  let i = 0;
  function nodes(untilClose) {
    const out = [];
    while (i < text.length) {
      while (i < text.length && /\s/.test(text[i])) i += 1;
      if (text[i] === "/" && text[i + 1] === "*") { i = skipComment(text, i); continue; }
      if (i >= text.length) break;
      if (text[i] === "}") {
        if (!untilClose) throw new Error(`unexpected } at ${i}`);
        i += 1;
        return out;
      }
      const [prelude, stop] = readUntil(text, i, "{;}");
      const head = prelude.trim();
      if (text[stop] === ";") { out.push({ type: "statement", text: head }); i = stop + 1; continue; }
      if (text[stop] === "}" || stop >= text.length) throw new Error(`malformed CSS near ${i}: ${head.slice(0, 60)}`);
      i = stop + 1;
      if (head.startsWith("@")) {
        if (BLOCK_AT.test(head)) { out.push({ type: "at", prelude: head, children: nodes(true) }); continue; }
        // Opaque: skip the balanced block.
        let depth = 1;
        while (i < text.length && depth > 0) {
          const c = text[i];
          if (c === "/" && text[i + 1] === "*") { i = skipComment(text, i); continue; }
          if (c === '"' || c === "'") { i = skipString(text, i); continue; }
          if (c === "{") depth += 1;
          if (c === "}") depth -= 1;
          i += 1;
        }
        out.push({ type: "opaque", prelude: head });
        continue;
      }
      out.push({ type: "rule", selector: head.replace(/\s+/g, " "), decls: declarations() });
    }
    if (untilClose) throw new Error("unclosed block");
    return out;
  }
  function declarations() {
    const decls = [];
    while (i < text.length) {
      const [raw, stop] = readUntil(text, i, ";{}");
      if (text[stop] === "{") throw new Error(`nested rule (CSS nesting) is not supported near ${i}`);
      const body = raw.trim();
      i = stop + 1;
      if (body) {
        const colon = body.indexOf(":");
        if (colon > 0) {
          const prop = body.slice(0, colon).trim();
          let value = body.slice(colon + 1).trim();
          let important = false;
          const bang = value.match(/\s*!\s*important\s*$/i);
          if (bang) { important = true; value = value.slice(0, bang.index).trim(); }
          decls.push({ prop, value, important });
        }
      }
      if (text[stop] === "}" || stop >= text.length) break;
    }
    return decls;
  }
  return nodes(false);
}

/** Split on top-level commas (selector lists). */
export function splitTop(text) {
  const parts = [];
  let depth = 0, start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (c === '"' || c === "'") { i = skipString(text, i) - 1; continue; }
    if (c === "(" || c === "[") depth += 1;
    if (c === ")" || c === "]") depth -= 1;
    if (c === "," && depth === 0) { parts.push(text.slice(start, i).trim()); start = i + 1; }
  }
  parts.push(text.slice(start).trim());
  return parts.filter(Boolean);
}

/* ---- colour literals ----------------------------------------------------- */

const NAMED = { white: [255, 255, 255, 1], black: [0, 0, 0, 1] };
const LITERAL = /#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{4}\b|#[0-9a-fA-F]{3}\b|rgba?\([^()]*\)|\b(?:white|black)\b/gi;

export function parseColour(literal) {
  const s = literal.trim().toLowerCase();
  if (NAMED[s]) return [...NAMED[s]];
  if (s.startsWith("#")) {
    let h = s.slice(1);
    if (h.length === 3 || h.length === 4) h = [...h].map((c) => c + c).join("");
    const a = h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1;
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16), a];
  }
  const inner = s.slice(s.indexOf("(") + 1, s.lastIndexOf(")")).trim();
  const parts = inner.split(/[\s,/]+/).filter(Boolean);
  const channel = (p) => (p.endsWith("%") ? Math.round(parseFloat(p) * 2.55) : Math.round(parseFloat(p)));
  const alpha = parts.length > 3 ? (parts[3].endsWith("%") ? parseFloat(parts[3]) / 100 : parseFloat(parts[3])) : 1;
  return [channel(parts[0]), channel(parts[1]), channel(parts[2]), alpha];
}

export function colourKey([r, g, b, a]) {
  const hex = [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("");
  if (a >= 1) return hex;
  return `${hex}-${String(Math.round(a * 1000) / 1000).replace(/^0?\./, "")}`;
}

export function formatColour([r, g, b, a = 1]) {
  if (a >= 1) return "#" + [r, g, b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("").toUpperCase();
  return `rgba(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)}, ${+a.toFixed(3)})`;
}

/** Replace every colour literal in a declaration value (not inside url() or
 *  strings) with what `map(rgba, literal)` returns. Returns [value, count]. */
export function mapLiterals(value, map) {
  let out = "";
  let count = 0;
  let i = 0;
  while (i < value.length) {
    const c = value[i];
    if (c === '"' || c === "'") { const j = skipString(value, i); out += value.slice(i, j); i = j; continue; }
    if (/^url\(/i.test(value.slice(i, i + 4))) { const j = value.indexOf(")", i) + 1; out += value.slice(i, j); i = j; continue; }
    LITERAL.lastIndex = i;
    const m = LITERAL.exec(value);
    const prev = value[i - 1] ?? " ";
    if (m && m.index === i && !/[\w-]/.test(prev) && !(m[0].startsWith("#") && /[\w]/.test(value[m.index + m[0].length] ?? " "))) {
      out += map(parseColour(m[0]), m[0]);
      count += 1;
      i += m[0].length;
      continue;
    }
    out += c;
    i += 1;
  }
  return [out, count];
}

export const hasLiteral = (value) => mapLiterals(value, (_, lit) => lit)[1] > 0;

/* ---- OKLCH and contrast ---------------------------------------------------- */

const toLinear = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
const fromLinear = (v) => 255 * (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);

export function toOklch([r, g, b]) {
  const [lr, lg, lb] = [r, g, b].map(toLinear);
  const l = Math.cbrt(0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb);
  const m = Math.cbrt(0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb);
  const s = Math.cbrt(0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb);
  const L = 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s;
  const A = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  const C = Math.hypot(A, B);
  let h = (Math.atan2(B, A) * 180) / Math.PI;
  if (h < 0) h += 360;
  return [L, C, h];
}

function oklchToLinear([L, C, h]) {
  const A = C * Math.cos((h * Math.PI) / 180);
  const B = C * Math.sin((h * Math.PI) / 180);
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3;
  const m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3;
  const s = (L - 0.0894841775 * A - 1.291485548 * B) ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
}

/** OKLCH to sRGB, reducing chroma until the colour is displayable. */
export function fromOklch([L, C, h]) {
  let c = C;
  for (let step = 0; step < 40; step += 1) {
    const lin = oklchToLinear([L, c, h]);
    if (lin.every((v) => v >= -0.0005 && v <= 1.0005)) return lin.map((v) => Math.min(255, Math.max(0, Math.round(fromLinear(Math.min(1, Math.max(0, v)))))));
    c *= 0.9;
  }
  return oklchToLinear([L, 0, h]).map((v) => Math.min(255, Math.max(0, Math.round(fromLinear(Math.min(1, Math.max(0, v)))))));
}

export function luminance([r, g, b]) {
  const [lr, lg, lb] = [r, g, b].map(toLinear);
  return 0.2126 * lr + 0.7152 * lg + 0.0722 * lb;
}

export function contrast(a, b) {
  const la = luminance(a), lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** A translucent colour as it shows over an opaque one. */
export function over([r, g, b, a = 1], [R, G, B]) {
  return [r * a + R * (1 - a), g * a + G * (1 - a), b * a + B * (1 - a), 1].map((v, k) => (k < 3 ? Math.round(v) : v));
}

export const hex = (value) => parseColour(value);
