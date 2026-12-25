import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { ADMIN, freshMember } from "./fixtures/accounts";
import { adminSignIn, expectAdminHome, expectNoHorizontalOverflow, open, sendAs, signUpMember } from "./fixtures/helpers";

/* The Companion's screens at every width the exercise names, a phone on its
   side, and (with E2E_WEBKIT=1) Safari's engine. Layout only: nothing past the
   edge, the buttons large enough for a thumb, the message box in reach. */

const SIZES = [[320, 568], [360, 740], [390, 844], [414, 896], [768, 1024], [1024, 768], [1280, 800], [1366, 768], [1440, 900], [1920, 1080], [844, 390]] as const;
const ADMIN_PAGES = ["/admin/companion/knowledge-sources", "/admin/companion/settings", "/admin/companion/settings/guided-experiences",
  "/admin/companion/settings/advanced/preview", "/admin/companion/settings/advanced/provider-status",
  "/admin/companion/settings/advanced/retrieval-diagnostics", "/admin/companion/settings/advanced/ai-monitoring"];

/** Every control inside `scope` ends inside the window. */
async function insideTheWindow(page: Page, scope: string) {
  await expect.poll(() => page.evaluate((selector) => [...document.querySelectorAll(`${selector} button, ${selector} a, ${selector} input, ${selector} select, ${selector} textarea`)]
    .filter((el) => { const box = el.getBoundingClientRect(); return box.width > 0 && getComputedStyle(el).position !== "absolute" && !el.closest(".table-wrap, .subnav") && (box.right > window.innerWidth + 1 || box.left < -1); })
    .map((el) => (el.textContent || el.getAttribute("aria-label") || el.tagName).trim().slice(0, 40)), scope)).toEqual([]);
}

/** A picture of each size, for somebody to look through. Kept only when asked for. */
async function picture(page: Page, info: TestInfo, name: string) {
  if (process.env.E2E_SCREENSHOTS === "1") await page.screenshot({ path: info.outputPath("sizes", `${name}.png`) });
}

test("the member's Companion", async ({ page }, info) => {
  test.setTimeout(180_000);
  await signUpMember(page, freshMember("e2e"));
  await open(page, "/app/companion");
  await sendAs(page, "POST", "/api/v1/companion/messages", { message: "How do I plan my meals from my food choices?" });
  await sendAs(page, "POST", "/api/v1/companion/guided-flows/first_time_user/start", {});
  for (const [width, height] of SIZES) {
    await page.setViewportSize({ width, height });
    await open(page, "/app/companion?flow=first_time_user");
    await expect(page.getByTestId("suggested-actions").first(), `${width}x${height}`).toBeAttached();
    await expect(page.locator("#guidedChoices")).toBeAttached();
    await expectNoHorizontalOverflow(page);
    await insideTheWindow(page, ".bot-layout");
    const small = await page.getByTestId("suggested-actions").first().locator("button").evaluateAll((all) => all.filter((b) => b.getBoundingClientRect().height < 40).length);
    expect(small, `${width}x${height}: buttons under 40px high`).toBe(0);
    await page.locator("#chatInput").scrollIntoViewIfNeeded();
    await expect(page.locator("#chatInput")).toBeInViewport();
    await picture(page, info, `companion-${width}x${height}`);
  }
});

test("the administrator's Companion screens", async ({ page }, info) => {
  test.setTimeout(300_000);
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  for (const path of ADMIN_PAGES) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, path);
    await expect(page.locator(".loading-row")).toHaveCount(0);
    for (const [width, height] of SIZES) {
      await page.setViewportSize({ width, height });
      await expectNoHorizontalOverflow(page);
      await insideTheWindow(page, "#main-content");
      await picture(page, info, `${path.split("/").pop()}-${width}x${height}`);
    }
  }
});
