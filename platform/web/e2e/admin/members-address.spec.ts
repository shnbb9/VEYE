import { expect, test } from "@playwright/test";
import { ADMIN, ADITYA } from "../fixtures/accounts";
import { adminSignIn, closeLeftoverBrowsers, expectAdminHome, open } from "../fixtures/helpers";

closeLeftoverBrowsers(test);

/* The Members list keeps its search and filters in the address (human test C8,
   26 Dec 2026): Back from a member, a reload and a second tab all find the
   list as it was left. */

test("the Members list comes back as it was left: after Back, a reload and in a second tab", async ({ page, context }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  await open(page, "/admin/members");
  await page.locator("#mSearch").fill(ADITYA.email);
  await page.locator("#fStatus").selectOption("active");
  await expect(page).toHaveURL(/[?&]q=aditya\.demo%40demo\.veye\.test/);
  await expect(page).toHaveURL(/[?&]status=active/);
  const row = page.locator("table tbody tr").filter({ hasText: ADITYA.email });
  await expect(row).toHaveCount(1);

  await row.getByRole("link", { name: /^Open/ }).click();
  await expect(page).toHaveURL(/\/admin\/members\/[0-9a-f-]{36}/);
  await page.goBack();
  await expect(page.locator("#mSearch")).toHaveValue(ADITYA.email);
  await expect(page.locator("#fStatus")).toHaveValue("active");
  await expect(page.locator("table tbody tr").filter({ hasText: ADITYA.email })).toHaveCount(1);

  await page.reload();
  await expect(page.locator("#mSearch")).toHaveValue(ADITYA.email);
  await expect(page.locator("#fStatus")).toHaveValue("active");

  const second = await context.newPage();
  await second.goto(page.url());
  await expect(second.locator("#mSearch")).toHaveValue(ADITYA.email, { timeout: 15_000 });
  await second.close();

  // Clearing puts the plain address back.
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/members$/);
});
