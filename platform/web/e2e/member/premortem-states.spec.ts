import { expect, test, type Page, type Request, type Route } from "@playwright/test";
import { ADITYA } from "../fixtures/accounts";
import { expectMemberDashboard, memberSignIn, open } from "../fixtures/helpers";

/* The pre-mortem's member states (24 Dec 2026): what a member sees when one
 * request fails, when a send gets no answer, when the session takes the page
 * away, and when Sprout is closed to an unverified address. Each failure is
 * made with page.route, so nothing here depends on the API misbehaving. */

const unavailable = (route: Route) =>
  route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Service unavailable."}' });

const isGet = (request: Request) => request.method() === "GET";

async function signedIn(page: Page) {
  await memberSignIn(page, ADITYA.email, ADITYA.password);
  await expectMemberDashboard(page);
}

/** A reply in the shape the API answers, for sends that must not reach the model. */
function fakeReply(n: number, text = `A stand-in reply ${n}.`) {
  return {
    conversation_id: "00000000-0000-4000-8000-0000000000c1", member_message_id: `e2e-member-${n}`, reply_message_id: `e2e-reply-${n}`,
    reply: text, outcome: "answered", policy_outcome: "allow", policy_category: null, sources: [], context_scopes: [],
    provider: null, model: null, safety_level: null, trace_id: null, personalized: false, health_context: "none",
  };
}

test.describe("states the pre-mortem asked for", () => {
  test("an unknown address shows Veye's own not-found page", async ({ page }) => {
    await open(page, "/no-such-veye-page");
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
    await expect(page.getByTestId("not-found").getByRole("link", { name: "Go to your dashboard" })).toHaveAttribute("href", "/app");
  });

  test("Meal Planning shows a skeleton, then says a failed load, then recovers", async ({ page }) => {
    await signedIn(page);
    await page.route("**/api/v1/members/me/meal-plans/days", (route) => (isGet(route.request()) ? unavailable(route) : route.fallback()));
    await open(page, "/app/meal-planning");
    const failed = page.getByTestId("days-load-failed");
    await expect(failed).toBeVisible();
    await expect(failed).toContainText("Your days could not be loaded");
    // Not knowing is not "no days yet".
    await expect(page.getByRole("heading", { name: "Create your first day" })).toBeHidden();

    await page.unroute("**/api/v1/members/me/meal-plans/days");
    await failed.getByRole("button", { name: "Try again" }).click();
    await expect(failed).toHaveCount(0);
    await expect(page.locator("#daysEmpty:not([hidden]), #daysGrid .day-card").first()).toBeVisible();
  });

  test("an email preference that did not load is not shown as on", async ({ page }) => {
    await signedIn(page);
    await page.route("**/api/v1/auth/notification-preferences", (route) => (isGet(route.request()) ? unavailable(route) : route.fallback()));
    await open(page, "/app/settings");
    const failed = page.getByTestId("email-updates-failed");
    await expect(failed).toBeVisible();
    const toggle = page.getByTestId("email-updates");
    await expect(toggle).toBeDisabled();
    await expect(toggle).not.toBeChecked();

    await page.unroute("**/api/v1/auth/notification-preferences");
    await failed.getByRole("button", { name: "Try again" }).click();
    await expect(failed).toHaveCount(0);
    await expect(toggle).toBeEnabled();
  });

  test("the dashboard says when the mood could not be loaded", async ({ page }) => {
    await signedIn(page);
    await page.route(/\/api\/v1\/members\/me\/mood\?/, (route) => (isGet(route.request()) ? unavailable(route) : route.fallback()));
    await open(page, "/app");
    await expect(page.getByTestId("mood-card")).toContainText("couldn't load");
    await expect(page.getByTestId("mood-card")).not.toContainText("not logged yet");
  });

  test("a half-written meal comes back after the page is reloaded", async ({ page }) => {
    await signedIn(page);
    await open(page, "/app/food-diary");
    // The draft is kept once the day is there (an edit is restored against its meals).
    await expect(page.getByTestId("diary-day")).toHaveAttribute("aria-busy", "false");
    const what = `E2E draft porridge ${Date.now().toString(36)}`;
    await page.locator("#fdxWhat").fill(what);
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.locator("#fdxWhat")).toHaveValue(what);
    // Kept in the tab, never in the address.
    expect(page.url()).not.toContain("porridge");
    await page.locator("#fdxWhat").fill("");
  });

  test("the assessment resumes where it was after a refresh", async ({ page }) => {
    await open(page, "/onboarding");
    await page.getByRole("button", { name: "Live a Healthier Lifestyle" }).click();
    await page.getByRole("button", { name: /^Next$/ }).click();
    await expect(page.getByRole("button", { name: "No other plans" })).toBeVisible();
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.getByRole("button", { name: "No other plans" })).toBeVisible();
    expect(page.url()).not.toMatch(/Healthier|answers/i);
  });
});

