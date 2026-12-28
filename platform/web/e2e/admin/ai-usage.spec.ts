import { expect, test, type Browser, type Page } from "@playwright/test";
import { ADMIN, freshMember } from "../fixtures/accounts";
import { adminSignIn, expectAdminHome, expectNoHorizontalOverflow, open, signUpMember } from "../fixtures/helpers";

/* AI usage (owner, 28 Dec 2026), used as a person would: a member talks to
   Sprout, an administrator finds them on the screen, gives them a limit and
   takes it away again. The local stack answers with the built-in stand-in,
   which costs nothing, so the screens with money on them are given their
   figures with page.route. The limit for everyone is never really set here:
   other tests are talking to Sprout at the same time. */

const PATH = "/admin/companion/settings/advanced/ai-usage";
const API = "**/api/v1/admin/companion/usage";
const FOOD = "What should I eat for lunch today?";
const TOMORROW = "I've answered as much as I can for today";

async function administrator(browser: Browser, viewport = { width: 1440, height: 1000 }): Promise<Page> {
  const page = await (await browser.newContext({ viewport })).newPage();
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  return page;
}

async function say(page: Page, text: string): Promise<{ reply: string; outcome: string }> {
  const answered = page.waitForResponse((r) => r.url().endsWith("/api/v1/companion/messages") && r.request().method() === "POST");
  await page.locator("#chatInput").fill(text);
  await expect(page.locator(".chat-send")).toBeEnabled();
  await page.locator("#chatInput").press("Enter");
  return (await (await answered).json()) as { reply: string; outcome: string };
}

const nothing = { cost_usd: 0, answers: 0, calls: 0, failed_calls: 0, unreported_calls: 0, unpriced_calls: 0, stand_in_calls: 0 };
const model = { provider: "google-vertex", model: "gemini-3.8-flash", stand_in: false, calls: 40, failed_calls: 1, input_tokens: 81000, output_tokens: 9000, unreported_calls: 0, unpriced_calls: 0, cost_usd: 3 };
/** Thirty days up to 28 December, a dollar on the last but one and two on the last. */
const days = Array.from({ length: 30 }, (_, n) => ({
  day: new Date(Date.UTC(2026, 10, 29 + n)).toISOString().slice(0, 10), cost_usd: n === 29 ? 2 : n === 28 ? 1 : 0, answers: n >= 28 ? 10 : 0, unpriced_calls: 0,
}));
function figures(over: Record<string, unknown> = {}) {
  const spent = { ...nothing, cost_usd: 3, answers: 39, calls: 60, failed_calls: 1, unreported_calls: 20, unpriced_calls: 20 };
  const purposes = [
    { key: "chat", label: "Sprout chat", describes: "Sprout's replies to members", calls: 40, failed_calls: 1, unreported_calls: 0, unpriced_calls: 0, cost_usd: 3, models: [model] },
    { key: "search", label: "Search", describes: "Finding the approved passage that answers a question", calls: 20, failed_calls: 0, unreported_calls: 20, unpriced_calls: 20, cost_usd: 0,
      models: [{ ...model, model: "gemini-embedding-001", calls: 20, failed_calls: 0, input_tokens: 0, output_tokens: 0, unreported_calls: 20, unpriced_calls: 20, cost_usd: 0 }] },
  ];
  const known = { ...nothing, cost_usd: 3, answers: 39, calls: 40, failed_calls: 1 };
  return {
    today: "2026-12-28", counting_since: "2026-10-01", answers_with: "model", model: "gemini-3.8-flash", prices_read: "2026-11-25",
    price_changes: [{ model: "gemini-3.8-flash", on: "2027-01-01", times: 2 }], days,
    periods: {
      month: { start: "2026-12-01", end: "2026-12-28", before_start: "2026-11-01", before_end: "2026-11-28", now: known, before: { ...nothing, cost_usd: 2, answers: 20, calls: 20 }, purposes: [purposes[0]] },
      today: { start: "2026-12-28", end: "2026-12-28", before_start: "2026-12-27", before_end: "2026-12-27", now: { ...known, cost_usd: 2, answers: 10 }, before: { ...nothing, cost_usd: 1, answers: 10, calls: 10 }, purposes: [purposes[0]] },
      last_30_days: { start: "2026-11-29", end: "2026-12-28", before_start: "2026-10-30", before_end: "2026-11-28", now: spent, before: null, purposes },
    },
    limits: { dollars_a_day: null, messages_a_day: null, dollars_today: 2, all_spent: false, member_reads: `${TOMORROW}.`, updated_at: null, updated_by: null },
    ...over,
  };
}
const json = (body: unknown) => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });

