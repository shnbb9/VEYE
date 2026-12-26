import { expect, test } from "@playwright/test";
import { ADMIN } from "../fixtures/accounts";
import { adminSignIn, closeLeftoverBrowsers, confirmDialog, expectAdminHome, open } from "../fixtures/helpers";

closeLeftoverBrowsers(test);

/* Content's editor (human test C5 and C6, 26 Dec 2026): typed words are asked
   about before Escape, the scrim or Cancel drops them, and they survive the page
   going away (a session that ends sends the person to sign in and back). */

test("a Content entry being written is asked about before it closes, and comes back after the page goes away", async ({ page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await open(page, "/admin/content?group=help_faq");
  await page.getByRole("button", { name: "New entry" }).first().click();
  const title = `Draft kept ${Date.now()}`;
  await page.locator("#ce-title").fill(title);

  // Escape asks; keeping it leaves the words in the box.
  await page.keyboard.press("Escape");
  await confirmDialog(page, false);
  await expect(page.locator("#ce-title")).toHaveValue(title);

  // The page goes away and comes back: the editor reopens with the words and says why.
  await page.reload();
  await expect(page.locator("#ce-title")).toHaveValue(title, { timeout: 15_000 });
  await expect(page.locator(".drawer")).toContainText("Your session ended before this was saved");

  // Discarding is a choice, and it is final: nothing comes back after it.
  await page.getByRole("button", { name: "Cancel" }).click();
  await confirmDialog(page);
  await expect(page.locator("#ce-title")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "New entry" }).first()).toBeVisible();
  await expect(page.locator("#ce-title")).toHaveCount(0);
});