test.describe("Sprout", () => {
  test("a message sent again after no answer carries the same idempotency key", async ({ page }) => {
    await signedIn(page);
    const keys: string[] = [];
    let attempt = 0;
    await page.route("**/api/v1/companion/messages", async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      keys.push((route.request().postDataJSON() as { idempotency_key: string }).idempotency_key);
      attempt += 1;
      if (attempt === 1) return route.abort("failed");      // no answer: the outcome is unknown
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fakeReply(attempt)) });
    });
    await open(page, "/app/companion");
    const input = page.locator("#chatInput");
    await expect(input).toBeEnabled();

    await input.fill("What should I eat before a walk?");
    await input.press("Enter");
    await expect(page.locator(".chat-error")).toContainText("cannot be reached");
    await expect(input).toHaveValue("What should I eat before a walk?");     // what they wrote is not lost

    await input.press("Enter");
    await expect(page.locator(".msg-row.bot .msg-bubble").last()).toContainText("A stand-in reply 2.");
    expect(keys).toHaveLength(2);
    expect(keys[0]).toMatch(/^sprout-[0-9a-f]{32}$/);
    expect(keys[1]).toBe(keys[0]);

    // A new message is a new submission.
    await input.fill("And after the walk?");
    await input.press("Enter");
    await expect(page.locator(".msg-row.bot .msg-bubble").last()).toContainText("A stand-in reply 3.");
    expect(keys[2]).toMatch(/^sprout-[0-9a-f]{32}$/);
    expect(keys[2]).not.toBe(keys[0]);
  });

  test("the message box comes back after the page is reloaded", async ({ page }) => {
    await signedIn(page);
    await open(page, "/app/companion");
    const input = page.locator("#chatInput");
    await expect(input).toBeEnabled();
    await input.fill("A question I have not sent yet");
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.locator("#chatInput")).toHaveValue("A question I have not sent yet");
    await page.locator("#chatInput").fill("");
  });

  test("an unverified address greys the conversation and offers the link again", async ({ page }) => {
    await signedIn(page);
    // The session as an unverified member would receive it.
    await page.route("**/api/v1/companion/session", async (route) => {
      if (!isGet(route.request())) return route.fallback();
      const response = await route.fetch();
      const body = { ...(await response.json()), email_verified: false };
      await route.fulfill({ response, json: body });
    });
    let resent = 0;
    await page.route("**/api/v1/auth/resend-verification", async (route) => {
      resent += 1;
      await route.fulfill({ status: 200, contentType: "application/json", body: '{"kind":"verification","status":"sent","detail":null}' });
    });
    await open(page, "/app/companion");

    const banner = page.getByTestId("sprout-verify");
    await expect(banner).toContainText("Please verify your email address to talk with Sprout. We sent you a link when you signed up.");
    await expect(page.getByTestId("chat-panel")).toHaveClass(/is-locked/);
    await expect(page.locator("#chatInput")).toBeDisabled();
    await expect(page.getByRole("button", { name: "Send message" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Open quick actions" })).toBeDisabled();
    for (const quick of await page.locator("#quickReplies .qr-btn, #guidedOffer .qr-btn").all()) await expect(quick).toBeDisabled();

    await banner.getByRole("button", { name: "Send the link again" }).click();
    await expect(page.getByTestId("sprout-verify-sent")).toHaveText("Sent — check your inbox.");
    expect(resent).toBe(1);
  });

  test("a send refused for an unverified address switches to that state and keeps the words", async ({ page }) => {
    await signedIn(page);
    await page.route("**/api/v1/companion/messages", (route) => (route.request().method() === "POST"
      ? route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "Please verify your email address first.", code: "email_unverified" }) })
      : route.fallback()));
    await open(page, "/app/companion");
    const input = page.locator("#chatInput");
    await expect(input).toBeEnabled();
    await input.fill("Can you suggest a breakfast?");
    await input.press("Enter");
    await expect(page.getByTestId("sprout-verify")).toBeVisible();
    await expect(input).toBeDisabled();
    await expect(input).toHaveValue("Can you suggest a breakfast?");
    await expect(page.locator(".chat-error")).toHaveCount(0);
  });
});

test.describe("Sprout's earlier messages", () => {
  test("the latest page opens, and Show earlier messages prepends the page before it", async ({ page }) => {
    await signedIn(page);
    const message = (id: string, role: "member" | "sprout", content: string, at: string) =>
      ({ id, role, content, outcome: role === "sprout" ? "answered" : null, sources: [], feedback: null, created_at: at });
    const latest = [
      message("00000000-0000-4000-8000-00000000e002", "member", "E2E latest question", "2026-12-20T10:00:00Z"),
      message("00000000-0000-4000-8000-00000000e003", "sprout", "E2E latest answer", "2026-12-20T10:00:05Z"),
    ];
    const older = [message("00000000-0000-4000-8000-00000000e001", "member", "E2E older question", "2026-12-19T09:00:00Z")];
    const asked: string[] = [];
    await page.route(/\/api\/v1\/companion\/session(\?|$)/, async (route) => {
      if (!isGet(route.request())) return route.fallback();
      const response = await route.fetch();
      const session = await response.json() as { conversation: Record<string, unknown> };
      await route.fulfill({ response, json: { ...session, conversation: { ...session.conversation, messages: latest, has_earlier: true } } });
    });
    await page.route(/\/api\/v1\/companion\/conversations\/[^/]+\/messages\?/, async (route) => {
      asked.push(new URL(route.request().url()).search);
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ messages: older, has_earlier: false }) });
    });
    await open(page, "/app/companion");
    const bubbles = page.locator(".chat-thread .msg-bubble");
    await expect(bubbles.first()).toContainText("E2E latest question");

    await page.getByTestId("sprout-earlier").click();
    await expect(bubbles.first()).toContainText("E2E older question");
    await expect(bubbles.nth(1)).toContainText("E2E latest question");
    await expect(page.getByTestId("sprout-earlier")).toHaveCount(0);       // nothing earlier than that
    expect(asked).toContain("?before=00000000-0000-4000-8000-00000000e002&limit=50");
  });
});
