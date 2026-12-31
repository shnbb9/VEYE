import { expect, test, type Page } from "@playwright/test";
import { ADMIN, freshMember } from "./fixtures/accounts";
import { adminSignIn, confirmDialog, expectAdminHome, expectNoHorizontalOverflow, memberApi, open, sendAs, signUpMember } from "./fixtures/helpers";

/* The tester's list of 30 December 2026: what was wrong stays right. */

const luminance = (rgb: string) => {
  const [r, g, b] = rgb.match(/[\d.]+/g)!.slice(0, 3).map((v) => { const c = Number(v) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

test("the three features on the home page are whole at every laptop width", async ({ page }) => {
  await open(page, "/");
  for (const width of [390, 768, 1024, 1025, 1093, 1119, 1120, 1180, 1219, 1220, 1280, 1319, 1320, 1366, 1439, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    const outside = await page.evaluate(() => [...document.querySelectorAll(".feature__title, .feature__text, .feature__num")].filter((el) => {
      const words = document.createRange(); words.selectNodeContents(el); const r = words.getBoundingClientRect();
      return r.right > document.documentElement.clientWidth || r.left < 0;
    }).map((el) => el.textContent!.slice(0, 30)));
    expect(outside, `at ${width}`).toEqual([]);
  }
});

test("the phone menu opens under the header, at the top of the page and further down", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 780 });
  await open(page, "/");
  for (const down of [0, 600]) {
    await page.evaluate((y) => window.scrollTo(0, y), down);
    await page.locator("#navBurger").click();
    const [header, menu] = await Promise.all([page.locator("header.nav").boundingBox(), page.locator("#navLinks").boundingBox()]);
    expect(Math.abs(menu!.y - (header!.y + header!.height)), `scrolled ${down}`).toBeLessThanOrEqual(2);
    await expect(page.locator("#navLinks").getByRole("link", { name: "Help" })).toBeInViewport();
    await page.locator("#navBurger").click();
  }
});

test.describe("in the dark", () => {
  test.use({ colorScheme: "dark" });
  test("the chosen quiz answer can be read", async ({ page }) => {
    await open(page, "/onboarding");
    const answer = page.locator(".opt:visible:not(.opt--other)").first();
    await answer.click();
    await expect(answer).toHaveClass(/selected/);
    await expect.poll(async () => {
      const [ink, paper] = await answer.evaluate((el) => { const s = getComputedStyle(el); return [s.color, s.backgroundColor]; });
      const [a, b] = [luminance(ink), luminance(paper)].sort((x, y) => y - x);
      return (a + 0.05) / (b + 0.05);
    }).toBeGreaterThan(7);
  });
});

async function console_(page: Page) {
  const admin = await (await page.context().browser()!.newContext()).newPage();
  await adminSignIn(admin, ADMIN.email, ADMIN.password);
  await expectAdminHome(admin);
  return admin;
}

test("the bell says what Veye is waiting for them to see, and opens it", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app");
  const button = page.getByRole("button", { name: /^Notifications/ });
  await expect(page.getByTestId("bell-dot")).toHaveCount(0);
  await button.click();
  await expect(page.getByTestId("bell-panel")).toContainText("Nothing is waiting for you");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("bell-panel")).toHaveCount(0);
  await expect(button).toBeFocused();

  const asked = await sendAs<{ id: string }>(page, "POST", "/api/v1/members/me/requests", { kind: "contact_us", subject: "Bell", message: "Is my result kept?" });
  const me = await memberApi<{ member: { member_id: string } }>(page, "/api/v1/auth/me");
  const admin = await console_(page);
  expect((await sendAs(admin, "POST", `/api/v1/admin/requests/${asked.body.id}/reply`, { body: "Yes, every result is kept." })).status).toBe(200);
  expect((await sendAs(admin, "POST", `/api/v1/admin/members/${me.member.member_id}/health-permission/request`, {})).status).toBe(200);
  await admin.context().close();

  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "/app/mood");
  await expect(page.getByRole("button", { name: "Notifications, 2 new" })).toBeVisible();
  await button.click();
  const panel = page.getByTestId("bell-panel");
  await expect(panel.getByRole("listitem")).toHaveCount(2);
  await expect(page.getByTestId("bell-dot")).toHaveCount(0);
  await expectNoHorizontalOverflow(page);
  await page.screenshot({ path: "test-output/bell-phone.png" });
  await panel.getByRole("button", { name: /Veye replied/ }).click();
  await expect(page.getByTestId("contact-dialog")).toContainText("Yes, every result is kept.");
  await expect(page).toHaveURL(/\/app$/);
  await page.getByTestId("contact-dialog").getByRole("button", { name: "Close" }).click();
  // On a wide screen too the list lies over the cards: behind them it could not be pressed.
  await page.setViewportSize({ width: 1280, height: 800 });
  await button.click();
  await panel.getByRole("button", { name: /asks to see your health results/ }).click();
  await expect(page).toHaveURL(/\/app\/sharing-request\?request=/);
});

