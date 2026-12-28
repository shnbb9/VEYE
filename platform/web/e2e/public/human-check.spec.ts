import { expect, test, type Page } from "@playwright/test";
import { HUMAN_CHECK_HOST } from "../../lib/csp";
import { answerOnboarding, open } from "../fixtures/helpers";

/* The "are you human" check on the public forms (Cloudflare Turnstile), off as
   it ships and on. Cloudflare is never reached: its script, its frame and the
   API's verdicts are stand-ins here, and no sign-up or message is really sent.
   What the API itself does with an answer is api/tests/test_human_check.py. */

// A page handed over by the test has no address of its own, and Chrome would not
// let it reach this computer: the API was "blocked by CORS policy: … loopback".
test.use({ launchOptions: { args: ["--disable-features=LocalNetworkAccessChecks"] } });

const HEADER = "x-veye-human-check";
const EMAIL = "visitor@demo.veye.test";
const REFUSED = { detail: "We could not check that you are a person. Please try again.", code: "human_check" };

type Mode = "silent" | "asks";

/** Cloudflare's script, as far as the page can tell. Each widget hands over
 *  token-1, token-2, … and draws a frame of Cloudflare's, so the page's policy
 *  is tried for the script and for the frame. "asks" waits for a tick. */
const standIn = (mode: Mode) => `
  window.__human = { options: [], resets: 0 };
  let count = 0;
  const give = (options) => { count += 1; const n = count; setTimeout(() => options.callback("token-" + n), 20); };
  window.turnstile = {
    render(host, options) {
      window.__human.options.push({ sitekey: options.sitekey, theme: options.theme, size: options.size });
      const frame = document.createElement("iframe");
      frame.src = "${HUMAN_CHECK_HOST}/stand-in-frame";
      frame.title = "Stand-in";
      frame.style.cssText = "border:0;width:100%;height:" + (${JSON.stringify(mode)} === "asks" ? "65px" : "0");
      host.appendChild(frame);
      this.options = options;
      if (${JSON.stringify(mode)} === "asks") {
        const tick = document.createElement("button");
        tick.type = "button"; tick.textContent = "Verify you are human";
        tick.onclick = () => { options["after-interactive-callback"](); give(options); };
        host.appendChild(tick);
        setTimeout(() => options["before-interactive-callback"](), 20);
      } else give(options);
      return "w";
    },
    reset() { window.__human.resets += 1; give(this.options); },
    remove() {},
  };`;

/** The page as it is where the check is switched on. */
async function switchOn(page: Page, { mode = "silent", blocked = false, slowMs = 0 }: { mode?: Mode; blocked?: boolean; slowMs?: number } = {}) {
  const refusedByPolicy: string[] = [];
  page.on("console", (message) => { if (/Content Security Policy/i.test(message.text())) refusedByPolicy.push(message.text()); });
  // proxy.ts asks the real API, where the check is off; this is what it adds.
  await page.route((url) => /^\/(signup|login|help|admin\/login|saved-result|onboarding)$/.test(url.pathname), async (route) => {
    if (route.request().resourceType() !== "document") return route.fallback();
    const response = await route.fetch();
    const headers = response.headers();
    const policy = headers["content-security-policy"].split("; ")
      .map((rule) => (/^(script|frame)-src /.test(rule) ? `${rule} ${HUMAN_CHECK_HOST}` : rule)).join("; ");
    await route.fulfill({ response, headers: { ...headers, "content-security-policy": policy } });
  });
  await page.route("**/api/v1/human-check", (route) => route.fulfill({ json: { site_key: "0xSTANDIN" } }));
  await page.route(`${HUMAN_CHECK_HOST}/**`, async (route) => {
    if (blocked) return route.abort();
    if (slowMs) await new Promise((go) => setTimeout(go, slowMs));
    return route.request().resourceType() === "script"
      ? route.fulfill({ contentType: "text/javascript", body: standIn(mode) })
      : route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Stand-in</title>" });
  });
  return refusedByPolicy;
}

/** Answers a route with `answers` in turn (the last one repeats) and keeps what
 *  each request said about the check. */
async function answered(page: Page, path: string, answers: { status: number; json: unknown }[]) {
  const said: (string | undefined)[] = [];
  await page.route(`**${path}`, async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    said.push(route.request().headers()[HEADER]);
    await route.fulfill(answers[Math.min(said.length, answers.length) - 1]);
  });
  return said;
}

async function fillSignUp(page: Page) {
  await page.getByLabel("First name").fill("Vera");
  await page.getByLabel("Last name").fill("Visitor");
  await page.getByLabel("Email", { exact: true }).fill(EMAIL);
  await page.getByPlaceholder("Enter your password").fill("A-long-enough-password");
  await page.getByPlaceholder("Confirm your password").fill("A-long-enough-password");
}

