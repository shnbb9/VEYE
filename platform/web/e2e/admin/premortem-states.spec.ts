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

test.describe("Sprout trace record retention", () => {
  test("the period is chosen from four, saved, and nothing is deleted from the screen", async ({ page }) => {
    await signedIn(page);
    let kept = 90;
    const saved: unknown[] = [];
    await page.route("**/api/v1/admin/companion/advanced/ai-monitoring/retention", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { days: number };
        saved.push(body);
        kept = body.days;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ days: kept }) });
    });
    await open(page, "/admin/companion/settings/advanced/ai-monitoring");
    const card = page.getByTestId("trace-retention");
    await expect(card).toContainText("Older trace records are deleted automatically.");
    const select = card.getByTestId("trace-retention-select");
    await expect(select).toHaveValue("90");
    await expect(select.locator("option")).toHaveText(["1 month", "3 months", "6 months", "1 year"]);
    await select.selectOption({ label: "6 months" });
    await expect(card.getByTestId("trace-retention-note")).toContainText("6 months");
    expect(saved).toEqual([{ days: 180 }]);
    await expect(card.getByRole("button", { name: /delete/i })).toHaveCount(0);
  });

  test("a period that did not load is not guessed", async ({ page }) => {
    await signedIn(page);
    await page.route("**/api/v1/admin/companion/advanced/ai-monitoring/retention", (route) =>
      route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Service unavailable."}' }));
    await open(page, "/admin/companion/settings/advanced/ai-monitoring");
    await expect(page.getByTestId("trace-retention-failed")).toBeVisible();
    await expect(page.getByTestId("trace-retention-select")).toBeDisabled();
  });
});

test.describe("Sprout conversation retention", () => {
  test("until the account is deleted by default, four periods besides, saved as the API's values", async ({ page }) => {
    await signedIn(page);
    let kept: string | number = "until_account_deleted";
    const saved: unknown[] = [];
    await page.route("**/api/v1/admin/companion/advanced/conversation-retention", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { keep: string | number };
        saved.push(body);
        kept = body.keep;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ keep: kept }) });
    });
    await open(page, "/admin/companion/settings/advanced/ai-monitoring");
    const card = page.getByTestId("conversation-retention");
    await expect(card).toContainText("Conversations older than this are deleted automatically. Conversations linked to a safety hand-over are always kept.");
    const select = card.getByTestId("conversation-retention-select");
    await expect(select).toHaveValue("until_account_deleted");
    await expect(select.locator("option")).toHaveText(["Until the member's account is deleted", "1 month", "3 months", "6 months", "1 year"]);

    await select.selectOption({ label: "3 months" });
    await expect(card.getByTestId("conversation-retention-note")).toContainText("3 months");
    await select.selectOption({ label: "Until the member's account is deleted" });
    await expect(card.getByTestId("conversation-retention-note")).toContainText("until the member's account is deleted");
    expect(saved).toEqual([{ keep: 90 }, { keep: "until_account_deleted" }]);
    await expect(card.getByRole("button", { name: /delete/i })).toHaveCount(0);
  });

  test("a period that did not load is not guessed, and Try again reads it", async ({ page }) => {
    await signedIn(page);
    let down = true;
    await page.route("**/api/v1/admin/companion/advanced/conversation-retention", (route) => (down
      ? route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Service unavailable."}' })
      : route.fulfill({ status: 200, contentType: "application/json", body: '{"keep":180}' })));
    await open(page, "/admin/companion/settings/advanced/ai-monitoring");
    const failed = page.getByTestId("conversation-retention-failed");
    await expect(failed).toBeVisible();
    await expect(page.getByTestId("conversation-retention-select")).toBeDisabled();

    down = false;
    await failed.getByRole("button", { name: "Try again" }).click();
    await expect(failed).toHaveCount(0);
    await expect(page.getByTestId("conversation-retention-select")).toHaveValue("180");
    await expect(page.getByTestId("conversation-retention-select")).toBeEnabled();
  });
});
