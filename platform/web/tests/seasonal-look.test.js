/* The seasonal look: which day shows what, and which pages stay plain.
 *
 * Two promises are worth holding still here, because nothing else would notice
 * if they slipped:
 *   - outside its days, or with a setting nobody understands, Veye looks
 *     exactly as it always does;
 *   - the pages where people read results, write about their day or ask for
 *     help never carry decoration.
 *
 * Runs with `node tests/seasonal-look.test.js` (Node 22.18 or later, which
 * reads the TypeScript files as they are). Non-zero on failure.
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const web = path.join(__dirname, "..");
const load = (name) => import(pathToFileURL(path.join(web, "lib", "seasonal", name)).href);

let count = 0;
const same = (actual, expected, what) => { count += 1; assert.deepEqual(actual, expected, what); };

(async () => {
  const { DEFAULT_SETTINGS, LOOKS, monthDay, readSettings, seasonOn, viewFor, within } = await load("settings.ts");
  const { levelOf, placeOf } = await load("pages.ts");

  /* 1. Days. Both ends count, New Year is no obstacle, and 29 February belongs with the 28th. */
  const winter = { from: "12-01", to: "02-28" };
  for (const [day, inside] of [["11-30", false], ["12-01", true], ["12-31", true], ["01-01", true], ["02-28", true], ["02-29", true], ["03-01", false], ["07-15", false]]) {
    same(within(day, winter), inside, `${day} in 1 December to 28 February`);
  }
  same(within("12-24", { from: "12-20", to: "12-26" }), true, "a period inside one month");
  same(within("12-27", { from: "12-20", to: "12-26" }), false, "and the day after it");
  same(monthDay(new Date(2026, 0, 5)), "01-05", "single figures are padded");

  /* 2. Modes. */
  const both = { ...DEFAULT_SETTINGS, mode: "xmas", winter: { look: "garden", ...winter }, xmas: { look: "day", from: "12-18", to: "01-02" } };
  same(DEFAULT_SETTINGS.mode, "off", "off until somebody switches it on");
  same(seasonOn({ ...both, mode: "off" }, "12-25"), "off", "off is off on Christmas Day too");
  same(seasonOn({ ...both, mode: "winter" }, "12-25"), "winter", "winter alone has no Christmas");
  same([seasonOn(both, "12-17"), seasonOn(both, "12-18"), seasonOn(both, "01-02"), seasonOn(both, "01-03"), seasonOn(both, "06-01")], ["winter", "xmas", "xmas", "winter", "off"], "Christmas takes over for its own days");
  same([viewFor(both, "site", "winter").look, viewFor(both, "site", "xmas").look], ["garden", "day"], "each has its own look");
  same(viewFor({ ...both, portal: false }, "portal", "xmas").season, "off", "a place can be left out");
  same(LOOKS.length, 3, "three looks");

  /* 3. What the server says is checked before anything is drawn from it. */
  same(readSettings(both), both, "a good answer is read as it is");
  for (const wrong of [null, "winter", {}, { ...both, mode: "spring" }, { ...both, winter: { look: "disco", ...winter } }, { ...both, xmas: { look: "day", from: "2026-12-18", to: "01-02" } }]) {
    same(readSettings(wrong), null, `not understood, so no look: ${JSON.stringify(wrong)?.slice(0, 60)}`);
  }

  /* 4. Pages that stay plain. */
  const plain = [
    "/login", "/signup", "/assessment", "/admin/login", "/admin/accept-invitation",
    "/app/mood", "/app/progress", "/app/progress/health-number", "/app/companion", "/app/food-diary", "/app/onboarding",
    "/admin/members/0b8f", "/admin/companion", "/admin/a-page-nobody-has-thought-about", "/app/a-new-screen",
  ];
  for (const page of plain) same(levelOf(page), "off", `${page} stays plain`);
  same(["/", "/why-veye", "/app", "/admin", "/admin/members", "/app/settings"].map(levelOf), ["full", "full", "full", "full", "calm", "calm"], "and these carry it");
  same(["/", "/app/mood", "/admin/care", "/login", "/admin/login"].map(placeOf), ["site", "portal", "console", null, null], "each page knows its place");

  /* 5. Every picture the setting and the stylesheet name is there. */
  const shared = path.join(web, "public", "seasonal");
  for (const { key } of LOOKS) for (const kind of ["winter", "christmas"]) {
    count += 1;
    assert.ok(fs.existsSync(path.join(shared, `look-${key}-${kind}.jpg`)), `look-${key}-${kind}.jpg is missing`);
  }
  const sheet = fs.readFileSync(path.join(shared, "season.css"), "utf8");
  for (const [, file] of sheet.matchAll(/url\(["']?\/seasonal\/([^"')]+)/g)) {
    count += 1;
    assert.ok(fs.existsSync(path.join(shared, file)), `season.css names ${file}, which is missing`);
  }

  console.log(`Seasonal look: ${count} checks passed.`);
})().catch((reason) => { console.error(reason); process.exitCode = 1; });
