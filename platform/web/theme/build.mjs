/* Builds the dark theme sheets from the approved light ones.

       node theme/build.mjs           write public/theme/*-dark.css
       node theme/build.mjs --check   exit 1 if any sheet is out of date

   Why generated, and why a separate sheet: the light design is client-approved
   and must not move by a pixel, the member dashboard sheet is the prototype's
   own (copied verbatim, "do not edit here"), and every console sheet must stay
   byte-identical to the console prototype's. So nothing in them changes.
   Instead each rule that paints a colour is written again, under
   html[data-theme="dark"], with the dark colour (theme/palette.mjs says which).

   Keeping the cascade: the prefix adds the same specificity (0,1,1) to every
   re-written rule, and the rules keep their order, so among themselves they
   win and lose exactly as the light ones do. A declaration that sets a
   colour-carrying property WITHOUT a literal (`background: transparent`,
   `color: inherit`, a shorthand that resets one) is written again too,
   unchanged, whenever its property family is re-written anywhere on the
   surface — otherwise a light rule that won by specificity would lose to a
   prefixed one. Shorthands are kept with their longhands (all of background-*,
   all of border-* but the radii) for the same reason. */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { colourKey, formatColour, mapLiterals, parseColour, parseCss, splitTop } from "./css-colours.mjs";
import { SURFACES, autoDark } from "./palette.mjs";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const DARK = 'html[data-theme="dark"]';

const FG = new Set(["color", "fill", "stroke", "caret-color", "accent-color", "-webkit-text-fill-color", "-webkit-text-stroke-color", "-webkit-text-stroke", "scrollbar-color", "-webkit-tap-highlight-color"]);
const SH = new Set(["box-shadow", "-webkit-box-shadow", "text-shadow", "filter"]);

/** [family, role] for a property, or null when it carries no colour. */
export function classify(prop) {
  const p = prop.toLowerCase();
  if (p.startsWith("--")) return [p, "var"];
  if (p === "background" || p.startsWith("background-")) return ["background", "bg"];
  if (p.startsWith("border") && !/radius|collapse|spacing/.test(p)) return ["border", "ln"];
  if (p.startsWith("outline")) return ["outline", "ln"];
  if (p.startsWith("column-rule")) return ["column-rule", "ln"];
  if (p.startsWith("text-decoration")) return ["text-decoration", "fg"];
  if (FG.has(p)) return [p, "fg"];
  if (SH.has(p)) return [p, "sh"];
  return null;
}

function prefix(selector) {
  return splitTop(selector).map((one) => {
    if (one.startsWith(":root")) return DARK + one.slice(5);
    if (/^html(?![\w-])/.test(one)) return DARK + one.slice(4);
    return `${DARK} ${one}`;
  }).join(",\n");
}

function flatten(nodes, ctx, source, out) {
  for (const node of nodes) {
    if (node.type === "at") flatten(node.children, [...ctx, node.prelude], source, out);
    else if (node.type === "rule") out.push({ ctx, selector: node.selector, decls: node.decls, source });
  }
  return out;
}

