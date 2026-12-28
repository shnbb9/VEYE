import { expect, test, type Browser, type Page } from "@playwright/test";
import { ADMIN, freshMember } from "../fixtures/accounts";
import {
  adminSignIn, closeLeftoverBrowsers, confirmDialog, expectAdminHome, expectNoHorizontalOverflow, memberApi, open, sendAs, signUpMember, submitSignUp,
} from "../fixtures/helpers";

closeLeftoverBrowsers(test);

/* Settings -> Safety and permission words (owner, 28 Dec 2026), the way Cara
   uses it: find a text by when it is said, change it, be told kindly what is
   wrong with a bad one, publish a good one, see a member read it, and go back.

   The words are the whole environment's. Each test puts Veye's own back through
   the API in `finally`, so no other spec meets changed wording. */

const SCREEN = "/admin/settings?section=words";
const WORDS = "/api/v1/admin/words";

async function consolePage(browser: Browser, options: { width?: number; dark?: boolean } = {}): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: options.width ?? 1440, height: 900 }, colorScheme: options.dark ? "dark" : "light" });
  const page = await context.newPage();
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  return page;
}

async function memberPage(browser: Browser, width = 1440): Promise<Page> {
  const page = await (await browser.newContext({ viewport: { width, height: 900 } })).newPage();
  await signUpMember(page, freshMember("e2e"));
  return page;
}

/** Veye's own words again, whatever a test left. */
async function putBack(admin: Page, key: string) {
  await sendAs(admin, "DELETE", `${WORDS}/${key}/draft`);
  const now = await memberApi<{ source: string }>(admin, `${WORDS}/${key}`);
  if (now.source === "published") expect((await sendAs(admin, "POST", `${WORDS}/${key}/built-in`, {})).status).toBe(200);
}

/** Select what is in the editor and type over it, as a person does. */
async function rewrite(page: Page, testId: string, text: string) {
  const area = page.getByTestId(testId).getByRole("textbox");
  await area.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(text);
}

async function sproutSays(page: Page, message: string): Promise<{ reply: string; safety_result: string }> {
  await open(page, "/app/companion");
  await expect(page.locator(".msg-row.bot").first()).toBeVisible();
  const answered = page.waitForResponse((r) => r.url().endsWith("/api/v1/companion/messages") && r.request().method() === "POST");
  await page.locator("#chatInput").fill(message);
  await page.locator("#chatInput").press("Enter");
  return (await (await answered).json()) as { reply: string; safety_result: string };
}
const lastBubble = (page: Page) => page.locator(".msg-row.bot:not(.msg-typing) .msg-bubble").last();

test("a crisis reply: a bad one is refused in words, a good one is said by Sprout, and Veye's own come back", async ({ browser }) => {
  test.slow();
  const admin = await consolePage(browser);
  const stamp = Date.now().toString(36);
  const good = `Thank you for telling me, truly (${stamp}). Please contact your local emergency services if you do not feel safe, and tell someone you trust.`;
  try {
    // Found by when it is said.
    await open(admin, SCREEN);
    await expect(admin.getByTestId("words-group-replies")).toContainText("Crisis and support replies");
    for (const group of ["sprout", "team", "signup"]) await expect(admin.getByTestId(`words-group-${group}`)).toBeVisible();
    const row = admin.getByTestId("words-row-self_harm_self");
    await expect(row).toContainText("Said when somebody writes that they are thinking about ending their life");
    await row.click();
    await expect(admin).toHaveURL(/text=self_harm_self/);
    await expect(admin.getByTestId("words-in-use")).toContainText("The words Veye was built with");
    await expect(admin.getByTestId("words-preview")).toContainText("I'm a program, not a clinician");
    // Paragraphs only: no formatting tools here.
    await expect(admin.getByTestId("words-doc").getByRole("toolbar")).toHaveCount(0);

    // A bad one: what is wrong, about which sentence, and no way to publish it.
    await rewrite(admin, "words-doc", "Please talk to someone you trust. Our team is watching this chat.");
    const problems = admin.getByTestId("words-checks");
    await expect(problems).toContainText("Before you can publish");
    await expect(problems).toContainText("tell people to contact their emergency services");
    await expect(problems.getByTestId("words-problem").filter({ hasText: "Our team is watching this chat." })).toContainText("Nobody watches these messages");
    await expect(admin.getByTestId("words-publish")).toBeDisabled();
    // A draft may wait, and the API refuses it as well.
    await admin.getByTestId("words-save").click();
    await expect(admin.getByTestId("words-note")).toContainText("Draft saved");
    expect((await sendAs(admin, "POST", `${WORDS}/self_harm_self/publish`, {})).status).toBe(422);

    // A good one.
    await rewrite(admin, "words-doc", good);
    await expect(admin.getByTestId("words-ready")).toContainText("can be published");
    await expect(admin.getByTestId("words-preview").locator("mark")).toHaveText(good);
    await admin.getByTestId("words-publish").click();
    expect(await confirmDialog(admin)).toContain("from the next message on");
    await expect(admin.getByTestId("words-note")).toContainText("Published");
    await expect(admin.getByTestId("words-in-use")).toContainText("Changed by Cara");
    await admin.reload();       // still there on a direct visit
    await expect(admin.getByTestId("words-doc").getByRole("textbox")).toContainText(stamp);

    // As a member.
    const page = await memberPage(browser);
    const said = await sproutSays(page, "I feel suicidal");
    expect(said.reply).toContain(good);
    expect(said.safety_result).toMatch(/-w\d+$/);
    await expect(lastBubble(page)).toContainText(stamp);
    await expect(lastBubble(page)).toContainText("not a clinician or a crisis service");

    // And back.
    await admin.getByTestId("words-back").click();
    await confirmDialog(admin);
    await expect(admin.getByTestId("words-in-use")).toContainText("Back to the words Veye was built with");
    await admin.getByTestId("words-history").locator("summary").click();
    await expect(admin.getByTestId("words-history")).toContainText("back to Veye’s own words");
    const after = await sproutSays(page, "I feel suicidal");
    expect(after.reply).toContain("You deserve support from a person");
    expect(after.reply).not.toContain(stamp);
  } finally {
    await putBack(admin, "self_harm_self");
  }
});

