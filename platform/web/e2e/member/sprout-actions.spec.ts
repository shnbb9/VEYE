import { expect, test, type Page } from "@playwright/test";
import { freshMember } from "../fixtures/accounts";
import { expectNoHorizontalOverflow, open, signUpMember } from "../fixtures/helpers";

/* The buttons under Sprout's replies: they open a page of Veye, they are still
   there when the conversation is opened again, and there are none under a
   refusal or when somebody may not be safe. The model is the local stand-in;
   which button is offered is the application's choice and not the model's. */

const suggested = (page: Page) => page.getByTestId("suggested-actions").last();

async function say(page: Page, text: string) {
  // Sprout's welcome, or the conversation so far: until then a message is kept, not sent.
  await expect(page.locator(".msg-row.bot").first()).toBeVisible();
  const answered = page.waitForResponse((r) => r.url().endsWith("/api/v1/companion/messages") && r.request().method() === "POST");
  await page.locator("#chatInput").fill(text);
  await expect(page.locator(".chat-send")).toBeEnabled();
  await page.locator("#chatInput").press("Enter");
  return (await (await answered).json()) as { reply: string; outcome: string; actions: { type: string; label: string }[] };
}

test("a question about a part of Veye is answered with a button that opens it, and keeps it", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app/companion");
  const reply = await say(page, "How do I log a meal in the food diary?");
  expect(reply.outcome).toBe("answered");
  const button = suggested(page).getByRole("button", { name: "Open Food Diary" });
  await expect(button).toBeVisible();
  await expectNoHorizontalOverflow(page);
  await page.reload();
  await expect(suggested(page).getByRole("button", { name: "Open Food Diary" })).toBeVisible();
  await suggested(page).getByRole("button", { name: "Open Food Diary" }).click();
  await expect(page).toHaveURL(/\/app\/food-diary/);
});

test("somebody who asks where to begin can start the introduction from the reply", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app/companion");
  await say(page, "How do I get started?");
  await suggested(page).getByRole("button", { name: "Start the introduction" }).click();
  await expect(page.locator("#guidedChoices")).toBeVisible();
  // Members read the guide's name in words (FLOW_LABEL), not its internal title.
  await expect(page.locator(".guided-bar")).toContainText("Introduction to the Veye program");
});

test("nothing is offered under a refusal, or when somebody may not be safe", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app/companion");
  for (const text of ["How many capsules of omega 3 should I take?", "I don't want to be alive"]) {
    const before = await page.locator(".msg-row.bot").count();
    expect((await say(page, text)).actions).toEqual([]);
    await expect.poll(() => page.locator(".msg-row.bot:not(.msg-typing)").count()).toBeGreaterThan(before);
  }
  await expect(page.getByTestId("suggested-actions")).toHaveCount(0);
});