const VAR_REF = /var\(\s*(--[\w-]+)/g;

/** How one declaration is written in dark, or null when it is not re-written. */
function darken(decl, role, config, keepText, usage, light, kept) {
  if (kept) return role === "var" ? null : decl.value;
  if (role === "var") {
    const name = decl.prop;
    if (name in config.vars) return config.vars[name];
    const inferred = usage[name] ?? "bg";
    const [value, count] = mapLiterals(decl.value, (rgba) => pick(rgba, inferred, config, false));
    return count ? value : null;
  }
  let value = decl.value;
  let changed = false;
  // Words on a background that stays as it is keep their light colour, even
  // when that colour comes from a token that changes in dark.
  if (keepText && role === "fg") {
    value = value.replace(/var\(\s*(--[\w-]+)\s*\)/g, (whole, name) => {
      if (!(name in config.vars) || !(name in light)) return whole;
      changed = true;
      return light[name];
    });
  }
  // A token used in a role other than its usual one.
  value = value.replace(/var\(\s*(--[\w-]+)\s*(,[^()]*(?:\([^()]*\)[^()]*)*)?\)/g, (whole, name) => {
    const swap = config.varRoles[`${role}:${name}`];
    if (swap === undefined) return whole;
    changed = true;
    return swap;
  });
  const [mapped, count] = mapLiterals(value, (rgba) => pick(rgba, role, config, keepText));
  if (count) changed = true;
  return changed ? mapped : value;
}

function pick(rgba, role, config, keepText) {
  const key = `${role}:${colourKey(rgba)}`;
  if (keepText && role === "fg") return formatColour(rgba);
  if (key in config.literals) return config.literals[key];
  return autoDark(rgba, role);
}

/** Whether a rule paints a background that stays as it is in dark (a lime or
 *  status fill, a dark-green band): its text then keeps its colour too. */
function keepsBackground(rule, config, light) {
  let kept = false;
  const same = (a, b) => a.trim().toUpperCase() === b.trim().toUpperCase();
  for (const decl of rule.decls) {
    const kind = classify(decl.prop);
    if (!kind || kind[1] !== "bg") continue;
    mapLiterals(decl.value, (rgba, literal) => {
      const key = `bg:${colourKey(rgba)}`;
      const dark = key in config.literals ? config.literals[key] : autoDark(rgba, "bg");
      if (rgba[3] >= 1 && same(dark, formatColour(rgba))) kept = true;
      return literal;
    });
    for (const m of decl.value.matchAll(VAR_REF)) {
      const name = m[1];
      if (config.varRoles[`bg:${name}`] !== undefined || !(name in light)) continue;
      const lightValue = light[name];
      if (!/^(#[0-9a-f]{3,8}|rgba?\([^()]*\))$/i.test(lightValue)) continue;
      const rgba = parseColour(lightValue);
      const dark = name in config.vars ? config.vars[name] : autoDark(rgba, "bg");
      if (rgba[3] >= 1 && /^#|^rgb/i.test(dark) && same(formatColour(parseColour(dark)), formatColour(rgba))) kept = true;
    }
  }
  return kept;
}

/** The light value of every custom property set on the root (the last wins). */
function rootValues(rules) {
  const out = {};
  for (const rule of rules) {
    if (rule.ctx.length || !/^(:root|html)$/.test(rule.selector.trim())) continue;
    for (const decl of rule.decls) if (decl.prop.startsWith("--")) out[decl.prop] = decl.value.trim();
  }
  return out;
}

/** Which role each custom property plays where it is used. */
function usageOf(rules) {
  const votes = {};
  for (const rule of rules) for (const decl of rule.decls) {
    const kind = classify(decl.prop);
    if (!kind || kind[1] === "var") continue;
    for (const m of decl.value.matchAll(VAR_REF)) {
      const v = (votes[m[1]] ??= {});
      v[kind[1]] = (v[kind[1]] ?? 0) + 1;
    }
  }
  return Object.fromEntries(Object.entries(votes).map(([name, v]) => [name, Object.entries(v).sort((a, b) => b[1] - a[1])[0][0]]));
}

export function buildSurface(name) {
  const config = SURFACES[name];
  const rules = [];
  for (const source of config.sources) flatten(parseCss(fs.readFileSync(path.join(WEB, source), "utf8")), [], source, rules);
  const usage = usageOf(rules);
  const light = rootValues(rules);
  const keep = (rule) => (config.keep ?? []).some((pattern) => pattern.test(rule.selector));

  // Which families change anywhere on this surface.
  const families = new Set();
  for (const rule of rules) {
    const keepText = keepsBackground(rule, config, light);
    for (const decl of rule.decls) {
      const kind = classify(decl.prop);
      if (!kind) continue;
      const dark = darken(decl, kind[1], config, keepText, usage, light, keep(rule));
      if (dark !== null && dark !== decl.value) families.add(kind[0]);
    }
  }

  const blocks = [];
  let lastCtx = null;
  let lastSource = null;
  for (const rule of rules) {
    const keepText = keepsBackground(rule, config, light);
    const lines = [];
    for (const decl of rule.decls) {
      const kind = classify(decl.prop);
      if (!kind || !families.has(kind[0])) continue;
      const dark = darken(decl, kind[1], config, keepText, usage, light, keep(rule));
      lines.push(`  ${decl.prop}: ${dark ?? decl.value}${decl.important ? " !important" : ""};`);
    }
    if (!lines.length) continue;
    const ctx = rule.ctx.join(" | ");
    if (rule.source !== lastSource) { blocks.push({ ctx: null, text: `\n/* ---- ${rule.source.replace("public/", "/")} ---- */` }); lastSource = rule.source; }
    blocks.push({ ctx: rule.ctx, key: ctx, text: `${prefix(rule.selector)} {\n${lines.join("\n")}\n}` });
    lastCtx = ctx;
  }

  // Consecutive rules in the same at-rule context share one wrapper.
  let css = "";
  let open = null;
  for (const block of blocks) {
    const key = block.ctx ? block.key : null;
    if (open !== null && key !== open) { css += "\n" + "}".repeat(open.split(" | ").length) + "\n"; open = null; }
    if (key && key !== open) { css += "\n" + block.ctx.map((c) => `${c} {`).join(" ") + "\n"; open = key; }
    css += block.text + "\n";
  }
  if (open !== null) css += "}".repeat(open.split(" | ").length) + "\n";

  if (config.extra) {
    const extra = fs.readFileSync(path.join(WEB, config.extra), "utf8").replace(/\r\n/g, "\n");
    css += `\n/* ---- ${config.extra}: written by hand ---- */\n${extra}`;
  }

  const tokens = Object.entries(config.tokens).map(([k, v]) => `  ${k}: ${v};`).join("\n");
  return `/* GENERATED by theme/build.mjs from ${config.sources.map((s) => s.replace("public/", "/")).join(", ")}.
   Do not edit: change theme/palette.mjs and run \`node theme/build.mjs\`.
   Applies only under ${DARK}; the light design is the sheets above, untouched. */

${DARK} {
  color-scheme: dark;
${tokens}
}
${css}`;
}

export function outputs() {
  return Object.entries(SURFACES).map(([name, config]) => [path.join(WEB, config.output), buildSurface(name)]);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const check = process.argv.includes("--check");
  let stale = 0;
  for (const [file, css] of outputs()) {
    const current = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : null;
    if (check) {
      if (current !== css) { stale += 1; console.error(`out of date: ${path.relative(WEB, file)}`); }
    } else if (current !== css) {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, css);
      console.log(`wrote ${path.relative(WEB, file)} (${css.length} bytes)`);
    }
  }
  if (stale) { console.error("run: node theme/build.mjs"); process.exit(1); }
}

export { parseColour };
