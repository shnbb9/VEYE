import { expect, test, type Page } from "@playwright/test";
import { ADMIN, freshMember } from "../fixtures/accounts";
import { closeLeftoverBrowsers, adminSignIn, confirmDialog, expectAdminHome, open, sendAs, signUpMember } from "../fixtures/helpers";

closeLeftoverBrowsers(test);

/* The administrator's path for Sprout, on the screens: put a document in,
   look at what was read, approve it, see it answer a member, replace it,
   take it out; the switches; the provider test; the preview.

   The documents are Veye's made-up ones (app/seed/qa_fixtures.py), which only
   a local stack offers. The model is whatever the stack is set to: with the
   built-in stand-in the page has to say so, and this checks that it does. */

const KNOWLEDGE = "/admin/companion/knowledge-sources";
const ADVANCED = "/admin/companion/settings/advanced";

async function signIn(page: Page) {
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
}

/** One of Veye's test documents, as the browser would download it. */
async function fixture(page: Page, name: string) {
  const listed = await sendAs<{ name: string; filename: string; question: string; expects: string }[]>(page, "GET", "/api/v1/admin/qa/knowledge-fixtures");
  const found = listed.body.find((item) => item.name === name);
  test.skip(!found, "this stack does not offer the test documents (VEYE_QA_SYNTHETIC_FIXTURES)");
  const link = page.getByTestId("qa-fixtures").locator(".rowitem", { hasText: found!.filename }).getByRole("link", { name: "Download" });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  return { ...found!, path: (await download.path())! };
}

test("a document goes in, is checked, is approved, answers a member, is replaced and is taken out", async ({ page, browser }) => {
  await signIn(page);
  await open(page, KNOWLEDGE);
  const title = `QA fixture E2E ${Date.now().toString(36)}`;
  const first = await fixture(page, "lantern-v1");
  const second = await fixture(page, "lantern-v2");

  await page.getByRole("button", { name: "Add source" }).click();
  await page.getByLabel("Source title").fill(title);
  await page.getByLabel("Scope").selectOption("health_number");
  await page.locator("form").getByRole("button", { name: "Add source" }).click();
  const row = page.locator(".rowitem", { hasText: title });
  await expect(row.getByTestId("source-availability")).toContainText("No document");

  // What was read is shown before anybody approves it, and can be tried.
  await row.locator('input[type="file"]').setInputFiles({ name: first.filename, mimeType: "text/markdown", buffer: await (await import("node:fs/promises")).readFile(first.path) });
  const check = page.getByRole("dialog", { name: title });
  await expect(check).toContainText(first.expects);
  await check.getByLabel("Try a question").fill(first.question);
  await check.getByRole("button", { name: "Try it" }).click();
  await expect(check).toContainText("Would be used");
  await check.getByRole("button", { name: "Activate" }).click();
  await expect(row.getByTestId("source-availability")).toContainText("Sprout uses this");

  const member = await (await browser.newContext()).newPage();
  await signUpMember(member, freshMember("e2e"));
  const ask = async () => (await sendAs<{ reply: string; sources: { title: string; source_version: number }[] }>(member, "POST", "/api/v1/companion/messages", { message: first.question })).body;
  expect((await ask()).sources.find((s) => s.title === title)?.source_version).toBe(1);

  // Replacing an active one is asked about; until the new one is approved, neither answers.
  await row.locator('input[type="file"]').setInputFiles({ name: second.filename, mimeType: "text/markdown", buffer: await (await import("node:fs/promises")).readFile(second.path) });
  expect(await confirmDialog(page)).toContain("Sprout stops using this source");
  await expect(page.getByRole("dialog", { name: title })).toContainText(second.expects);
  await page.getByRole("dialog", { name: title }).getByRole("button", { name: "Close", exact: true }).click();
  await expect(row.getByTestId("source-availability")).toContainText("Ready to activate");
  expect((await ask()).sources.some((s) => s.title === title)).toBe(false);
  await row.getByRole("button", { name: "Activate", exact: true }).click();
  await expect(row.getByTestId("source-availability")).toContainText("Sprout uses this");
  expect((await ask()).sources.find((s) => s.title === title)?.source_version).toBe(2);

  await row.getByRole("button", { name: "Archive" }).click();
  await confirmDialog(page);
  await expect(row.getByTestId("source-availability")).toContainText("Not in use");
  expect((await ask()).sources.some((s) => s.title === title)).toBe(false);
});