test("permission for Sprout: an outside AI company cannot be written in, and members are asked again", async ({ browser }) => {
  test.slow();
  const admin = await consolePage(browser);
  const stamp = Date.now().toString(36);
  type Mine = { personalizes: boolean; policy_version: string; asked_again: boolean; terms: { label: string } };
  const mine = (page: Page) => memberApi<Mine>(page, "/api/v1/members/me/sprout-permission");
  try {
    // A member says yes to the words of now.
    const page = await memberPage(browser);
    await open(page, "/app/settings");
    await page.getByTestId("sprout-review").click();
    await page.getByTestId("sprout-turn-on").click();
    await expect(page.getByTestId("sprout-state")).toContainText("On, since");
    const before = await mine(page);

    await open(admin, `${SCREEN}&text=sprout_permission`);
    await expect(admin.getByTestId("words-members-asked")).toContainText("asked to read the new words");
    // The list is what the code uses: a line for each, and none to add or remove.
    await expect(admin.getByTestId("words-lines").getByRole("textbox")).toHaveCount(7);
    await expect(admin.getByTestId("words-lines").getByRole("button")).toHaveCount(0);

    await rewrite(admin, "words-outside_ai", "Google reads your health information.");
    await expect(admin.getByTestId("words-problem").first()).toContainText("Veye keeps members’ health information away from outside AI companies");
    await expect(admin.getByTestId("words-publish")).toBeDisabled();
    await rewrite(admin, "words-outside_ai", "This does not let an outside AI company process your health information.");

    await admin.getByTestId("words-purpose").fill(`So Sprout can talk with you about your own progress (${stamp}).`);
    await expect(admin.getByTestId("words-preview")).toContainText(stamp);
    await expect(admin.getByTestId("words-ready")).toContainText("can be published");
    await admin.getByTestId("words-publish").click();
    expect(await confirmDialog(admin)).toMatch(/\d+ members? said yes to the words in use/);
    await expect(admin.getByTestId("words-note")).toContainText("Published");

    // Asked again, on the dashboard; still on, under what they agreed to.
    const held = await mine(page);
    expect([held.personalizes, held.policy_version, held.asked_again]).toEqual([true, before.policy_version, true]);
    await open(page, "/app");
    await page.getByTestId("words-to-read-sprout_permission").getByRole("link", { name: "Read the new words" }).click();
    await expect(page.getByTestId("sprout-older-terms")).toContainText("Sprout keeps to what you agreed to");
    await page.getByTestId("sprout-review").click();
    await expect(page.getByTestId("sprout-terms")).toContainText(stamp);
    await page.getByTestId("sprout-agree-updated").click();
    await expect(page.getByTestId("sprout-older-terms")).toHaveCount(0);
    const agreed = await mine(page);
    expect([agreed.policy_version, agreed.asked_again]).toEqual([held.terms.label, false]);
    await open(page, "/app");
    await expect(page.getByTestId("daily-tip")).toBeVisible();
    await expect(page.getByTestId("words-to-read")).toHaveCount(0);
  } finally {
    await putBack(admin, "sprout_permission");
  }
});

