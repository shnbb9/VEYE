import { expect, test } from "@playwright/test";
import { ADMIN, freshMember } from "../fixtures/accounts";
import { adminSignIn, confirmDialog, expectAdminHome, expectNoHorizontalOverflow, open, signUpMember } from "../fixtures/helpers";

/* A food a member adds, from their list to the team and back: approved, put on
   the list for everyone, and taken off again (owner, 30 Dec 2026). */

test("the team reviews a food a member added, and can put it on the list for everyone", async ({ browser }) => {
  const food = `QA loaf ${Date.now().toString(36)}`;
  const page = await (await browser.newContext()).newPage();
  await signUpMember(page, freshMember("e2e"));
  const proteins = async () => { await open(page, "/app/food-choices"); await page.locator('[data-cat-cta="proteins"]').click(); };
  await proteins();
  await page.locator("#fcCustomInput").fill(food);
  await page.locator('[data-fc-tier="fair"]').click();
  await page.locator("#fcCustomAdd").click();
  const mine = page.locator("#fcCustomList .fc-custom-chip").filter({ hasText: food });
  await expect(mine).toContainText("Pending Review");

  const admin = await (await browser.newContext()).newPage();
  await adminSignIn(admin, ADMIN.email, ADMIN.password);
  await expectAdminHome(admin);
  await open(admin, "/admin/care");
  await admin.getByRole("link", { name: /^Custom foods/ }).click();
  await expect(admin).toHaveURL(/\/admin\/care\/custom-foods$/);
  const row = admin.getByTestId("custom-food").filter({ hasText: food });
  await expect(row).toContainText("added by 1 member");
  await row.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(admin.getByTestId("food-note")).toContainText(`${food} is approved`);
  await expect(row).toHaveCount(0);
  await proteins();
  await expect(mine).toContainText("Approved by Veye");
  await expect(mine, "their own label stays").toContainText("Fair");
  await page.getByRole("button", { name: /^Notifications/ }).click();
  await expect(page.getByTestId("bell-panel")).toContainText(`${food} was approved by the Veye team.`);

  await admin.getByRole("button", { name: /^Reviewed/ }).click();
  await row.getByRole("button", { name: "Add to the list for everyone" }).click();
  const drawer = admin.getByRole("dialog");
  await expect(drawer.getByRole("button", { name: "Add to the list" })).toBeDisabled();
  await drawer.getByLabel("Where does it belong?").selectOption("Fair");
  await drawer.getByRole("button", { name: "Add to the list" }).click();
  await expect(row).toContainText("On the list for everyone");
  await proteins();
  const listed = page.locator(`.fc-food-row[data-name="${food}"]`);
  await expect(listed).toHaveAttribute("aria-checked", "true");
  await expect(mine).toHaveCount(0);

  await row.getByRole("button", { name: "Take off the list" }).click();
  await confirmDialog(admin);
  await expect(row.getByRole("button", { name: "Add to the list for everyone" })).toBeVisible();
  await proteins();
  await expect(mine).toContainText("Approved by Veye");
  await expect(listed).toHaveCount(0);

  await row.getByRole("button", { name: "Do not approve" }).click();
  await admin.getByLabel(/A line for the member/).fill("Please use the name on the packet.");
  await admin.getByRole("dialog").getByRole("button", { name: "Do not approve" }).click();
  await proteins();
  await expect(mine).toContainText("Not approved");
  await expect(page.locator("#fcDetail")).toContainText("Please use the name on the packet.");
  for (const shown of [page, admin]) { await shown.setViewportSize({ width: 390, height: 844 }); await expectNoHorizontalOverflow(shown); }
  await admin.screenshot({ path: "test-output/custom-foods-phone.png" });
});
