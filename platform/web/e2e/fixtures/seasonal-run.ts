import { request } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { ADMIN, API_URL } from "./accounts";
import { csrfHeaders } from "./helpers";

/* The whole suite with a seasonal look switched on (owner, 25 Dec 2026: "make
   sure it is not interrupting any of the basic functionalities").

     E2E_SEASONAL=snow npm run e2e      (or garden, or day)

   Global setup saves the setting as it is, then turns the Christmas look on
   for every day of the year, on the site, the member portal and the console,
   with the lights, the snowman and the livelier snowfall: the most there is.
   Global teardown puts the saved setting back. Unset, nothing here runs. */

const PATH = "/api/v1/admin/settings/seasonal";
const KEPT = join(process.cwd(), "test-output", "seasonal-before.json");   // Playwright runs from platform/web
export const SEASONAL_RUN = process.env.E2E_SEASONAL ?? "";

async function admin() {
  const api = await request.newContext({ baseURL: API_URL });
  const signedIn = await api.post("/api/v1/auth/admin/sign-in", { data: { email: ADMIN.email, password: ADMIN.password, remember: false } });
  if (!signedIn.ok()) throw new Error(`seasonal run: admin sign-in answered ${signedIn.status()}`);
  return api;
}

export async function seasonalOn(): Promise<void> {
  if (!SEASONAL_RUN) return;
  if (!["snow", "garden", "day"].includes(SEASONAL_RUN)) throw new Error(`E2E_SEASONAL must be snow, garden or day, not "${SEASONAL_RUN}"`);
  const api = await admin();
  try {
    // A run that stopped before its teardown left the look on: what it kept is still the setting to go back to.
    if (!existsSync(KEPT)) {
      const before = (await (await api.get(PATH)).json()).settings;
      mkdirSync(dirname(KEPT), { recursive: true });
      writeFileSync(KEPT, JSON.stringify(before));
    }
    const everyDay = { look: SEASONAL_RUN, from: "01-01", to: "12-31" };
    const on = { mode: "xmas", winter: everyDay, xmas: everyDay, lights: true, play: true, lively: true, site: true, portal: true, console: true };
    const saved = await api.put(PATH, { data: on, headers: await csrfHeaders(api) });
    if (!saved.ok()) throw new Error(`seasonal run: saving the look answered ${saved.status()} ${await saved.text()}`);
    console.log(`[e2e] seasonal look "${SEASONAL_RUN}" is on for this run`);
  } finally {
    await api.dispose();
  }
}

export async function seasonalBack(): Promise<void> {
  if (!SEASONAL_RUN || !existsSync(KEPT)) return;
  const api = await admin();
  try {
    const before = JSON.parse(readFileSync(KEPT, "utf-8"));
    const saved = await api.put(PATH, { data: before, headers: await csrfHeaders(api) });
    if (!saved.ok()) { console.warn(`[e2e] the seasonal look could not be put back: ${saved.status()}`); return; }
    rmSync(KEPT);
    console.log(`[e2e] seasonal look put back (mode ${before.mode})`);
  } finally {
    await api.dispose();
  }
}