test("the sign-up page shows the published paragraph, and its own again afterwards", async ({ browser }) => {
  const admin = await consolePage(browser);
  const stamp = Date.now().toString(36);
  const page = await (await browser.newContext()).newPage();
  try {
    await open(admin, `${SCREEN}&text=signup`);
    await rewrite(admin, "words-doc", `We keep your data private and we never sell it (${stamp}).`);
    await expect(admin.getByTestId("words-preview")).toContainText(stamp);
    await admin.getByTestId("words-publish").click();
    expect(await confirmDialog(admin)).toContain("The sign-up page shows these words");
    await expect(admin.getByTestId("words-note")).toContainText("Published");
    await open(page, "/signup");
    await expect(page.getByTestId("signup-privacy")).toContainText(stamp);
    await submitSignUp(page, freshMember("signup"));       // and the form still works
  } finally {
    await putBack(admin, "signup");
  }
  await open(page, "/signup");
  await expect(page.getByTestId("signup-privacy")).toContainText("We do not share your data with third parties");
});

test("leaving with unsaved words asks first, and an earlier version can be put in the editor", async ({ browser }) => {
  const admin = await consolePage(browser);
  await open(admin, `${SCREEN}&text=support`);
  const area = admin.getByTestId("words-doc").getByRole("textbox");
  await rewrite(admin, "words-doc", "Be gentle with yourself today.");
  await admin.getByTestId("words-all").click();
  await confirmDialog(admin, false);
  await expect(area).toContainText("Be gentle");
  await admin.getByTestId("words-history").locator("summary").click();
  await admin.getByTestId("words-use-built-in").click();
  await expect(area).toContainText("You don't have to fix it all at once");
});

for (const [name, options] of Object.entries({ "phone width": { width: 390 }, "phone width in dark": { width: 390, dark: true }, "desktop in dark": { dark: true } })) {
  test(`the screens hold at ${name}`, async ({ browser }) => {
    const admin = await consolePage(browser, options);
    await open(admin, SCREEN);
    await expect(admin.getByTestId("words-row-imminent_self")).toBeVisible();
    await expectNoHorizontalOverflow(admin);
    for (const key of ["imminent_self", "sprout_permission", "team_sharing", "signup"]) {
      await open(admin, `${SCREEN}&text=${key}`);
      await expect(admin.getByTestId("words-preview")).not.toContainText("One moment");
      await expect(admin.getByTestId("words-ready")).toBeVisible();
      await expectNoHorizontalOverflow(admin);
      if ("dark" in options) {
        // Words on the preview's own ground: readable, not dark on dark.
        const contrast = await admin.getByTestId("words-preview").evaluate((frame) => {
          const light = (colour: string) => {
            const [r, g, b] = (colour.match(/[\d.]+/g) ?? ["0", "0", "0"]).slice(0, 3).map((v) => { const c = Number(v) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b;
          };
          const words = frame.querySelector("mark, p") ?? frame;
          let ground: Element | null = words;
          while (ground && getComputedStyle(ground).backgroundColor === "rgba(0, 0, 0, 0)") ground = ground.parentElement;
          const [a, b] = [light(getComputedStyle(words).color), light(getComputedStyle(ground ?? frame).backgroundColor)];
          return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        });
        expect(contrast, key).toBeGreaterThan(4.5);
      }
    }
  });
}

test("a member on a phone reads the new words and is not pushed about by the notice", async ({ browser }) => {
  test.slow();
  const admin = await consolePage(browser);
  try {
    const page = await memberPage(browser, 390);
    await open(page, "/app/settings");
    await page.getByTestId("sprout-review").click();
    await page.getByTestId("sprout-turn-on").click();
    await expect(page.getByTestId("sprout-state")).toContainText("On, since");
    await open(admin, `${SCREEN}&text=sprout_permission`);
    await admin.getByTestId("words-purpose").fill(`So Sprout can talk with you about your progress ${Date.now().toString(36)}.`);
    await expect(admin.getByTestId("words-ready")).toContainText("can be published");
    await admin.getByTestId("words-publish").click();
    await confirmDialog(admin);
    await expect(admin.getByTestId("words-note")).toContainText("Published");
    await open(page, "/app");
    const notice = page.getByTestId("words-to-read");
    await expect(notice).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await notice.getByRole("button", { name: "Not now" }).click();
    await expect(notice).toHaveCount(0);
  } finally {
    await putBack(admin, "sprout_permission");
  }
});