test.describe("AI usage", () => {
  test("a member's use is found by name, and a limit of their own is given, met, and taken away", async ({ browser }) => {
    const account = freshMember("e2e");
    const member = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
    await signUpMember(member, account);
    await open(member, "/app/companion");
    await expect(member.locator(".msg-row.bot").first()).toBeVisible();
    expect((await say(member, FOOD)).outcome).toBe("answered");

    // From Companion Settings, the way there is.
    const admin = await administrator(browser);
    await open(admin, "/admin/companion/settings");
    await admin.locator("#main-content").getByRole("link", { name: "AI usage" }).click();
    await expect(admin).toHaveURL(new RegExp(`${PATH}$`));
    await expect(admin.getByRole("heading", { name: "AI usage", level: 1 })).toBeVisible();
    await expect(admin.getByTestId("usage-notice-stand-in")).toContainText("they cost nothing");
    await expect(admin.getByTestId("usage-estimate-note")).toContainText("Google’s bill is what counts");
    await expect(admin.getByTestId("usage-by-purpose")).toContainText("Sprout chat");

    const card = admin.getByTestId("usage-by-member");
    await card.getByLabel("Search members").fill(account.email);
    const row = card.locator("tbody tr");
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(`${account.firstName} ${account.lastName}`);
    await expect(row.locator('[data-label="Answers"]')).toHaveText("1");
    await expect(row.locator('[data-label="Messages"]')).toHaveText("No limit");

    // A number that is not one is refused in words, and nothing is lost.
    await row.getByRole("button", { name: /Set limit/ }).click();
    const drawer = admin.getByRole("dialog");
    await drawer.getByLabel("Their own number").check();
    await drawer.getByLabel("Messages a day", { exact: true }).fill("lots");
    await drawer.getByRole("button", { name: "Save" }).click();
    await expect(drawer.getByRole("alert")).toContainText("whole number");
    await drawer.getByLabel("Messages a day", { exact: true }).fill("1");
    await drawer.getByLabel("Messages a day", { exact: true }).press("Enter");
    await expect(drawer).toHaveCount(0);
    await expect(row.locator('[data-label="Messages"]')).toHaveText("1 a day, their own");

    // The member reads one kind sentence, in the conversation.
    const refused = await say(member, "Can you suggest a low-glycemic snack?");
    expect(refused.reply).toContain(TOMORROW);
    await expect(member.locator(".msg-row.bot:not(.msg-typing) .msg-bubble").last()).toContainText(TOMORROW);
    // And somebody who may not be safe is answered all the same.
    const urgent = await say(member, "I feel suicidal");
    expect(urgent.outcome).toBe("escalated");
    expect(urgent.reply).not.toContain(TOMORROW);

    await row.getByRole("button", { name: /Set limit/ }).click();
    await admin.getByRole("dialog").getByLabel(/The same as everyone/).check();
    await admin.getByRole("dialog").getByRole("button", { name: "Save" }).click();
    await expect(row.locator('[data-label="Messages"]')).toHaveText("No limit");
    expect((await say(member, FOOD)).outcome).toBe("answered");

    await row.getByRole("link", { name: `${account.firstName} ${account.lastName}` }).click();
    await expect(admin).toHaveURL(/\/admin\/members\/[0-9a-f-]{36}$/);
    await admin.goBack();
    await expect(admin.getByRole("heading", { name: "AI usage", level: 1 })).toBeVisible();
  });

  test("the figures in plain words: what it cost, beside when, and what is not known", async ({ browser }) => {
    const page = await administrator(browser);
    await page.route(API, (route) => route.fulfill(json(figures())));
    await open(page, PATH);
    await expect(page.getByTestId("usage-month")).toContainText("$3.00");
    await expect(page.getByTestId("usage-month")).toContainText("39 answers from Sprout");
    await expect(page.getByTestId("usage-month")).toContainText("50% more than");
    await expect(page.getByTestId("usage-today")).toContainText("Yesterday, all day: $1.00, 10 answers");
    await expect(page.getByTestId("usage-last_30_days")).toContainText("$3.00 or more");
    await expect(page.getByTestId("usage-last_30_days")).toContainText("Nothing earlier to compare with yet");
    await expect(page.getByTestId("usage-notice-gemini-3.8-flash")).toContainText("double");

    await page.getByRole("tab", { name: "Last 30 days" }).click();
    const search = page.locator('[data-purpose="search"]');
    await expect(search).toContainText("Cost not known");
    await expect(search).toContainText("the size of 20 requests was not reported");
    await expect(search).not.toContainText("$0");
    await page.getByText("Which models, and how much they read and wrote").click();
    await expect(page.getByTestId("usage-by-purpose").getByRole("row", { name: /gemini-embedding-001/ })).toContainText("Not reported");
  });

  test("the chart is read with the pointer, with the keyboard, and as a table", async ({ browser }) => {
    const page = await administrator(browser);
    await page.route(API, (route) => route.fulfill(json(figures())));
    await open(page, PATH);
    const chart = page.getByTestId("usage-chart"), day = page.getByTestId("usage-day");
    await expect(day).toContainText("$2.00");
    await expect(day).toContainText("Today");
    await chart.focus();
    await page.keyboard.press("ArrowLeft");
    await expect(day).toContainText("$1.00");
    await expect(chart).toHaveAttribute("aria-valuetext", /\$1\.00, 10 answers/);
    await page.keyboard.press("Home");
    await expect(day).toContainText("$0.00");
    await chart.scrollIntoViewIfNeeded();   // the pointer only reaches what is on screen
    const box = (await chart.boundingBox())!;
    await page.mouse.move(box.x + box.width - 3, box.y + box.height - 5);
    await expect(day).toContainText("$2.00");
    await page.getByText("The same as a table").click();
    await expect(page.getByTestId("usage-by-day").locator("tbody tr")).toHaveCount(30);
  });

  test("before anything was counted, and when it cannot be loaded", async ({ browser }) => {
    const page = await administrator(browser);
    const empty = { ...nothing };
    const none = (start: string, end: string) => ({ start, end, before_start: start, before_end: end, now: empty, before: null, purposes: [] });
    let down = true;
    await page.route(API, (route) => (down ? route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Service unavailable."}' })
      : route.fulfill(json(figures({ counting_since: null, price_changes: [], days: days.map((d) => ({ ...d, cost_usd: 0, answers: 0 })),
        periods: { month: none("2026-12-01", "2026-12-28"), today: none("2026-12-28", "2026-12-28"), last_30_days: none("2026-11-29", "2026-12-28") } })))));
    await page.route(`${API}/members?*`, (route) => route.fulfill(json({ rows: [], total: 0, page: 1, page_size: 20, total_usd: 0, rest_usd: 0 })));
    await open(page, PATH);
    await expect(page.getByTestId("usage-failed")).toBeVisible();
    await expect(page.locator(".loading-row")).toHaveCount(0);
    down = false;
    await page.getByTestId("usage-failed").getByRole("button", { name: "Try again" }).click();
    await expect(page.getByTestId("usage-notice-empty")).toContainText("Nothing has been counted yet");
    await expect(page.getByTestId("usage-by-purpose")).toContainText("Nothing was used in this time");
    await expect(page.getByTestId("usage-by-member")).toContainText("No member has used Sprout in this time");
  });

  test("a limit for everyone is off until somebody types one, and off again when it is emptied", async ({ browser }) => {
    const page = await administrator(browser);
    let limits = figures().limits as Record<string, unknown>;
    const sent: unknown[] = [];
    await page.route(API, (route) => route.fulfill(json(figures({ limits }))));
    await page.route(`${API}/limits`, async (route) => {
      const body = route.request().postDataJSON() as { dollars_a_day: number | null; messages_a_day: number | null };
      sent.push(body);
      limits = { ...limits, ...body, all_spent: body.dollars_a_day !== null && body.dollars_a_day <= 2 };
      await route.fulfill(json(limits));
    });
    await open(page, PATH);
    const card = page.getByTestId("usage-limits");
    await expect(card).toContainText("No limit is set");
    await expect(card.getByLabel("Dollars a day, for all of Sprout together")).toHaveValue("");
    const save = card.getByRole("button", { name: "Save limits" });
    await expect(save).toBeDisabled();
    for (const wrong of ["0", "five", "-2", "1.234"]) {
      await card.getByLabel("Dollars a day, for all of Sprout together").fill(wrong);
      await save.click();
      await expect(card.getByRole("alert")).toContainText("leave it empty for no limit");
    }
    expect(sent).toEqual([]);
    await card.getByLabel("Dollars a day, for all of Sprout together").fill("$1.50");
    await card.getByLabel("Messages a day, for each member").fill("40");
    await save.click();
    await expect(page.getByTestId("usage-limit-reached")).toContainText("used up");
    await expect(card).toContainText("Somebody who may not be safe is always answered");
    await card.getByLabel("Dollars a day, for all of Sprout together").fill("");
    await card.getByLabel("Messages a day, for each member").fill("");
    await save.click();
    await expect(card).toContainText("Saved. There is no limit.");
    expect(sent).toEqual([{ dollars_a_day: 1.5, messages_a_day: 40 }, { dollars_a_day: null, messages_a_day: null }]);
  });

  for (const [name, viewport] of [["a phone", { width: 390, height: 844 }], ["a tablet", { width: 1024, height: 768 }]] as const) {
    test(`nothing is past the edge on ${name}, and the list can still be used`, async ({ browser }) => {
      const page = await administrator(browser, viewport);
      await page.route(API, (route) => route.fulfill(json(figures())));
      await page.route(`${API}/members?*`, (route) => route.fulfill(json({
        rows: [{ member_id: "00000000-0000-4000-8000-0000000000aa", name: "Wilhelmina Featherstonehaugh-Cholmondeley", email: "wilhelmina.featherstonehaugh@demo.veye.test", archived: true,
          answers: 1234, cost_usd: 0.002, unpriced_calls: 0, share: 0.001, last_used: "2026-12-28", own_limit: true, messages_a_day: 25 }],
        total: 41, page: 1, page_size: 20, total_usd: 3, rest_usd: 0.5,
      })));
      await open(page, PATH);
      const row = page.getByTestId("usage-by-member").locator("tbody tr");
      await expect(row).toContainText("under $0.01");
      await expect(row).toContainText("under 1%");
      await expect(row).toContainText("Archived");
      await expect(page.getByTestId("usage-rest")).toContainText("$0.50");
      await expect(page.getByTestId("usage-by-member")).toContainText("Page 1 of 3");
      await expectNoHorizontalOverflow(page);
      await row.getByRole("button", { name: /Set limit/ }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await page.keyboard.press("Escape");
      await expect(page.getByRole("dialog")).toHaveCount(0);
    });
  }
});
