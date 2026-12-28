import { expect, request, type APIRequestContext, type BrowserContext, type Page, type TestType } from "@playwright/test";
import { API_URL, MAILPIT_URL } from "./accounts";

/* Shared helpers: portal sign-in through the real screens, Mailpit lookups
   for verification / reset links, and an API context for read-back
   assertions (the API is the source of truth for what was stored). */

/** A spec that opens browsers of its own (`browser.newContext()`) calls this
 *  once at the top: after each test every browser it left open is closed.
 *  Left open, they stayed for the rest of the run (25 Dec 2026: eight pages at
 *  once, on a machine already short of memory, and every failure screenshot
 *  showed some other test's page). The test's own `context` is left to
 *  Playwright, which closes it after its trace and screenshots. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function closeLeftoverBrowsers(t: TestType<any, any>) {
  t.afterEach(async ({ browser, context }: { browser: { contexts(): BrowserContext[] }; context: BrowserContext }) => {
    await Promise.all(browser.contexts().filter((other) => other !== context).map((other) => other.close().catch(() => undefined)));
  });
}

/** Navigate and wait until the React tree has hydrated. The session provider
 *  asks the API who is signed in as its first act after hydration, so that
 *  request is a reliable "the page is interactive" signal on every screen
 *  (the dev server compiles on first visit, which can take seconds). */
export async function open(page: Page, path: string) {
  const hydrated = page.waitForResponse((response) => response.url().includes("/api/v1/auth/me"), { timeout: 45_000 });
  // DOM-ready is enough: hydration is what we wait for, and the `load` event
  // would also wait on third-party font stylesheets that are not under test.
  await page.goto(path, { waitUntil: "domcontentloaded" });
  await hydrated;
}

export async function memberSignIn(page: Page, email: string, password: string) {
  await open(page, "/login");
  await page.getByLabel("Your Email").fill(email);
  await page.getByPlaceholder("Your Password").fill(password);
  await page.getByRole("button", { name: "Login" }).click();
}

