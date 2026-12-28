import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { ADMIN, freshMember } from "./fixtures/accounts";
import { adminSignIn, expectAdminHome, open, sendAs, signUpMember } from "./fixtures/helpers";

/* The Companion's screens at every width the exercise names, a phone on its
   side, and (with E2E_WEBKIT=1) Safari's engine. Layout only: nothing past the
   edge, the buttons large enough for a thumb, the message box in reach. */

const SIZES = [[320, 568], [360, 740], [390, 844], [414, 896], [768, 1024], [1024, 768], [1280, 800], [1366, 768], [1440, 900], [1920, 1080], [844, 390]] as const;
const ADMIN_PAGES = ["/admin/companion/knowledge-sources", "/admin/companion/settings", "/admin/companion/settings/guided-experiences",
  "/admin/companion/settings/advanced/preview", "/admin/companion/settings/advanced/provider-status",
  "/admin/companion/settings/advanced/retrieval-diagnostics", "/admin/companion/settings/advanced/ai-monitoring", "/admin/companion/settings/advanced/ai-usage"];

/** What is past the edge at this size, by name: the page itself, if it scrolls
 *  sideways, with what makes it, and any control in `scope` outside the window.
 *  Everything is collected before anything fails, so one run tells it all. */
async function pastTheEdge(page: Page, scope: string): Promise<string[]> {
  const look = () => page.evaluate((selector) => {
    const name = (el: Element) => `${el.tagName.toLowerCase()}${typeof el.className === "string" && el.className ? `.${el.className.trim().split(/\s+/).join(".")}` : ""} "${(el.textContent || el.getAttribute("aria-label") || "").trim().slice(0, 30)}" to ${Math.round(el.getBoundingClientRect().right)}`;
    const past = (el: Element) => { const box = el.getBoundingClientRect(); return box.width > 0 && getComputedStyle(el).position !== "absolute" && !el.closest(".table-wrap, .subnav, .rail, #quickReplies, #guidedOffer") && (box.right > window.innerWidth + 1 || box.left < -1); };
    const found: string[] = [];
    if (document.documentElement.scrollWidth > window.innerWidth + 1) {
      const wide = [...document.body.querySelectorAll("*")].filter((el) => past(el) && ![...el.children].some(past));
      found.push(`the page is ${document.documentElement.scrollWidth} wide: ${wide.slice(0, 4).map(name).join(" | ")}`);
    }
    const controls = ["button", "a", "input", "select", "textarea"].map((tag) => `${selector} ${tag}`).join(", ");
    return [...found, ...[...document.querySelectorAll(controls)].filter(past).slice(0, 4).map(name)];
  }, scope);
  let found: string[] = [];
  for (let i = 0; i < 6; i++) {           // a resize settles, or it does not
    found = await look();
    if (!found.length) break;
    await page.waitForTimeout(250);
  }
  return found;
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
  const faults: string[] = [];
  for (const [width, height] of SIZES) {
    await page.setViewportSize({ width, height });
    await open(page, "/app/companion?flow=first_time_user");
    await expect(page.getByTestId("suggested-actions").first(), `${width}x${height}`).toBeAttached();
    await expect(page.locator("#guidedChoices")).toBeAttached();
    faults.push(...(await pastTheEdge(page, ".bot-layout")).map((fault) => `${width}x${height}: ${fault}`));
    // Asked again while the reply is still sliding in: mid-slide a 40px button can measure a hair less.
    await expect.poll(() => page.getByTestId("suggested-actions").first().locator("button").evaluateAll((all) => all.map((b) => Math.round(b.getBoundingClientRect().height)).filter((h) => h < 40)),
      `${width}x${height}: buttons under 40px high`).toEqual([]);
    await page.locator("#chatInput").scrollIntoViewIfNeeded();
    await expect(page.locator("#chatInput")).toBeInViewport();
    await picture(page, info, `companion-${width}x${height}`);
  }
  expect(faults).toEqual([]);
});

test("the administrator's Companion screens", async ({ page }, info) => {
  test.setTimeout(300_000);
  await adminSignIn(page, ADMIN.email, ADMIN.password);
  await expectAdminHome(page);
  const faults: string[] = [];
  for (const path of ADMIN_PAGES) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, path);
    await expect(page.locator(".loading-row")).toHaveCount(0);
    for (const [width, height] of SIZES) {
      await page.setViewportSize({ width, height });
      faults.push(...(await pastTheEdge(page, "#main-content")).map((fault) => `${path} ${width}x${height}: ${fault}`));
      await picture(page, info, `${path.split("/").pop()}-${width}x${height}`);
    }
  }
  expect(faults).toEqual([]);
});
