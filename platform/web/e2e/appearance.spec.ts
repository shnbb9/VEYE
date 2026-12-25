import { expect, request, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { ADITYA, ADMIN, ADMIN_TWO, API_URL, DUAL, freshMember } from "./fixtures/accounts";
import { adminSignIn, cancelledPrefetch, csrfHeaders, expectAdminHome, expectMemberDashboard, expectNoHorizontalOverflow, memberSignIn, open, signUpMember } from "./fixtures/helpers";
import { ADMIN_DEEP, ADMIN_NAV, MEMBER_DEEP, MEMBER_NAV } from "./fixtures/routes";

/* Appearance: Light, Dark or Match device (owner, 25 Dec 2026).

   One choice per account, saved on the account, starting on Match device;
   members choose it in Settings, administrators under Settings → Your account.
   Before sign-in the device decides; the marketing pages are always light.
   What is proved here:
     - each choice changes <html data-theme> at once, survives a reload and
       reaches a second browser (another device) through the account;
     - Match device follows the device, including while the page is open;
     - no flash: the attribute is already right when the document is parsed
       (DOMContentLoaded), before React or the stylesheets;
     - a dual-access person has one choice in both portals;
     - every member and console route draws on the dark design with no
       console error and no sideways scroll. */

test.describe.configure({ timeout: 300_000 });

/** Each page records what <html data-theme> said at DOMContentLoaded. */
async function themedContext(browser: Browser, colorScheme: "light" | "dark"): Promise<BrowserContext> {
  const context = await browser.newContext({ colorScheme });
  await context.addInitScript(() => {
    document.addEventListener("DOMContentLoaded", () => {
      (window as unknown as { __themeAtParse?: string }).__themeAtParse = document.documentElement.dataset.theme;
    });
  });
  return context;
}

const theme = (page: Page) => page.evaluate(() => document.documentElement.dataset.theme);
const atParse = (page: Page) => page.evaluate(() => (window as unknown as { __themeAtParse?: string }).__themeAtParse);

async function expectTheme(page: Page, value: "light" | "dark") {
  await expect(page.locator("html")).toHaveAttribute("data-theme", value);
}

/** Put a seeded account back on Match device, through its own portal. */
async function backToDevice(portal: "member" | "admin", email: string, password: string) {
  const api = await request.newContext({ baseURL: API_URL });
  try {
    const signIn = await api.post(portal === "admin" ? "/api/v1/auth/admin/sign-in" : "/api/v1/auth/sign-in", { data: { email, password, remember: false } });
    expect(signIn.ok()).toBe(true);
    const path = portal === "admin" ? "/api/v1/admin/account/appearance" : "/api/v1/members/me/appearance";
    const saved = await api.put(path, { data: { appearance: "device" }, headers: await csrfHeaders(api) });
    expect(saved.ok()).toBe(true);
  } finally {
    await api.dispose();
  }
}

function watch(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !/favicon/i.test(message.text())) errors.push(`${message.text()} @ ${page.url()}`);
  });
  page.on("pageerror", (error) => { if (!cancelledPrefetch(page, error.message)) errors.push(`pageerror: ${error.message} @ ${page.url()}`); });
  return errors;
}

test.describe("Member appearance", () => {
  test("starts on Match device, and each choice holds across a reload and a second browser", async ({ browser }) => {
    const member = freshMember("e2e");
    const first = await themedContext(browser, "light");
    const page = await first.newPage();
    await signUpMember(page, member);

    await open(page, "/app/settings");
    const card = page.getByTestId("settings-appearance");
    await expect(card.getByTestId("appearance-device")).toBeChecked();
    await expectTheme(page, "light");

    await card.getByText("Dark", { exact: true }).click();
    await expect(card.getByTestId("appearance-dark")).toBeChecked();
    await expectTheme(page, "dark");
    await page.reload();
    await expectTheme(page, "dark");
    expect(await atParse(page), "dark before the first paint, not turned dark afterwards").toBe("dark");
    await expect(page.getByTestId("settings-appearance").getByTestId("appearance-dark")).toBeChecked();

    // Another device: the account carries it; from then on this browser draws it before paint.
    const second = await themedContext(browser, "light");
    const other = await second.newPage();
    await memberSignIn(other, member.email, member.password);
    await expect(other).toHaveURL(/\/app/);
    await expectTheme(other, "dark");
    await open(other, "/app/progress");
    expect(await atParse(other)).toBe("dark");

    // Light holds against a dark device.
    await other.emulateMedia({ colorScheme: "dark" });
    await open(other, "/app/settings");
    await other.getByTestId("settings-appearance").getByText("Light", { exact: true }).click();
    await expectTheme(other, "light");
    await other.reload();
    await expectTheme(other, "light");
    expect(await atParse(other)).toBe("light");

    // Match device follows the device, while the page is open too.
    await other.getByTestId("settings-appearance").getByText("Match device", { exact: true }).click();
    await expectTheme(other, "dark");
    await other.emulateMedia({ colorScheme: "light" });
    await expectTheme(other, "light");
    await other.emulateMedia({ colorScheme: "dark" });
    await expectTheme(other, "dark");

    // The first browser learns the change from the account on its next check.
    await open(page, "/app");
    await expectTheme(page, "light");   // device (light) once the account has answered
    await first.close();
    await second.close();
  });

  test("before sign-in the device decides, and the marketing pages stay light", async ({ browser }) => {
    const context = await themedContext(browser, "dark");
    const page = await context.newPage();
    for (const path of ["/login", "/signup", "/reset-password", "/admin/login", "/onboarding"]) {
      await open(page, path);
      await expectTheme(page, "dark");
      expect(await atParse(page), `${path} parsed dark`).toBe("dark");
    }
    for (const path of ["/", "/why-veye", "/help", "/pricing", "/about", "/privacy", "/terms"]) {
      await page.goto(path, { waitUntil: "domcontentloaded" });
      await expectTheme(page, "light");
      expect(await atParse(page), `${path} parsed light`).toBe("light");
    }
    await context.close();
  });

  test("no flash on a direct visit: the page is dark from the moment it is parsed", async ({ browser }) => {
    const context = await themedContext(browser, "dark");
    const page = await context.newPage();
    await memberSignIn(page, ADITYA.email, ADITYA.password);   // Aditya stays on Match device
    await expectMemberDashboard(page);
    for (const path of ["/app", "/app/mood", "/app/progress/health-number", "/app/settings"]) {
      await page.goto(path, { waitUntil: "domcontentloaded" });
      expect(await atParse(page), path).toBe("dark");
      await expectTheme(page, "dark");
    }
    await context.close();
  });
});

