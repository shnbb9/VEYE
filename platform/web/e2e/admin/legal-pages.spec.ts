import { expect, test } from "@playwright/test";
import { ADMIN } from "../fixtures/accounts";
import { adminSignIn, closeLeftoverBrowsers, confirmDialog, expectAdminHome, open } from "../fixtures/helpers";

closeLeftoverBrowsers(test);

/* Settings -> Privacy and Terms (owner, 26 Dec 2026): the editor starts from
   the wording the site shows, the preview follows the typing, a draft is kept
   and discarded without touching the live page, and leaving with unsaved
   changes asks first. Publishing is covered by tests/test_legal_pages.py so
   that this run never changes the public pages of the local stack. */

test("the Privacy Policy is edited beside its preview, and a draft never reaches the site", async ({ page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await open(page, "/admin/settings?section=legal");
  const card = page.getByTestId("legal-pages");
  await expect(card.getByTestId("legal-live")).toBeVisible();

  const area = card.getByTestId("legal-body").getByRole("textbox");
  await expect(area).not.toBeEmpty();
  const preview = card.getByTestId("legal-preview");
  await expect(preview.locator(".richtext")).not.toBeEmpty();

  // Typing reaches the preview; a word nobody wrote is escaped, not run.
  const marker = `Draft line ${Date.now()} <b>not bold</b>`;
  await area.click();
  await page.keyboard.press("Control+End");
  await page.keyboard.press("Enter");
  await page.keyboard.type(marker);
  await expect(preview).toContainText(marker);

  // Another page with unsaved changes asks first; staying keeps the words.
  await card.getByTestId("legal-tab-terms").click();
  await confirmDialog(page, false);
  await expect(preview).toContainText(marker);

  await card.getByTestId("legal-save").click();
  await expect(card.getByTestId("legal-note")).toContainText("Draft saved");

  const site = await page.context().newPage();
  await site.goto("/privacy");
  await expect(site.locator(".terms")).toBeVisible();
  await expect(site.locator(".terms")).not.toContainText(marker);
  await site.close();

  await card.getByTestId("legal-discard").click();
  await confirmDialog(page);
  await expect(card.getByTestId("legal-note")).toContainText("Draft discarded");
  await expect(preview).not.toContainText(marker);

  // The Terms open from their own wording.
  await card.getByTestId("legal-tab-terms").click();
  await expect(card.getByTestId("legal-title")).toHaveValue(/Terms/);
  await expect(card.getByTestId("legal-preview").locator(".richtext")).toContainText(/Terms of Use|Veye/);
});
