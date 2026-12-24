import { expect, test, type Page } from "@playwright/test";
import { ADMIN } from "../fixtures/accounts";
import { adminSignIn, confirmDialog, expectAdminHome, open } from "../fixtures/helpers";

/* The pre-mortem's console states (24 Dec 2026). Failures are made with
 * page.route; no reply in this file reaches the API, so nobody is emailed. */

const NOBODY = "00000000-0000-4000-8000-0000000000aa";

async function signedIn(page: Page) {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
}

test.describe("console states the pre-mortem asked for", () => {
  test("Member 360 says \"not found\" only for a 404, and offers Try again otherwise", async ({ page }) => {
    await signedIn(page);
    let status = 503;
    await page.route(`**/api/v1/admin/members/${NOBODY}`, (route) => route.fulfill({
      status, contentType: "application/json",
      body: JSON.stringify({ detail: status === 404 ? "That member was not found." : "Service unavailable." }),
    }));
    await open(page, `/admin/members/${NOBODY}`);
    await expect(page.getByRole("heading", { name: "This member could not be loaded" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "That member was not found" })).toHaveCount(0);

    status = 404;
    await page.getByTestId("member-load-failed").getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("heading", { name: "That member was not found" })).toBeVisible();
  });

  test("a reply sent again after no answer carries the same key, and switching away asks first", async ({ page }) => {
    await signedIn(page);
    const keys: string[] = [];
    await page.route("**/api/v1/admin/requests/*/reply", async (route) => {
      keys.push((route.request().postDataJSON() as { idempotency_key: string }).idempotency_key);
      await route.abort("failed");
    });
    await open(page, "/admin/requests?view=all");
    const rows = page.locator("[data-rq]");
    await expect(rows.first()).toBeVisible();
    const count = await rows.count();

    // A request someone can be answered on (it has an address), and another one.
    let answerable = -1;
    for (let index = 0; index < Math.min(count, 12) && answerable < 0; index += 1) {
      await rows.nth(index).click();
      if (await page.locator("#rqReply").count()) answerable = index;
    }
    test.skip(answerable < 0 || count < 2, "needs two requests, one with an email address");
    const other = answerable === 0 ? 1 : 0;

    const reply = page.locator("#rqReply");
    await reply.fill("E2E reply that never leaves this test.");
    const send = page.getByTestId("request-send-reply");
    await send.click();
    await expect(page.locator(".errorbar")).toContainText("cannot be reached");
    await expect(reply).toHaveValue("E2E reply that never leaves this test.");
    await send.click();
    await expect.poll(() => keys.length).toBe(2);
    expect(keys[0]).toMatch(/^reply-[0-9a-f]{32}$/);
    expect(keys[1]).toBe(keys[0]);

    // Switching to another request with an unsent reply asks; "Keep writing" keeps it.
    await rows.nth(other).click();
    expect(await confirmDialog(page, false)).toContain("Discard this reply?");
    await expect(rows.nth(answerable)).toHaveClass(/is-active/);
    await expect(reply).toHaveValue("E2E reply that never leaves this test.");

    // "Discard reply" moves on, and the words do not follow.
    await rows.nth(other).click();
    await confirmDialog(page, true);
    await expect(rows.nth(other)).toHaveClass(/is-active/);
    if (await page.locator("#rqReply").count()) await expect(page.locator("#rqReply")).toHaveValue("");
  });
});
