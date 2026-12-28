import { expect, request, test, type APIRequestContext, type Page } from "@playwright/test";
import { ADMIN, ADITYA, API_URL } from "../fixtures/accounts";
import { closeLeftoverBrowsers, adminSignIn, csrfHeaders, expectAdminHome, expectMemberDashboard, memberSignIn, open } from "../fixtures/helpers";

closeLeftoverBrowsers(test);

/* Settings -> Seasonal look, in a real browser: the preview runs, nothing is
   live before it is saved, the snow travels with its card, the pages underneath
   keep working, and off means off. The setting is put back as it was. */

test.describe.configure({ mode: "serial" });

const PATH = `${API_URL}/api/v1/admin/settings/seasonal`;
const everyDay = { from: "01-01", to: "12-31" };
const christmas = {
  mode: "xmas", winter: { look: "garden", ...everyDay }, xmas: { look: "snow", ...everyDay },
  lights: true, play: true, lively: false, site: true, portal: true, console: true,
};
let api: APIRequestContext, before: Record<string, unknown>;

const put = async (settings: Record<string, unknown>) => {
  const response = await api.put(PATH, { data: settings, headers: await csrfHeaders(api) });
  expect(response.ok(), await response.text()).toBeTruthy();
};
const snow = (page: Page) => page.locator(".ws-layer .ws-bank").first();

test.beforeAll(async () => {
  api = await request.newContext();
  const signedIn = await api.post(`${API_URL}/api/v1/auth/admin/sign-in`, { data: { email: ADMIN.email, password: ADMIN.password, remember: false } });
  expect(signedIn.ok(), await signedIn.text()).toBeTruthy();
  before = (await (await api.get(PATH)).json()).settings;
  await put({ ...christmas, mode: "off" });
});
test.afterAll(async () => { if (before) await put(before); await api.dispose(); });

