/* Appearance: Light, Dark or Match device (owner, 25 Dec 2026).
 *
 * What nothing else would notice if it slipped:
 *   - the inline script that draws the first paint decides each page as the
 *     rule says: the account's choice in the member app and the console, the
 *     device before sign-in, and light on the marketing pages, whatever is
 *     stored or whatever the device says;
 *   - the dark sheets are up to date with the approved light sheets they are
 *     built from (theme/build.mjs), and every rule in them applies only under
 *     html[data-theme="dark"], so the light design cannot move;
 *   - the draft palette keeps the contrast pairs it promises (WCAG AA).
 *
 * Runs with `node tests/appearance.test.js` (Node 22.18 or later, which reads
 * the TypeScript files as they are). Non-zero on failure.
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const web = path.join(__dirname, "..");
const load = (rel) => import(pathToFileURL(path.join(web, rel)).href);

let count = 0;
const same = (actual, expected, what) => { count += 1; assert.deepEqual(actual, expected, what); };
const ok = (value, what) => { count += 1; assert.ok(value, what); };

/** Runs the boot script in a pretend browser and says what it put on <html>. */
function boot(script, { path: pathname, stored = {}, dark = false, storage = true }) {
  const attrs = {};
  const listeners = [];
  const media = { matches: dark, addEventListener: (_, fn) => listeners.push(fn) };
  const window = {
    matchMedia: () => media,
    addEventListener: () => {},
  };
  const localStorage = {
    getItem: (key) => { if (!storage) throw new Error("denied"); return key in stored ? stored[key] : null; },
  };
  const document = { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } };
  const location = { pathname };
  new Function("window", "document", "localStorage", "location", script)(window, document, localStorage, location);
  return { attrs, api: window.__veyeAppearance, flip: (to) => { media.matches = to; listeners.forEach((fn) => fn()); } };
}

(async () => {
  const { APPEARANCE_BOOT, APPEARANCE_KEYS, APPEARANCE_CHOICES, isAppearance } = await load("lib/appearance.ts");

  /* 1. The three choices, in the words the owner chose. */
  same(APPEARANCE_CHOICES.map((c) => c.label), ["Light", "Dark", "Match device"], "the three labels");
  same(["light", "dark", "device", "system", ""].map(isAppearance), [true, true, true, false, false], "only the three values");

  /* 2. Which page follows what. */
  const member = { [APPEARANCE_KEYS.member]: "dark" };
  const admin = { [APPEARANCE_KEYS.admin]: "dark" };
  for (const [p, stored, dark, theme, choice, what] of [
    ["/app", member, false, "dark", "dark", "the member app wears the member's choice"],
    ["/app/progress/health-number", member, false, "dark", "dark", "on every member page"],
    ["/app", {}, true, "dark", "device", "nothing stored: the device"],
    ["/app", {}, false, "light", "device", "nothing stored, light device"],
    ["/app", { [APPEARANCE_KEYS.member]: "light" }, true, "light", "light", "Light wins over a dark device"],
    ["/app", { [APPEARANCE_KEYS.member]: "nonsense" }, true, "dark", "device", "a value nobody understands is Match device"],
    ["/app", admin, false, "light", "device", "the console's cache is not the member app's"],
    ["/admin", admin, false, "dark", "dark", "the console wears the administrator's choice"],
    ["/admin/members/123", admin, false, "dark", "dark", "on every console page"],
    ["/admin/login", admin, false, "light", "device", "the console's sign-in follows the device"],
    ["/admin/login", {}, true, "dark", "device", "and is dark on a dark device"],
    ["/admin/accept-invitation", admin, true, "dark", "device", "so does accepting an invitation"],
    ["/login", member, false, "light", "device", "member sign-in follows the device, not a cached choice"],
    ["/signup", {}, true, "dark", "device", "sign-up on a dark device"],
    ["/onboarding", {}, true, "dark", "device", "the assessment on a dark device"],
    ["/", member, true, "light", "light", "the marketing home is always light"],
    ["/why-veye", member, true, "light", "light", "and every marketing page"],
    ["/help", {}, true, "light", "light", "Help"],
    ["/applesauce", {}, true, "dark", "device", "a path that only starts with app is not the member app"],
    ["/administer", admin, false, "light", "device", "nor is one that only starts with admin"],
  ]) {
    const { attrs } = boot(APPEARANCE_BOOT, { path: p, stored, dark });
    same([attrs["data-theme"], attrs["data-appearance"]], [theme, choice], `${p}: ${what}`);
    same(attrs["data-theme-surface"], p === "/" || /^\/(why-veye|help)/.test(p) ? "fixed" : "themed", `${p}: surface`);
  }
  const denied = boot(APPEARANCE_BOOT, { path: "/app", dark: true, storage: false });
  same(denied.attrs["data-theme"], "dark", "storage refused: the device, and no error");

  /* 3. Match device follows the device while the page is open. */
  const live = boot(APPEARANCE_BOOT, { path: "/app", dark: false });
  live.flip(true);
  same(live.attrs["data-theme"], "dark", "the device turned dark");
  live.flip(false);
  same(live.attrs["data-theme"], "light", "and back");
  const fixed = boot(APPEARANCE_BOOT, { path: "/app", stored: { [APPEARANCE_KEYS.member]: "light" } });
  fixed.flip(true);
  same(fixed.attrs["data-theme"], "light", "a fixed choice does not follow the device");

  /* 4. The dark sheets are current and touch nothing in light. */
  const { outputs } = await load("theme/build.mjs");
  const { parseCss, contrast, parseColour, over } = await load("theme/css-colours.mjs");
  for (const [file, css] of outputs()) {
    const name = path.relative(web, file);
    ok(fs.existsSync(file) && fs.readFileSync(file, "utf8") === css, `${name} is out of date: run node theme/build.mjs`);
    const walk = (nodes) => nodes.forEach((node) => {
      if (node.type === "at") return walk(node.children);
      if (node.type !== "rule") return;
      for (const one of node.selector.split(/,(?![^(]*\))/)) {
        count += 1;
        assert.ok(one.trim().startsWith('html[data-theme="dark"]'), `${name}: "${one.trim()}" would apply in light`);
      }
    });
    walk(parseCss(css));
  }

  /* 5. The same promise for the hand-written dark rules elsewhere. */
  for (const rel of ["app/globals.css", "public/seasonal/season.css", "components/confirm-dialog.module.css", "components/avatar-crop-dialog.module.css"]) {
    const walk = (nodes) => nodes.forEach((node) => {
      if (node.type === "at") return walk(node.children);
      if (node.type !== "rule" || !/data-theme|theme-changing/.test(node.selector)) return;
      for (const one of node.selector.split(/,(?![^(]*\))/)) {
        count += 1;
        assert.ok(/^(html\[data-theme="dark"\]|:global\(html\[data-theme="dark"\]\)|html\.theme-changing)/.test(one.trim()), `${rel}: "${one.trim()}" would apply in light`);
      }
    });
    walk(parseCss(fs.readFileSync(path.join(web, rel), "utf8")));
  }

  /* 6. Contrast the palette promises. */
  const { CONTRAST_PAIRS } = await load("theme/palette.mjs");
  for (const [fg, bg, min, what] of CONTRAST_PAIRS) {
    const ratio = contrast(over(parseColour(fg), parseColour(bg)), parseColour(bg));
    count += 1;
    assert.ok(ratio >= min, `${what}: ${fg} on ${bg} is ${ratio.toFixed(2)}:1, under ${min}:1`);
  }

  console.log(`Appearance: ${count} checks passed.`);
})().catch((reason) => { console.error(reason); process.exitCode = 1; });
