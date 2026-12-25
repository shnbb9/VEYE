import { expect, request, test, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { ADITYA, ADMIN, API_URL } from "./fixtures/accounts";
import { adminSignIn, csrfHeaders, expectAdminHome, expectMemberDashboard, memberSignIn, open } from "./fixtures/helpers";

/* Decoration must not move anything or stand in front of anything. Each page is
   measured without the seasonal look, then with all three looks on their
   Christmas days, and nothing people read or press may be anywhere else.

   On a branch without the look only the first half runs, so the same file can
   measure both. With E2E_SCREENSHOTS=1 every page is also kept as a picture. */

test.describe.configure({ mode: "serial" });

const PATH = `${API_URL}/api/v1/admin/settings/seasonal`;
const LOOKS = ["snow", "garden", "day"] as const;
const everyDay = { from: "01-01", to: "12-31" };
const wearing = (look: string, mode = "xmas") => ({
  mode, winter: { look, ...everyDay }, xmas: { look, ...everyDay },
  lights: true, play: true, lively: true, site: true, portal: true, console: true,
});
const SIZES = [[1440, 900], [1100, 800], [390, 844]] as const;
const SITE = ["/", "/why-veye", "/about", "/help", "/pricing"];
const MEMBER = ["/app", "/app/food-choices", "/app/meal-planning", "/app/fitness", "/app/supplements", "/app/resources", "/app/settings", "/app/companion"];
const CONSOLE = ["/admin", "/admin/members", "/admin/content", "/admin/requests", "/admin/insights", "/admin/settings"];

let api: APIRequestContext, before: Record<string, unknown> | null = null;
const put = async (settings: Record<string, unknown>) => {
  if (!before) return;
  const response = await api.put(PATH, { data: settings, headers: await csrfHeaders(api) });
  expect(response.ok(), await response.text()).toBeTruthy();
};

test.beforeAll(async () => {
  api = await request.newContext();
  const signedIn = await api.post(`${API_URL}/api/v1/auth/admin/sign-in`, { data: { email: ADMIN.email, password: ADMIN.password, remember: false } });
  expect(signedIn.ok(), await signedIn.text()).toBeTruthy();
  const answer = await api.get(PATH);
  before = answer.ok() ? (await answer.json()).settings : null;
});
test.afterAll(async () => { if (before) await put(before); await api.dispose(); });

/** Everything people read or press, where it is, and whether something of the
 *  look's own would take a press meant for it. */
async function measure(page: Page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    const passing = document.getAnimations().filter((one) => Number.isFinite(one.effect?.getComputedTiming().endTime as number));
    await Promise.race([Promise.allSettled(passing.map((one) => one.finished)), new Promise((done) => setTimeout(done, 3000))]);
  });
  return page.evaluate(() => {
    const at: Record<string, string> = {}, covered: string[] = [], seen = new Map<string, number>();
    // The strip of conditions never stands still, and the lights and scenes are what is being tested.
    for (const el of document.querySelectorAll<HTMLElement>("a, button, input, select, textarea, h1, h2, h3, p, .card, .kpi, .mini-card, .lead, .footer, .step__card")) {
      if (el.closest(".ws, .announce, .conditions") || !el.checkVisibility({ visibilityProperty: true })) continue;
      const box = el.getBoundingClientRect();
      if (box.width < 2 || box.height < 2) continue;
      const base = `${el.tagName.toLowerCase()}${typeof el.className === "string" && el.className ? `.${el.className.trim().split(/\s+/)[0]}` : ""} "${(el.textContent || el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim().slice(0, 26)}"`;
      const nth = (seen.get(base) ?? 0) + 1;
      seen.set(base, nth);
      const name = nth > 1 ? `${base} #${nth}` : base;
      at[name] = [box.left, box.top, box.width, box.height].map((n) => Math.round(n)).join(" ");
      if (/^(A|BUTTON|INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) {
        const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
        if (top?.closest(".ws")) covered.push(name);
      }
    }
    return { at, covered, wide: document.documentElement.scrollWidth - window.innerWidth };
  });
}
const apart = (a: string, b: string, most: number) => a.split(" ").some((n, i) => Math.abs(Number(n) - Number(b.split(" ")[i])) > most);