test("the preview shows each look on each screen, and nothing is live until it is saved", async ({ page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await open(page, "/admin/settings?section=seasonal");
  const frame = page.frameLocator('[data-testid="seasonal-preview-frame"]');
  await expect(frame.locator(".public-site")).toBeVisible();
  await expect(frame.locator(".ws")).toHaveCount(0);

  await page.getByTestId("seasonal-mode-winter").check();
  await expect(frame.locator(".ws-branch").first()).toBeAttached();
  await page.getByTestId("seasonal-mode-xmas").check();
  await expect(frame.locator(".ws-layer .ws-bank").first()).toBeAttached();
  await expect(frame.locator(".ws-lights")).toHaveCount(1);
  // The checkbox is hidden inside its switch: press the switch, as a person does.
  const lights = page.getByTestId("seasonal-switch-lights");
  await page.locator("label.switch", { has: lights }).click();
  await expect(lights).not.toBeChecked();
  await expect(frame.locator(".ws-lights")).toHaveCount(0);

  const preview = page.getByTestId("seasonal-preview");
  for (const [name, inside] of [["Member portal", ".app .content"], ["Console", ".lead"]] as const) {
    await preview.getByRole("button", { name, exact: true }).click();
    await expect(frame.locator(inside)).toBeVisible();
    await expect(frame.locator(".ws-layer .ws-bank").first()).toBeAttached();
  }
  await preview.getByRole("button", { name: "Less motion" }).click();
  await expect(frame.locator(".ws-sky")).toHaveCount(0);

  await expect(page.locator("body > .ws")).toHaveCount(0);
  await expect(page.getByTestId("seasonal-saved")).toContainText("not live yet");
  await page.getByTestId("seasonal-save").click();
  await expect(page.getByTestId("seasonal-saved")).toContainText("Saved");
  await expect(page.locator("body > .ws-layer")).toHaveCount(1);
});

test("on the website the snow stays with its card, and links still work", async ({ page }) => {
  await put(christmas);
  await open(page, "/");
  await expect(snow(page)).toBeAttached();
  const gap = () => page.evaluate(() => {
    const card = document.querySelector(".conditions")!.getBoundingClientRect();
    const banks = [...document.querySelectorAll(".ws-layer .ws-bank")].map((el) => el.getBoundingClientRect());
    return Math.min(...banks.map((bank) => Math.abs(bank.bottom - card.top)));
  });
  // New snow comes down onto its card from 10px above it: measured once it lies there.
  await expect.poll(() => page.evaluate(() => [...document.querySelectorAll(".ws-layer .ws-bank")].every((el) => el.getAnimations().length === 0))).toBe(true);
  const at = await gap();
  expect(at).toBeLessThan(60);
  // Straight after the wheel, before anything of ours could have caught up.
  await page.mouse.move(600, 500);
  await page.mouse.wheel(0, 300);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(100);
  expect(Math.abs((await gap()) - at)).toBeLessThan(2);

  await page.evaluate(() => window.scrollTo(0, 0));
  await page.locator('.nav__links a[href="/pricing"]').click();
  await expect(page).toHaveURL(/\/pricing$/);
  await expect(page.locator(".ws-layer")).toHaveCount(1);
});

test("the snow rides its card while the window is dragged, and never lies across anything else", async ({ page }) => {
  // Owner, 28 Dec 2026: at some widths the snow came away from the page. It waited
  // for a drag to end, and snow whose card had left the view was never moved at all.
  await put(christmas);
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, "/");
  await expect(snow(page)).toBeAttached();
  await page.evaluate(() => {
    const cards = ".conditions, .page-banner, .band--assess, .band--cta, .review-card, .footer";
    const SIDE = 26, FOOT = 14; // what the picture has around the card (lib/seasonal/snowbank.ts)
    // The furthest any snow in view is from the nearest card: its left, its right and its foot.
    const astray = () => Math.max(0, ...[...document.querySelectorAll<HTMLElement>(".ws-layer .ws-bank")].filter((el) => {
      const r = el.getBoundingClientRect(), look = getComputedStyle(el);
      return el.style.width && look.visibility !== "hidden" && look.display !== "none" && r.bottom > 0 && r.top < innerHeight;
    }).map((el) => {
      const r = el.getBoundingClientRect(), k = r.width / parseFloat(el.style.width);
      return Math.min(...[...document.querySelectorAll(cards)].map((card) => { const c = card.getBoundingClientRect();
        return Math.max(Math.abs(r.left + SIDE * k - c.left), Math.abs(r.right - SIDE * k - c.right), Math.min(Math.abs(r.bottom - FOOT - c.top), Math.abs(r.bottom - FOOT - c.bottom))); }));
    }));
    const seen: number[] = [];
    Object.assign(window, { astray, seen });
    // After each frame is drawn, not before the page's own scripts have had their turn in it.
    const drawn = new MessageChannel();
    drawn.port1.onmessage = () => { seen.push(astray()); };
    const watch = () => { drawn.port2.postMessage(0); requestAnimationFrame(watch); };
    requestAnimationFrame(watch);
  });
  type Probe = { astray: () => number; seen: number[] };
  const settled = () => page.evaluate(() => (window as unknown as Probe).astray());
  await page.evaluate(() => window.scrollTo(0, 500));
  await expect.poll(settled).toBeLessThan(4);
  await page.evaluate(() => { (window as unknown as Probe).seen.length = 0; });
  for (let width = 1440; width >= 400; width -= 40) { await page.setViewportSize({ width, height: 900 }); await page.waitForTimeout(20); }
  const frames = await page.evaluate(() => [...(window as unknown as Probe).seen]);
  expect(frames.length).toBeGreaterThan(20);
  // One reading can fall between a resize and the frame that draws it; two running is something a person sees.
  const running = Math.max(0, ...frames.map((off, i) => Math.min(off, frames[i + 1] ?? 0)));
  expect(running, `astray by frame: ${frames.map(Math.round).join(" ")}`).toBeLessThan(8);
  for (const width of [320, 768, 1100, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForTimeout(700);
    expect(await settled(), `at ${width}px`).toBeLessThan(4);
  }
});

test("a visitor can hide it, and it stays hidden", async ({ page }) => {
  await put(christmas);
  await open(page, "/");
  await expect(snow(page)).toBeAttached();
  await page.getByRole("button", { name: "Seasonal look options" }).click();
  await page.getByRole("button", { name: "Hide the seasonal look" }).click();
  await expect(page.locator(".ws-layer")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "Seasonal look options" })).toBeVisible();
  await expect(page.locator(".ws-layer")).toHaveCount(0);
});

test("a member's private pages stay plain, and off means off", async ({ page }) => {
  await put(christmas);
  await memberSignIn(page, ADITYA.email, ADITYA.password);
  await expectMemberDashboard(page);
  await expect(snow(page)).toBeAttached();
  for (const path of ["/app/mood", "/app/progress", "/app/companion", "/app/food-diary"]) {
    await open(page, path);
    await expect(page.locator("html[data-ws-season]")).toHaveCount(1);
    await expect(page.locator(".ws")).toHaveCount(0);
  }
  await put({ ...christmas, mode: "off" });
  await open(page, "/app");
  await expectMemberDashboard(page);
  await expect(page.locator(".ws, html[data-ws-season]")).toHaveCount(0);
});
