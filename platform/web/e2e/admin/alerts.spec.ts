import { expect, test, type Page } from "@playwright/test";
import { ADMIN } from "../fixtures/accounts";
import { adminSignIn, expectAdminHome, open, sendAs } from "../fixtures/helpers";

/* Notifications and alerts: the bell, and the page that says what is wrong, what
   to do and who is emailed. What goes wrong is made up here, in the answer to
   the page; that Veye notices it is the API's own tests (test_alerts.py). */

const alert = (over: object) => ({ id: "a1", title: "Part of Veye failed", advice: "Send this to your developer with the time.", opens: "", place: "GET /api/v1/members/me/bell", detail: "ValueError",
  times: 3, first_at: "2027-01-01T09:00:00Z", last_at: "2027-01-01T09:20:00Z", settled_at: null, settled_by: null, closes_itself: false, ...over });
const shown = { open: [alert({}), alert({ id: "a2", title: "Sprout is not answering", place: "Sprout", detail: "", times: 4, closes_itself: true, opens: "/admin/companion/settings/advanced/provider-status" })],
  settled: [alert({ id: "a0", title: "Emails are not leaving", place: "Email", settled_at: "2027-01-01T08:00:00Z" })], waiting: 2, email_on: true, email: "contact@veye.co" };

async function signIn(page: Page) {
  await open(page, "/admin/login");
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
}

test("the bell says what is wrong and who waits, and the page what to do about it", async ({ page }, info) => {
  await signIn(page);
  await page.route("**/api/v1/admin/alerts", (route) => route.fulfill({ json: shown, headers: { "access-control-allow-origin": new URL(page.url()).origin, "access-control-allow-credentials": "true" } }));
  await open(page, "/admin/members");
  await expect(page.getByTestId("alerts-dot")).toBeVisible();
  await page.getByTestId("alerts-bell").click();
  const panel = page.getByTestId("alerts-panel");
  await expect(panel).toContainText("Part of Veye failed");
  await expect(panel).toContainText("2 messages wait for an answer");
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
  await expect(page.getByTestId("alerts-bell")).toBeFocused();

  await page.getByTestId("alerts-bell").click();
  await panel.getByRole("link", { name: "All alerts, and who is emailed" }).click();
  const list = page.getByTestId("alerts-open");
  await expect(list).toContainText("3 times");
  await expect(list).toContainText("It leaves this list by itself when it stops.");
  await expect(list.getByRole("button", { name: "Dealt with" })).toHaveCount(2);
  for (const [width, height] of [[1440, 900], [768, 1024], [375, 812]] as const) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width} wide`).toBeLessThanOrEqual(1);
    for (const title of await page.getByTestId("settings-alerts").locator(".rowitem__title").all())
      expect((await title.boundingBox())!.width, `${await title.textContent()}, ${width} wide`).toBeGreaterThan(140);
    await page.screenshot({ path: info.outputPath(`alerts-${width}.png`), fullPage: true });
  }
  await page.getByTestId("alerts-bell").click();
  await panel.evaluate((element) => Promise.all(element.getAnimations().map((one) => one.finished)));
  const box = (await panel.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(376);
  await page.screenshot({ path: info.outputPath("bell-375.png") });
});

test("who is emailed is saved, and a test arrives there", async ({ page }) => {
  await signIn(page);
  const before = (await sendAs<{ email_on: boolean; email: string }>(page, "GET", "/api/v1/admin/alerts")).body;
  try {
    await open(page, "/admin/settings?section=alerts");
    await page.locator("#alertEmail").fill("tech@demo.veye.test");
    await expect(page.getByTestId("alerts-test")).toBeDisabled();
    await page.getByTestId("alerts-save").click();
    await expect(page.getByTestId("alerts-note")).toHaveText("Saved. Alerts go to tech@demo.veye.test.");
    await page.getByTestId("alerts-test").click();
    await expect(page.getByTestId("alerts-note")).toHaveText("A test is on its way to tech@demo.veye.test.");
    await page.reload();
    await expect(page.locator("#alertEmail")).toHaveValue("tech@demo.veye.test");
  } finally {
    await sendAs(page, "PUT", "/api/v1/admin/alerts/settings", { email_on: before.email_on, email: before.email });
  }
});