export async function adminSignIn(page: Page, email: string, password: string) {
  await open(page, "/admin/login");
  await page.getByLabel(/Email address/).fill(email);
  await page.getByLabel(/^Password/).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

export async function expectMemberDashboard(page: Page) {
  await expect(page).toHaveURL(/\/app(\?|$)/);
  // A member made in the last hour is greeted "Welcome"; everyone else "Welcome back".
  await expect(page.getByRole("heading", { name: /^Welcome( back)?\b/i })).toBeVisible();
}

export async function expectAdminHome(page: Page) {
  await expect(page).toHaveURL(/\/admin(\?|$)/);
  await expect(page.getByRole("heading", { name: /Good (morning|afternoon|evening)/ })).toBeVisible();
}

/** The API's own view of both portal sessions in this browser context. */
export async function portalSessions(page: Page): Promise<{ member: { email: string } | null; admin: { email: string } | null }> {
  return page.evaluate(async (api) => {
    const response = await fetch(`${api}/api/v1/auth/me`, { credentials: "include" });
    return response.json();
  }, API_URL);
}

/** The CSRF token this API context has been given. The application's own
 *  client reads the cookie and echoes it on every state-changing call
 *  (lib/api.ts); a test driving the API directly has to do the same, or it is
 *  testing a client nobody ships. */
export async function csrfHeaders(api: APIRequestContext): Promise<Record<string, string>> {
  const state = await api.storageState();
  const token = state.cookies.find((cookie) => cookie.name === "veye_csrf")?.value;
  return token ? { "X-Veye-Csrf": decodeURIComponent(token) } : {};
}

export async function apiContext(): Promise<APIRequestContext> {
  return request.newContext({ baseURL: API_URL });
}

/** Answers the approved 12-question Health Number assessment from the first
 *  screen to the result (moderate, "very good health" profile). */
export async function answerOnboarding(page: Page) {
  const next = page.getByRole("button", { name: /^Next$/ });
  await page.getByRole("button", { name: "Live a Healthier Lifestyle" }).click();
  await next.click();
  await page.getByRole("button", { name: "No other plans" }).click();
  await next.click();
  await page.getByRole("button", { name: /Moderate/ }).click();
  await next.click();
  for (const answer of ["Yes", "No", "No", "No"]) {
    await page.locator(".quiz__options--yn").getByRole("button", { name: answer, exact: true }).click();
    await next.click();
  }
  await page.locator('[data-sleep="enough"]').getByRole("button", { name: "Yes", exact: true }).click();
  await page.locator('[data-sleep="well"]').getByRole("button", { name: "Yes", exact: true }).click();
  await page.getByLabel("Hours of sleep per night").fill("7");
  await next.click();
  await page.getByRole("button", { name: "No preference" }).click();
  await next.click();
  await page.getByRole("button", { name: "Friends or Family" }).click();
  await next.click();
}

type NewMember = { email: string; password: string; firstName: string; lastName: string };

/** Fills and sends the real sign-up form, and stops at "Check your email".
 *  Signing up signs nobody in (owner, 24 Dec 2026). */
export async function submitSignUp(page: Page, member: NewMember) {
  await open(page, "/signup");
  await page.getByLabel("First name").fill(member.firstName);
  await page.getByLabel("Last name").fill(member.lastName);
  await page.getByLabel("Email", { exact: true }).fill(member.email);
  await page.getByPlaceholder("Enter your password").fill(member.password);
  await page.getByPlaceholder("Confirm your password").fill(member.password);
  await page.getByRole("button", { name: "Sign Up" }).click();
  const sent = page.getByTestId("signup-check-email");
  await expect(sent).toContainText(/sent a link to/);
  await expect(sent).toContainText(member.email);
}

/** Signs a fresh member up through the real screens, proves the address from
 *  their own mailbox, signs them in, and returns on /app or /onboarding: a
 *  verified member with a member session, as every caller expects. */
export async function signUpMember(page: Page, member: NewMember) {
  await submitSignUp(page, member);
  await verifyAddress(page, member.email);
  await memberSignIn(page, member.email, member.password);
  await expect(page).toHaveURL(/\/(app|onboarding)/);
}

/** Prove a member's address: the link in their own mailbox, opened in this page. */
export async function verifyAddress(page: Page, email: string) {
  const mail = await waitForMail(email, "Verify your Veye email address");
  await open(page, toPath(linkFrom(mail.text, "verify-email")));
  await expect(page.getByText("Your email address is verified.")).toBeVisible();
}

/** The signed-in member's own view of a slice, through the API (read-back assertions). */
export async function memberApi<T>(page: Page, path: string): Promise<T> {
  return page.evaluate(async ({ api, path }) => {
    const response = await fetch(`${api}${path}`, { credentials: "include" });
    if (!response.ok) throw new Error(`${path} → ${response.status}`);
    return response.json();
  }, { api: API_URL, path }) as Promise<T>;
}

/** A state-changing call as the person signed in here, with the CSRF token the
 *  application's own client would send. Returns the status and the answer. */
export async function sendAs<T = unknown>(page: Page, method: string, path: string, body?: unknown): Promise<{ status: number; body: T }> {
  return page.evaluate(async ({ api, method, path, body }) => {
    const token = decodeURIComponent(document.cookie.match(/(?:^|; )veye_csrf=([^;]+)/)?.[1] ?? "");
    const response = await fetch(`${api}${path}`, {
      method, credentials: "include", headers: { "Content-Type": "application/json", "X-Veye-Csrf": token },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return { status: response.status, body: await response.json().catch(() => null) };
  }, { api: API_URL, method, path, body }) as Promise<{ status: number; body: T }>;
}

/** Veye's own words again, whatever a test left (Settings -> Safety and permission words). */
export async function putBack(admin: Page, key: string) {
  await sendAs(admin, "DELETE", `/api/v1/admin/words/${key}/draft`);
  const now = await memberApi<{ source: string }>(admin, `/api/v1/admin/words/${key}`);
  if (now.source === "published") expect((await sendAs(admin, "POST", `/api/v1/admin/words/${key}/built-in`, {})).status).toBe(200);
}

/** WebKit reports a route prefetch it cancelled because the page moved on as a
 *  page error "due to access control checks". Only Next's own same-origin
 *  prefetches, and only in WebKit, are excused; documents are checked elsewhere. */
export function cancelledPrefetch(page: Page, text: string): boolean {
  return page.context().browser()?.browserType().name() === "webkit"
    && /^\/?(?:localhost|127\.0\.0\.1):\d+\/[^ ]*[?&]_rsc=[^ ]* due to access control checks\.?$/.test(text.trim());
}

/** No horizontal page overflow at the current viewport (the acceptance rule for every width). */
export async function expectNoHorizontalOverflow(page: Page) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
}

/** Answer the application's own "are you sure?", and say what it asked. */
export async function confirmDialog(page: Page, yes = true): Promise<string> {
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog).toBeVisible();
  const asked = (await dialog.innerText()).replace(/\s+/g, " ");
  await dialog.getByTestId(yes ? "confirm-yes" : "confirm-no").click();
  await expect(dialog).toHaveCount(0);
  return asked;
}

/* ---- Mailpit ------------------------------------------------------------ */

type MailpitMessage = { ID: string; Subject: string; To: { Address: string }[]; Created: string };

export async function waitForMail(to: string, subjectPart: string, attempts = 20): Promise<{ id: string; text: string }> {
  const mail = await request.newContext({ baseURL: MAILPIT_URL });
  try {
    for (let i = 0; i < attempts; i++) {
      const search = await mail.get(`/api/v1/search?query=${encodeURIComponent(`to:${to}`)}&limit=50`);
      if (search.ok()) {
        const body = (await search.json()) as { messages: MailpitMessage[] };
        const match = body.messages.filter((m) => m.Subject.includes(subjectPart)).sort((a, b) => b.Created.localeCompare(a.Created))[0];
        if (match) {
          const message = await mail.get(`/api/v1/message/${match.ID}`);
          const detail = (await message.json()) as { Text: string };
          return { id: match.ID, text: detail.Text };
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    throw new Error(`No Mailpit message to ${to} with subject containing "${subjectPart}"`);
  } finally {
    await mail.dispose();
  }
}

/** The newest message to `to` whose subject has `subjectPart` and whose text has
 *  `textPart`: for a mailbox many messages of one kind reach, like the team's. */
export async function waitForMailWith(to: string, subjectPart: string, textPart: string, attempts = 20): Promise<{ id: string; text: string }> {
  const mail = await request.newContext({ baseURL: MAILPIT_URL });
  try {
    for (let i = 0; i < attempts; i++) {
      const search = await mail.get(`/api/v1/search?query=${encodeURIComponent(`to:${to}`)}&limit=50`);
      if (search.ok()) {
        const body = (await search.json()) as { messages: MailpitMessage[] };
        const candidates = body.messages.filter((m) => m.Subject.includes(subjectPart)).sort((a, b) => b.Created.localeCompare(a.Created));
        for (const candidate of candidates.slice(0, 10)) {
          const detail = (await (await mail.get(`/api/v1/message/${candidate.ID}`)).json()) as { Text: string };
          if (detail.Text.includes(textPart)) return { id: candidate.ID, text: detail.Text };
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    throw new Error(`No Mailpit message to ${to} with subject containing "${subjectPart}" and text containing "${textPart}"`);
  } finally {
    await mail.dispose();
  }
}

export function linkFrom(text: string, path: string): string {
  const match = text.match(new RegExp(`https?://[^\\s]+/${path}\\?[^\\s)]+`));
  if (!match) throw new Error(`No ${path} link in email:\n${text}`);
  return match[0];
}

/** Turn an emailed absolute link into a same-origin path for the test browser. */
export function toPath(link: string): string {
  const url = new URL(link);
  return `${url.pathname}${url.search}`;
}