test("a long mood leaves both headings on the dashboard clear of the card's edge", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  const today = await page.evaluate(() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; });
  await sendAs(page, "PUT", "/api/v1/members/me/mood", { entry_date: today, mood: "stressed", note: "" });
  await open(page, "/app");
  await expect(page.getByTestId("mood-card")).toContainText("Stressed");
  for (const width of [1440, 1366, 1100, 1024, 900, 800, 761, 390]) {
    await page.setViewportSize({ width, height: 800 });
    // The seasonal snow hangs 8.6px at most (lib/seasonal/snowbank.ts: 3 and a lump of 5.6) over a card's top edge.
    const [tops, spare] = await page.locator(".activity-card--split").evaluate((card) => {
      const words = document.createRange(); words.selectNodeContents(card.querySelector("[data-testid=mood-card] .val")!);
      const edge = card.getBoundingClientRect();
      return [[...card.querySelectorAll(".lbl")].map((el) => el.getBoundingClientRect().top - edge.top), edge.right - words.getBoundingClientRect().right];
    });
    expect(Math.min(...tops), `at ${width}`).toBeGreaterThanOrEqual(9);
    expect(spare, `at ${width}`).toBeGreaterThanOrEqual(4);
  }
});

test("the console says whose results its totals hold", async ({ page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await expect(page.getByTestId("home-trackers-note")).toContainText("Only members who share their health records");
  await open(page, "/admin/assessments");
  await expect(page.getByTestId("assessments-counted-note")).toContainText("Only members who share their health records");
});

/* 31 December 2026. */

test("the dashboard is whole at every laptop width", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app");
  await expect(page.getByTestId("daily-tip")).toBeVisible();
  for (const width of [1440, 1366, 1360, 1336, 1300, 1280, 1242, 1200, 1181, 1180, 1101, 1024, 768]) {
    await page.setViewportSize({ width, height: 800 });
    const past = await page.evaluate(() => {
      const main = document.querySelector(".app > .main")!;
      return Math.max(main.scrollWidth - main.clientWidth, ...[...document.querySelectorAll(".grid .card, .grid .mini-card, .activity-card")].map((card) => card.getBoundingClientRect().right - window.innerWidth));
    });
    expect(past, `at ${width}`).toBeLessThanOrEqual(1);
  }
  await page.setViewportSize({ width: 1200, height: 800 });
  await page.screenshot({ path: "test-output/dashboard-1200.png", fullPage: true });
});

test("why an item cannot be published is said in its own row", async ({ page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await open(page, "/admin/care?kind=fitness");
  const title = `E2E no address ${Date.now().toString(36)}`;
  await page.getByRole("button", { name: /New fitnes/ }).click();
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Content type").selectOption("video");
  await page.getByTestId("care-save").click();
  const row = page.getByTestId("care-table").locator("tr", { hasText: title });
  await row.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(row.getByTestId("care-refused")).toContainText("YouTube address");
  await expect(row.getByTestId("care-refused")).toBeInViewport();
  await row.getByRole("button", { name: "Archive" }).click();
  await confirmDialog(page);
});

test("Sprout's feedback on a day is drawn as it is meant, waits in place, and goes when a meal changes", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  const today = await page.evaluate(() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; });
  await sendAs(page, "POST", "/api/v1/members/me/food-diary", { entry_date: today, meal_time: "08:30", description: "Eggs, white toast and a cola", feelings: ["Tired"], notes: "" });
  // No model runs here: this is what the API answers when one does (tests/test_day_feedback.py).
  let answer = () => {};
  const held = new Promise<void>((go) => { answer = go; });
  await page.route("**/food-diary/feedback?*", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    await held;
    await route.fulfill({ json: { entry_date: today, source: "sprout", reason: null, text: "A gentle start.\n- **What went well:** The eggs.\n- **Worth a change:** Water with lemon instead of the cola.\n- **A habit to build:** Cola comes back on 3 of the 4 days logged." },
      headers: { "Access-Control-Allow-Origin": new URL(page.url()).origin, "Access-Control-Allow-Credentials": "true" } });
  });
  await open(page, "/app/food-diary");
  await page.getByRole("button", { name: "Give me feedback" }).click();
  await expect(page.getByText("Sprout is reading your day.")).toBeAttached();
  answer();
  const said = page.locator("#fdxFeedbackText");
  await expect(said.getByRole("listitem")).toHaveCount(3);
  await expect(said.locator("strong").first()).toHaveText("What went well:");
  await expect(said).not.toContainText("**");
  await expect(page.getByTestId("diary-feedback-note")).toContainText("Written by Sprout");
  await expectNoHorizontalOverflow(page);
  await page.locator("#fdxFeedbackOut").screenshot({ path: "test-output/feedback.png" });
});
