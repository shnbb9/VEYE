import { expect, test, type Browser, type Page } from "@playwright/test";
import { freshMember } from "../fixtures/accounts";
import { open, sendAs, signUpMember } from "../fixtures/helpers";

/* The colleague's UAT sheet of 22 Dec 2026, on the screens: each row that was a
   real defect, or a change the owner chose, as a member or visitor sees it. */

async function member(browser: Browser, viewport = { width: 1440, height: 900 }): Promise<Page> {
  const page = await (await browser.newContext({ viewport })).newPage();
  await signUpMember(page, freshMember("e2e"));
  return page;
}

/** Every element of `selector` ends inside the nearest box that clips it. */
async function nothingCut(page: Page, selector: string): Promise<string[]> {
  return page.evaluate((sel) => [...document.querySelectorAll(sel)].filter((el) => {
    let p = el.parentElement;
    while (p && p !== document.body && getComputedStyle(p).overflowX === "visible") p = p.parentElement;
    if (!p || p === document.body) return false;
    return el.getBoundingClientRect().right > p.getBoundingClientRect().right + 1;
  }).map((el) => (el.textContent || (el as HTMLElement).id || el.tagName).trim().slice(0, 40)), selector);
}

test("row 6: every Health Assessment answer and info button fits its card at tablet and desktop widths", async ({ browser }) => {
  for (const width of [768, 1024, 1440]) {
    const page = await member(browser, { width, height: 1000 });
    await open(page, "/app/progress/health-assessment");
    await expect(page.locator(".assess-row").first()).toBeVisible();
    expect(await page.locator(".assess-row").count()).toBe(11);
    expect(await nothingCut(page, ".assess-row .assess-opt, .assess-row .info-i"), `cut at ${width}px`).toEqual([]);
    await page.context().close();
  }
});

test("row 6: the blood-marker entry fits at 1024 and 1280", async ({ browser }) => {
  for (const width of [1024, 1280]) {
    const page = await member(browser, { width, height: 1000 });
    await open(page, "/app/progress/blood-markers");
    await page.getByRole("tab", { name: "New entry" }).click();
    await expect(page.locator("#lab_aa")).toBeVisible();
    expect(await nothingCut(page, ".lab-form input"), `cut at ${width}px`).toEqual([]);
    await page.context().close();
  }
});

test("rows 4 and 5: the weight shows at once after saving, and an impossible weight is refused in words", async ({ browser }) => {
  const page = await member(browser);
  const loaded = page.waitForResponse((r) => r.url().includes("/members/me/body-composition") && r.request().method() === "GET");
  await open(page, "/app/progress/body-composition");
  await loaded;   // the form fills itself from the history; typing before that is overwritten
  const weight = page.locator("#bmi_weight");
  await expect(weight).toBeVisible();
  await weight.fill("5000");
  await page.getByRole("button", { name: "Save Measurements" }).click();
  await expect(page.getByText("Weight must be between 50 and 1,000 lb.")).toBeVisible();
  await weight.fill("145");
  await page.getByRole("button", { name: "Save Measurements" }).click();
  await expect(page.locator(".bmi-meta-row").filter({ has: page.locator("span", { hasText: /^Weight$/ }) }).locator("strong")).toHaveText("145 lbs");
  await page.context().close();
});

test("row 13: 'Other' on the goals question needs its words before Next", async ({ page }) => {
  await open(page, "/onboarding");
  const next = page.locator(".quiz__btn--next");
  await page.getByRole("button", { name: "Other", exact: true }).first().click();
  await expect(next).toBeDisabled();
  await page.locator(".opt--other input").first().fill("Run a half marathon");
  await expect(next).toBeEnabled();
});

test("rows 14 and 15: no false unread dot; the Beta card informs and asks for nothing", async ({ browser }) => {
  const page = await member(browser);
  await open(page, "/app");
  await expect(page.getByRole("button", { name: "Notifications" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Notifications" }).locator(".badge-dot")).toHaveCount(0);
  // Owner, 24 Dec 2026, restoring 14 Nov: signing up is the Beta Site. The card
  // keeps its title, artwork and approved words, and has no button.
  const card = page.getByTestId("beta-card");
  await expect(card.getByRole("heading", { name: "Join the Beta Test" })).toBeVisible();
  await expect(card.locator("img.beta-card__art")).toBeVisible();
  await expect(card).toContainText("When you Join the Veye Beta Test, you can experience our innovative platform");
  await expect(card.getByRole("button")).toHaveCount(0);
  await expect(card.getByRole("link")).toHaveCount(0);
  const refused = await sendAs(page, "POST", "/api/v1/members/me/requests", { kind: "join_beta", page: "/app" });
  expect(refused.status).toBe(422);
  await page.context().close();
});

test("row 16: the HOMA-IR guide states its units", async ({ browser }) => {
  const page = await member(browser);
  await open(page, "/app/progress/blood-markers");
  await page.getByRole("tab", { name: "New entry" }).click();
  await page.locator("#lab_insulin").fill("5");
  await page.locator("#lab_glucose").fill("90");
  await page.getByRole("button", { name: /save markers/i }).click();
  const guide = page.locator(".interp-guide");
  await guide.getByRole("button", { name: /HOMA-IR/ }).click();
  await expect(guide).toContainText("fasting glucose in mmol/L) / 22.5");
  await expect(guide).toContainText("/ 405");
  await page.context().close();
});

test("rows 7, 8 and 17: the privacy page tells the truth, the video can be seen, and Help points to the reset", async ({ page }) => {
  await open(page, "/privacy");
  const policy = page.locator("main, body").first();
  await expect(policy).toContainText("stored on Veye\u2019s own servers");
  await expect(policy).not.toContainText("localStorage");
  await expect(policy).not.toContainText("transmits nothing");
  await expect(policy).not.toContainText("HIPAA");

  await open(page, "/");
  const play = page.locator("#videoPlay");
  await expect(play).toBeVisible();
  expect(await play.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe("rgba(255, 255, 255, 0.08)");

  await open(page, "/help");
  await expect(page.locator(".faq__item[data-key=\"i_forgot_my_password\"]")).toContainText("Forgot your password?");
});