test.describe("Console appearance", () => {
  test.afterAll(async () => { await backToDevice("admin", ADMIN_TWO.email, ADMIN_TWO.password); });

  test("an administrator sets their own, and it holds across a reload and a second browser", async ({ browser }) => {
    const context = await themedContext(browser, "light");
    const page = await context.newPage();
    await adminSignIn(page, ADMIN_TWO.email, ADMIN_TWO.password);
    await expectAdminHome(page);
    await open(page, "/admin/settings?section=account");
    const card = page.getByTestId("settings-admin-appearance");
    await expect(card.getByTestId("appearance-device")).toBeChecked();
    for (const [label, value] of [["Dark", "dark"], ["Light", "light"]] as const) {
      await card.getByText(label, { exact: true }).click();
      await expect(card.getByTestId(`appearance-${value}`)).toBeChecked();
      await expectTheme(page, value);
    }
    await card.getByText("Dark", { exact: true }).click();
    await expectTheme(page, "dark");
    await page.reload();
    expect(await atParse(page)).toBe("dark");

    const second = await themedContext(browser, "light");
    const other = await second.newPage();
    await adminSignIn(other, ADMIN_TWO.email, ADMIN_TWO.password);
    await expectAdminHome(other);
    await expectTheme(other, "dark");
    // The console's own sign-in follows the device, not the account.
    await open(other, "/admin/login");
    await expectTheme(other, "light");

    // Another administrator is untouched.
    const third = await themedContext(browser, "light");
    const cara = await third.newPage();
    await adminSignIn(cara, ADMIN.email, ADMIN.password);
    await expectAdminHome(cara);
    await expectTheme(cara, "light");

    await card.getByText("Match device", { exact: true }).click();
    await expectTheme(page, "light");
    for (const c of [context, second, third]) await c.close();
  });

  test("a dual-access person has one choice in both portals", async ({ browser }) => {
    try {
      const context = await themedContext(browser, "light");
      const page = await context.newPage();
      await memberSignIn(page, DUAL.email, DUAL.password);
      await expect(page).toHaveURL(/\/app/);
      await adminSignIn(page, DUAL.email, DUAL.password);
      await expectAdminHome(page);
      await open(page, "/app/settings");
      await page.getByTestId("settings-appearance").getByText("Dark", { exact: true }).click();
      await expectTheme(page, "dark");
      await open(page, "/admin/settings?section=account");
      await expectTheme(page, "dark");
      await expect(page.getByTestId("settings-admin-appearance").getByTestId("appearance-dark")).toBeChecked();
      await context.close();
    } finally {
      await backToDevice("member", DUAL.email, DUAL.password);
    }
  });
});

test.describe("Every route on the dark design", () => {
  // The seeded accounts are on Match device; a dark device is a dark design.
  test("member routes", async ({ browser }) => {
    const context = await themedContext(browser, "dark");
    const page = await context.newPage();
    const errors = watch(page);
    await memberSignIn(page, ADITYA.email, ADITYA.password);
    await expectMemberDashboard(page);
    for (const path of [...MEMBER_NAV.map((n) => n.path), ...MEMBER_DEEP]) {
      await open(page, path);
      await expectTheme(page, "dark");
      await expect(page.locator("main")).not.toBeEmpty();
      await expectNoHorizontalOverflow(page);
    }
    expect(errors, "browser console errors").toEqual([]);
    await context.close();
  });

  test("console routes", async ({ browser }) => {
    const context = await themedContext(browser, "dark");
    const page = await context.newPage();
    const errors = watch(page);
    await adminSignIn(page, ADMIN.email, ADMIN.password);
    await expectAdminHome(page);
    const api = await request.newContext({ baseURL: API_URL });
    let aditya = "";
    try {
      await api.post("/api/v1/auth/admin/sign-in", { data: { email: ADMIN.email, password: ADMIN.password, remember: false } });
      const rows = (await (await api.get(`/api/v1/admin/members?q=${encodeURIComponent(ADITYA.email)}`)).json()) as { rows: { member_id: string; email: string }[] };
      aditya = rows.rows.find((r) => r.email === ADITYA.email)?.member_id ?? "";
    } finally {
      await api.dispose();
    }
    expect(aditya).not.toBe("");
    for (const path of [...ADMIN_NAV.map((n) => n.path), ...ADMIN_DEEP.map((p) => p.replace("{aditya}", aditya))]) {
      await open(page, path);
      await expectTheme(page, "dark");
      await expect(page.locator("#main-content h1").first()).toBeVisible();
      await expectNoHorizontalOverflow(page);
    }
    expect(errors, "browser console errors").toEqual([]);
    await context.close();
  });
});
