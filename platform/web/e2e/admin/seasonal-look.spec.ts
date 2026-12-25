import { expect, request, test, type APIRequestContext, type Page } from "@playwright/test";
import { ADMIN, ADITYA, API_URL } from "../fixtures/accounts";
import { adminSignIn, csrfHeaders, expectAdminHome, expectMemberDashboard, memberSignIn, open } from "../fixtures/helpers";

/* Settings -> Seasonal look, in a real browser: the preview runs, nothing is
   live before it is saved, the snow travels with its card, the pages underneath
   keep working, and off means off. The setting is put back as it was. */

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
  await page.locator("label.switch", { has: page.getByTestId("seasonal-switch-lights") }).click();
  await expect(page.getByTestId("seasonal-switch-lights")).not.toBeChecked();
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

test("three snowballs make a snowman and a fourth a pile, with a real mouse", async ({ page }) => {
  await put({ ...christmas, winter: { look: "snow", ...everyDay } });
  await memberSignIn(page, ADITYA.email, ADITYA.password);
  await expectMemberDashboard(page);
  await expect(snow(page)).toBeAttached();
  await page.waitForTimeout(1200); // the cards slide in first
  // The daily tip's card: nobody lives there and there is room above it. The first
  // card has the greeting over it, so a ball there melts into the snow instead.
  const card = (await page.locator(".content .tip-card").first().boundingBox())!;
  const x = card.x + card.width * 0.2, y = card.y - 3;
  const which = await page.locator(".ws-layer .ws-bank").evaluateAll((all, at) => all.findIndex((el) => { const box = el.getBoundingClientRect(); return at.x > box.left && at.x < box.right && at.y > box.top && at.y < box.bottom; }), { x, y });
  expect(which).toBeGreaterThanOrEqual(0);
  const bank = page.locator(".ws-layer .ws-bank").nth(which);
  /** How far above the card its snow reaches at that spot. */
  const reach = () => bank.evaluate((el, at) => {
    const canvas = el as HTMLCanvasElement, box = canvas.getBoundingClientRect(), scale = canvas.width / box.width;
    const from = Math.max(0, Math.round((at.x - 12 - box.left) * scale)), wide = Math.round(24 * scale);
    const { data } = canvas.getContext("2d")!.getImageData(from, 0, wide, canvas.height);
    for (let i = 3; i < data.length; i += 4) if (data[i] > 120) return Math.round(at.y - (box.top + Math.floor((i - 3) / 4 / wide) / scale));
    return 0;
  }, { x, y: card.y });
  const flat = await reach(), heights: number[] = [];
  for (let ball = 0; ball < 4; ball++) {
    await page.mouse.move(x + 50, y);
    await page.mouse.down();
    await page.mouse.move(x + 14, y - 80, { steps: 4 });
    await page.mouse.move(x, y - 80, { steps: 4 });
    await page.waitForTimeout(300); // a still hand sets it down, a quick one throws it
    await page.mouse.up();
    await page.waitForTimeout(1800);
    heights.push(await reach());
  }
  console.log(`[seasonal look] snow ${flat}px, then ${heights.join(", ")}px`);
  expect(heights[0]).toBeGreaterThan(flat + 6);
  expect(heights[1]).toBeGreaterThan(heights[0] + 6);
  expect(heights[2]).toBeGreaterThan(heights[1] + 4);
  expect(heights[3]).toBeLessThan(heights[1]);
  await expect(page).toHaveURL(/\/app$/);
});
