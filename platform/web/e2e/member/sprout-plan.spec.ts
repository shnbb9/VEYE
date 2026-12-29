import { expect, test, type Page } from "@playwright/test";
import { freshMember } from "../fixtures/accounts";
import { confirmDialog, expectNoHorizontalOverflow, open, signUpMember } from "../fixtures/helpers";

/* Planning a day of meals with Sprout: started from Meal Planning, put together
   in the conversation, saved by the member and by nobody else. And a reply
   that is set out as a list or a table is drawn as one. The model is the local
   stand-in; the times, and what may be in the day, are the application's. */

async function say(page: Page, text: string) {
  const answered = page.waitForResponse((r) => r.url().endsWith("/api/v1/companion/messages") && r.request().method() === "POST");
  await page.locator("#chatInput").fill(text);
  await expect(page.locator(".chat-send")).toBeEnabled();
  await page.locator("#chatInput").press("Enter");
  return (await (await answered).json()) as { reply: string; plan: { meals: { time: string }[] } | null };
}

test("a day is planned from Meal Planning, survives a reload, and is saved once the member says so", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app/meal-planning");
  await page.locator("#daysBotBtn").click();
  await expect(page).toHaveURL(/\/app\/companion$/);
  await expect(page.locator(".msg-row.user")).toHaveText(/Help me plan a day of meals\./);
  await expect(page.locator(".msg-row.bot:not(.msg-typing)")).toHaveCount(1);
  const day = page.getByTestId("planned-day");
  await expect(day, "nothing is filled in before they have said anything").toHaveCount(0);

  const reply = await say(page, "you decide, up at 7, bed at 10:30");
  expect(reply.plan?.meals.map((meal) => meal.time)).toEqual(["08:00", "13:00", "18:00"]);
  await expect(day.getByRole("listitem")).toHaveCount(3);
  await expect(day).toContainText("Salmon, asparagus, lentils, olive oil");
  await expect(day.getByRole("button", { name: "Save to Meal Planning" }), "the whole card is in view").toBeInViewport({ ratio: 1 });
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoHorizontalOverflow(page);
  await page.screenshot({ path: "test-output/planned-day-phone.png" });
  await page.reload();
  await expect(day.getByRole("listitem")).toHaveCount(3);

  await day.getByRole("button", { name: "Save to Meal Planning" }).click();
  await expect(day).toHaveCount(0);
  await page.getByRole("button", { name: "Open Meal Planning" }).click();
  await expect(page).toHaveURL(/\/app\/meal-planning$/);
  await expect(page.locator(".day-card")).toHaveCount(1);
  await expect(page.locator(".day-card")).toContainText("My day with Sprout");
  await expect(page.locator(".day-card")).toContainText("Breakfast 08:00");
});

test("stopping is asked about, and leaves nothing behind", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app/companion");
  await expect(page.locator(".msg-row.bot").first()).toBeVisible();
  await say(page, "make me a meal plan, up at 7, bed at 10");
  const day = page.getByTestId("planned-day");
  await day.getByRole("button", { name: "Stop planning" }).click();
  expect(await confirmDialog(page, false)).toContain("is not kept");
  await expect(day).toBeVisible();
  await day.getByRole("button", { name: "Stop planning" }).click();
  await confirmDialog(page);
  await expect(day).toHaveCount(0);
  await open(page, "/app/meal-planning");
  await expect(page.getByRole("heading", { name: "Create your first day" })).toBeVisible();
});

test("a reply with a list and a table is drawn as one, and its words stay words", async ({ page }) => {
  await signUpMember(page, freshMember("e2e"));
  await page.route("**/api/v1/companion/messages", async (route) => {
    const answer = await route.fetch();
    await route.fulfill({ response: answer, json: { ...(await answer.json()), reply: "Two ideas:\n- **Eggs** with spinach\n- <b>Tofu</b>\n\n| Food | How often |\n|---|---|\n| Pasta | Now and then |" } });
  });
  await open(page, "/app/companion");
  await expect(page.locator(".msg-row.bot").first()).toBeVisible();
  await say(page, "compare pasta and eggs in a table");
  const bubble = page.locator(".msg-row.bot .msg-bubble").last();
  await expect(bubble.getByRole("cell", { name: "Now and then" })).toBeVisible();
  await expect(bubble.getByRole("listitem")).toHaveText(["Eggs with spinach", "<b>Tofu</b>"]);
  await expect(bubble.locator("strong")).toHaveText("Eggs");
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoHorizontalOverflow(page);
});