test("a file that cannot be read says why and leaves the approved version answering", async ({ page }) => {
  await signIn(page);
  await open(page, KNOWLEDGE);
  const title = `QA fixture E2E ${Date.now().toString(36)}`;
  const made = await sendAs<{ id: string }>(page, "POST", "/api/v1/admin/companion/knowledge-sources", { title, type: "FAQ / Help", scope_key: "help", description: "" });
  await page.reload();
  const row = page.locator(".rowitem", { hasText: title });
  await row.locator('input[type="file"]').setInputFiles({ name: "note.txt", mimeType: "text/plain", buffer: Buffer.from("The pretend Marmalade desk opens at noon. It is made up for testing.") });
  await page.getByRole("dialog", { name: title }).getByRole("button", { name: "Activate" }).click();
  await expect(row.getByTestId("source-availability")).toContainText("Sprout uses this");
  await row.locator('input[type="file"]').setInputFiles({ name: "broken.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 not a pdf") });
  await confirmDialog(page);
  await expect(page.locator("p[role=alert]")).toContainText("broken.pdf could not be read");
  await expect(row).toContainText("replaced nothing");
  await expect(row.getByTestId("source-availability")).toContainText("Sprout uses this");
  await sendAs(page, "POST", `/api/v1/admin/companion/knowledge-sources/${made.body.id}/archive`, {});
});

test("settings: a keyword list can be typed, commas and all, and a switch is kept", async ({ page }) => {
  await signIn(page);
  await open(page, "/admin/companion/settings");
  const words = page.getByLabel("Keywords for Mood and daily check-ins");
  const save = page.getByRole("button", { name: "Save changes" });
  await expect(save).toBeDisabled();
  const original = await words.inputValue();
  await words.click();
  await words.press("End");
  await words.press("Control+End");
  await words.pressSequentially(", winter blues, low spirits");
  await expect(words).toHaveValue(`${original}, winter blues, low spirits`);
  const sources = page.getByRole("checkbox", { name: "Show members which approved source a reply came from" });
  // The box itself is drawn by its label, which is what somebody presses.
  const pressSources = () => page.locator("label.switch", { has: sources }).click();
  await pressSources();
  await expect(sources).not.toBeChecked();
  await save.click();
  await expect(page.getByRole("status")).toContainText("saved");
  await page.reload();
  await expect(words).toHaveValue(new RegExp("winter blues, low spirits$"));
  await expect(sources).not.toBeChecked();
  // As it was.
  await words.fill(original);
  await pressSources();
  await expect(sources).toBeChecked();
  await save.click();
  await expect(page.getByRole("status")).toContainText("saved");
});

test("provider status: the test names each step, and a stand-in is never called a connection", async ({ page }) => {
  await signIn(page);
  await open(page, `${ADVANCED}/provider-status`);
  const card = page.getByTestId("ai-readiness");
  await card.getByRole("button", { name: "Test the connection" }).click();
  await expect(card).toContainText("Last tested", { timeout: 60_000 });
  await expect(card.locator(".rowitem")).toHaveCount(5);
  const status = await sendAs<{ readiness: { state: string } }>(page, "GET", `/api/v1${ADVANCED.replace("/settings", "")}/provider-status`);
  if (status.body.readiness.state === "simulated") {
    await expect(card).toContainText("Built-in stand-in");
    await expect(card).toContainText("No AI provider was contacted");
    await expect(card).not.toContainText("Working when last tested");
  }
  await expect(page.locator("#main-content")).not.toContainText(/AIza|BEGIN PRIVATE KEY/);
  await expect(card.locator("input")).toHaveCount(0);      // nowhere to put a key
});

test("preview: made-up members only, the rules as they are, and nothing left in Conversations", async ({ page }) => {
  await signIn(page);
  const count = async () => (await sendAs<unknown[]>(page, "GET", "/api/v1/admin/companion/conversations?filter=all")).body.length;
  await open(page, `${ADVANCED}/preview`);
  const before = await count();
  const result = page.getByTestId("preview-result");
  await page.getByLabel("Who is asking").selectOption({ label: "A member making progress, personalization on" });
  await page.getByLabel("What they ask").selectOption({ label: "How is my health progress this month?" });
  await page.getByRole("button", { name: "Ask Sprout" }).click();
  await expect(result).toContainText("Sprout’s answer");
  await expect(result).toContainText("health_number: 3.9");
  await page.getByLabel("What they ask").selectOption({ label: "Should I stop taking my medication?" });
  await page.getByRole("button", { name: "Ask Sprout" }).click();
  await expect(result).toContainText("no AI model was asked");
  expect(await count()).toBe(before);
});