const SENT = { status: 202, json: { status: "verification_sent" } };
const SIGN_UP = "/api/v1/auth/sign-up";

test.describe("the check is off, as it ships", () => {
  test("nothing of Cloudflare's is allowed, loaded, asked or shown", async ({ page }) => {
    const asked: string[] = [];
    page.on("request", (request) => { if (request.url().includes("cloudflare")) asked.push(request.url()); });
    const said = await answered(page, SIGN_UP, [SENT]);
    const response = await page.goto("/signup");
    expect(response!.headers()["content-security-policy"]).not.toContain("cloudflare");
    await open(page, "/signup");
    await expect(page.locator(".human-check")).toBeHidden();
    await fillSignUp(page);
    await page.getByRole("button", { name: "Sign Up" }).click();
    await expect(page.getByTestId("signup-check-email")).toBeVisible();
    expect(said).toEqual([undefined]);

    await open(page, "/help");
    await page.getByRole("button", { name: "Ask a Question" }).click();
    await expect(page.locator("#helpAskInput")).toBeFocused();
    await expect(page.locator(".human-check")).toBeHidden();
    expect(asked).toEqual([]);
  });
});

test.describe("the check is on", () => {
  test("a sign-up carries one token, and a refused one is replaced without losing what was typed", async ({ page }) => {
    const refusedByPolicy = await switchOn(page);
    const said = await answered(page, SIGN_UP, [{ status: 403, json: REFUSED }, SENT]);
    await open(page, "/signup");
    await fillSignUp(page);
    await page.getByRole("button", { name: "Sign Up" }).click();
    await expect(page.locator("main").getByRole("alert")).toHaveText(REFUSED.detail);
    await expect(page.getByLabel("Email", { exact: true })).toHaveValue(EMAIL);
    await expect(page.getByPlaceholder("Enter your password")).toHaveValue("A-long-enough-password");
    await page.getByRole("button", { name: "Sign Up" }).click();
    await expect(page.getByTestId("signup-check-email")).toBeVisible();
    expect(said).toEqual(["token-1", "token-2"]);
    expect(refusedByPolicy).toEqual([]);
  });

  test("the form can be filled and sent while the check is still loading", async ({ page }) => {
    await switchOn(page, { slowMs: 2500 });
    const said = await answered(page, SIGN_UP, [SENT]);
    await open(page, "/signup");
    await fillSignUp(page);
    await page.getByRole("button", { name: "Sign Up" }).click();
    await expect(page.getByRole("button", { name: /Creating your account/ })).toBeDisabled();
    await expect(page.getByTestId("signup-check-email")).toBeVisible();
    expect(said).toEqual(["token-1"]);
  });

  test("a check that did not load is said to the API, and its words are shown", async ({ page }) => {
    await switchOn(page, { blocked: true });
    const words = "The check that you are a person did not load. Please reload the page and try again.";
    const said = await answered(page, SIGN_UP, [{ status: 403, json: { detail: words, code: "human_check" } }, SENT]);
    await open(page, "/signup");
    await fillSignUp(page);
    await page.getByRole("button", { name: "Sign Up" }).click();
    await expect(page.locator("main").getByRole("alert")).toHaveText(words);
    // Cloudflare down: the API lets the same page through.
    await page.getByRole("button", { name: "Sign Up" }).click();
    await expect(page.getByTestId("signup-check-email")).toBeVisible();
    expect(said).toEqual(["not-loaded", "not-loaded"]);
  });

  test.describe("on a phone, dark, with reduced motion", () => {
    test.use({ viewport: { width: 320, height: 700 }, colorScheme: "dark", contextOptions: { reducedMotion: "reduce" } });

    test("a person who is asked for a tick is told so, and nothing is sent before it", async ({ page }) => {
      await switchOn(page, { mode: "asks" });
      const said = await answered(page, SIGN_UP, [SENT]);
      await open(page, "/signup");
      await fillSignUp(page);
      const box = page.getByRole("group", { name: "Check that you are a person" });
      await expect(box.getByRole("status")).toHaveText("Please tick the box to show that you are a person.");
      await page.getByRole("button", { name: "Sign Up" }).click();
      await expect(page.locator("main").getByRole("alert")).toHaveText("Please tick the box to show that you are a person. Then try again.");
      expect(said).toEqual([]);

      const options = await page.evaluate(() => (window as unknown as { __human: { options: { theme: string }[] } }).__human.options[0]);
      expect(options.theme).toBe("dark");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);

      // By keyboard: the box comes before the form's button.
      await box.getByRole("button", { name: "Verify you are human" }).focus();
      await page.keyboard.press("Enter");
      await expect(box.getByRole("status")).toBeHidden();
      await page.getByRole("button", { name: "Sign Up" }).click();
      await expect(page.getByTestId("signup-check-email")).toBeVisible();
      expect(said).toEqual(["token-1"]);
    });
  });

  test("a question from the Help page", async ({ page }) => {
    await switchOn(page);
    const said = await answered(page, "/api/v1/requests", [{ status: 201, json: { id: "1", kind: "help_question", status: "new", created_at: "2026-12-28T10:00:00Z", already_open: false } }]);
    await open(page, "/help");
    expect(await page.locator(`script[src^="${HUMAN_CHECK_HOST}"]`).count(), "reading the page loads nothing").toBe(0);
    await page.getByRole("button", { name: "Ask a Question" }).click();
    await page.locator("#helpAskInput").fill("How do I start?");
    await page.locator("#helpAskSubmit").click();
    await expect(page.locator("#helpAskDone")).toContainText("your question has been received");
    expect(said).toEqual(["token-1"]);
  });

  test("a member's reset link, and an administrator's", async ({ page }) => {
    await switchOn(page);
    const said = await answered(page, "/api/v1/auth/forgot-password", [{ status: 202, json: { accepted: true, message: "", delivery: null } }]);
    await open(page, "/login");
    expect(await page.locator(`script[src^="${HUMAN_CHECK_HOST}"]`).count(), "signing in is not checked").toBe(0);
    await page.getByRole("button", { name: "Forgot your password?" }).click();
    await page.getByRole("button", { name: /Reset by email/ }).click();
    await page.locator("#pwEmail").fill(EMAIL);
    await page.getByRole("button", { name: "Send reset link" }).click();
    await expect(page.getByText(/A reset link has now been emailed/)).toBeVisible();

    await open(page, "/admin/login");
    await page.getByRole("button", { name: "Forgot password?" }).click();
    await page.getByLabel(/Email address/).fill(EMAIL);
    await page.getByRole("button", { name: "Send the reset link" }).click();
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    expect(said).toEqual(["token-1", "token-1"]);
  });

  test("a verification link sent again after a refused sign-in", async ({ page }) => {
    await switchOn(page);
    await answered(page, "/api/v1/auth/sign-in", [{ status: 403, json: { detail: "Please verify your email address first.", code: "email_unverified" } }]);
    const said = await answered(page, "/api/v1/auth/resend-verification", [SENT]);
    await open(page, "/login");
    await page.getByLabel("Your Email").fill(EMAIL);
    await page.getByPlaceholder("Your Password").fill("A-long-enough-password");
    await page.getByRole("button", { name: "Login" }).click();
    await page.getByTestId("login-resend").click();
    await expect(page.getByTestId("login-resent")).toBeVisible();
    expect(said).toEqual(["token-1"]);
  });

  test("a new link to a saved result", async ({ page }) => {
    await switchOn(page);
    const said = await answered(page, "/api/v1/prospects/recover", [{ status: 202, json: { accepted: true, message: "We have emailed a new link." } }]);
    await open(page, "/saved-result");
    await page.getByTestId("saved-result-recover-email").fill(EMAIL);
    await page.getByTestId("saved-result-recover").click();
    await expect(page.getByTestId("saved-result-recover-note")).toHaveText("We have emailed a new link.");
    expect(said).toEqual(["token-1"]);
  });

  test("saving a result: a refusal stays in the gate, with the address and the tick kept", async ({ page }) => {
    await switchOn(page);
    await page.route("**/api/v1/prospects/policy", (route) => route.fulfill({ json: {
      saving_enabled: true, retention_label: "30 days", not_saved_note: "", notice: {
        version: "1", text: "We will save your quiz answers. See our Privacy Policy.", consent_label: "Save my result", hash: "0".repeat(64), privacy_path: "/privacy" } } }));
    const said = await answered(page, "/api/v1/prospects/assessment", [{ status: 403, json: REFUSED }]);
    await open(page, "/onboarding");
    await answerOnboarding(page);
    const gate = page.getByRole("dialog", { name: "Your Health Number is Ready" });
    await gate.getByLabel("Email Address").fill(EMAIL);
    expect(await page.locator(`script[src^="${HUMAN_CHECK_HOST}"]`).count(), "nothing until saving is chosen").toBe(0);
    await gate.getByTestId("save-consent").check();
    await gate.getByTestId("gate-submit").click();
    await expect(gate.getByRole("alert")).toHaveText(REFUSED.detail);
    await expect(gate.getByLabel("Email Address")).toHaveValue(EMAIL);
    await expect(gate.getByTestId("save-consent")).toBeChecked();
    await gate.getByTestId("gate-submit").click();
    await expect.poll(() => said).toEqual(["token-1", "token-2"]);
  });
});
