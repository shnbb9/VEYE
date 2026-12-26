import { expect, test, type Page } from "@playwright/test";
import { ADMIN, ADITYA } from "../fixtures/accounts";
import { adminSignIn, expectAdminHome, memberSignIn, open, confirmDialog } from "../fixtures/helpers";

/* The Daily Health tip switch (owner, 22 Dec 2026). Locally the writer is the
   built-in stand-in, which offers a few fixed tips; what is under test is the
   switch, the draft that waits for the team, and that only a published tip
   reaches a member's dashboard. The local database is also the owner's demo,
   so the entry and the switch are put back as they were. */

const tipRow = (page: Page) => page.getByTestId("content-table").locator("tr", { hasText: "daily_health_tip" });

test("AI drafts the daily tip, the team publishes it, and only then members see it", async ({ browser, page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);

  // What the entry says now, to put back at the end.
  await open(page, "/admin/content?group=member_copy");
  await expect(page.getByTestId("content-table")).toBeVisible();
  const existed = (await tipRow(page).count()) > 0;
  let originalBody = "", originalStatus = "";
  if (existed) {
    originalStatus = ((await tipRow(page).locator(".chip").textContent()) ?? "").trim();
    await tipRow(page).getByRole("button", { name: "Edit" }).click();
    originalBody = await page.locator("#ce-body").inputValue();
    await page.getByRole("button", { name: "Cancel" }).click();
  }

  await open(page, "/admin/settings?section=product");
  const card = page.getByTestId("daily-tip-card");
  await expect(card).toBeVisible();
  const modes = ["team", "ai_review", "ai_auto"] as const;
  await expect(card.locator('input[name="dailyTipMode"]:checked')).toHaveCount(1);
  const states = await Promise.all(modes.map((m) => page.getByTestId(`daily-tip-mode-${m}`).isChecked()));
  const originalMode = modes[states.indexOf(true)];
  if (originalMode === "ai_review") {
    await page.getByTestId("daily-tip-mode-team").check();
    await expect(page.getByTestId("daily-tip-notice")).toContainText("Saved");
  }
  await page.getByTestId("daily-tip-mode-ai_review").check();
  await expect(page.getByTestId("daily-tip-notice")).toContainText("Saved");
  await expect(page.getByTestId("daily-tip-mode-ai_review")).toBeChecked();

  await page.getByTestId("daily-tip-write").click();
  await expect(page.getByTestId("daily-tip-notice")).toContainText("A new tip was written");
  const draft = page.getByTestId("daily-tip-row").filter({ has: page.locator('[data-testid="daily-tip-publish"]') }).first();
  await expect(draft).toHaveAttribute("data-status", "draft");
  const text = ((await draft.locator(".rowitem__title").textContent()) ?? "").trim();
  expect(text.length).toBeGreaterThan(20);

  // A draft is not on anybody's dashboard.
  const member = await (await browser.newContext()).newPage();
  await memberSignIn(member, ADITYA.email, ADITYA.password);
  await expect(member).toHaveURL(/\/app/);
  await expect(member.getByTestId("daily-tip")).not.toContainText(text);

  await draft.getByTestId("daily-tip-publish").click();
  await expect(page.getByTestId("daily-tip-notice")).toContainText("Published");
  await expect(page.getByTestId("daily-tip-row").filter({ hasText: text }).first()).toHaveAttribute("data-status", "published");
  await member.reload();
  await expect(member.getByTestId("daily-tip")).toContainText(text);
  await member.context().close();

  // The switch back where it was, and the entry back to its own words and state.
  await page.getByTestId(`daily-tip-mode-${originalMode}`).check();
  await expect(page.getByTestId(`daily-tip-mode-${originalMode}`)).toBeChecked();
  await open(page, "/admin/content?group=member_copy");
  if (existed) {
    await tipRow(page).getByRole("button", { name: "Edit" }).click();
    await page.locator("#ce-body").fill(originalBody);
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-save")).toHaveCount(0);
    if (originalStatus !== "Published") { await tipRow(page).getByRole("button", { name: "Unpublish" }).click(); await confirmDialog(page); }
    await expect(tipRow(page).locator(".chip")).toHaveText(originalStatus);
  } else {
    await tipRow(page).getByRole("button", { name: "Archive" }).click();
    await confirmDialog(page);
  }
});