async function picture(page: Page, info: TestInfo, name: string) {
  if (process.env.E2E_SCREENSHOTS === "1") await page.screenshot({ path: info.outputPath("pictures", `${name}.png`) });
}
const fileName = (path: string) => (path === "/" ? "home" : path.slice(1).replaceAll("/", "-"));

/** One page at every size: plain first, then each look against it. */
async function compare(page: Page, info: TestInfo, paths: string[], ready: (page: Page) => Promise<void>) {
  const faults: string[] = [], plain = new Map<string, Awaited<ReturnType<typeof measure>>>();
  for (const look of ["off", ...(before ? LOOKS : [])]) {
    await put(look === "off" ? wearing("snow", "off") : wearing(look));
    for (const path of paths) for (const [width, height] of SIZES) {
      const here = `${path} ${width}`;
      await page.setViewportSize({ width, height });
      await open(page, path);
      await ready(page);
      if (look !== "off") await expect(page.locator("html[data-ws-season=xmas]"), `${here} ${look}`).toHaveCount(1);
      await page.waitForTimeout(500);
      if (look === "off") plain.set(here, await measure(page));
      else {
        // The website's Snow day has a strip of its own, which moves what is under it.
        const moves = path === "/" && look === "day", was = plain.get(here)!;
        let found: string[] = [];
        for (let i = 0; i < 6; i++) { // a page still loading settles, or it does not
          const now = await measure(page);
          const moved = moves ? [] : Object.keys(was.at).filter((name) => now.at[name] === undefined || apart(now.at[name], was.at[name], 1.5)).map((name) => `${name}: ${was.at[name]} is now ${now.at[name] ?? "gone"}`);
          found = [...moved.slice(0, 4), ...now.covered.map((name) => `${name} is under the look`), ...(now.wide > Math.max(1, was.wide) ? [`the page is ${now.wide}px too wide`] : [])];
          if (!found.length) break;
          await page.waitForTimeout(400);
        }
        faults.push(...found.map((fault) => `${here}, ${look}: ${fault}`));
      }
      await picture(page, info, `${fileName(path)}-${width}-${look}`);
    }
  }
  for (const fault of faults) console.log(`[seasonal layout] ${fault}`);
  expect(faults).toEqual([]);
}

test("the website stays where it is", async ({ page }, info) => {
  test.setTimeout(420_000);
  await compare(page, info, SITE, async (at) => { await expect(at.locator(".public-site")).toBeVisible(); });
});

test("the member portal stays where it is", async ({ page }, info) => {
  test.setTimeout(600_000);
  await memberSignIn(page, ADITYA.email, ADITYA.password);
  await expectMemberDashboard(page);
  await compare(page, info, MEMBER, async (at) => { await expect(at.locator(".main > .content")).toBeVisible(); await expect(at.locator("main, .main").first().getByText(/^Loading/)).toHaveCount(0); });
});

test("the console stays where it is", async ({ page }, info) => {
  test.setTimeout(600_000);
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await compare(page, info, CONSOLE, async (at) => { await expect(at.locator("#main-content")).toBeVisible(); await expect(at.locator(".loading-row")).toHaveCount(0); });
});

test("the small cards and the console's figures stand side by side", async ({ page, browser }) => {
  await put(wearing("snow", "off"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await memberSignIn(page, ADITYA.email, ADITYA.password);
  await expectMemberDashboard(page);
  const contact = (await page.getByTestId("contact-us").boundingBox())!, help = (await page.locator(".mini-card--faq").boundingBox())!;
  console.log(`[seasonal layout] Contact Us ${JSON.stringify(contact)}, Help & FAQs ${JSON.stringify(help)}`);
  expect(contact.x + contact.width).toBeLessThanOrEqual(help.x);

  const admin = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  await adminSignIn(admin, ADMIN.email, ADMIN.password);
  await expectAdminHome(admin);
  await expect(admin.getByTestId("home-inbox-kpis")).toBeVisible();
  const rows = await admin.locator(".kpis").evaluateAll((all) => all.map((row) => [...row.children].map((el) => { const box = el.getBoundingClientRect(); return [Math.round(box.left), Math.round(box.top)]; })));
  console.log(`[seasonal layout] console figures ${JSON.stringify(rows)}`);
  for (const row of rows) expect(new Set(row.map(([, top]) => top)).size, "one row of figures").toBe(1);
  await admin.context().close();
});
