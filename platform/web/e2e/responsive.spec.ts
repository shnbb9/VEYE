import { expect, test, type Page } from "@playwright/test";
import { ADITYA, ADMIN } from "./fixtures/accounts";
import { adminSignIn, cancelledPrefetch, expectAdminHome, expectMemberDashboard, expectNoHorizontalOverflow, memberSignIn, open } from "./fixtures/helpers";

/* Responsive acceptance at the four agreed widths: no console errors and no
   horizontal page overflow on the public, member and admin screens a beta
   tester reaches. Content checks live in the journey specs; this one only
   guards layout and cleanliness so it stays fast. */

const WIDTHS = [
  { name: "1440", width: 1440, height: 900 },
  { name: "1366", width: 1366, height: 768 },
  { name: "768", width: 768, height: 1024 },
  { name: "390", width: 390, height: 844 },
];
const PUBLIC = ["/", "/why-veye", "/about", "/help", "/pricing", "/login", "/signup", "/onboarding",
  // Architecture V2: the emailed saved-result link and the deletion status page.
  "/saved-result", "/account-deleted"];
/** The pages that carry the public navigation; the auth screens use AuthFrame. */
const MARKETING = ["/", "/why-veye", "/about", "/help", "/pricing"];
const MEMBER = ["/app", "/app/progress", "/app/progress/health-assessment", "/app/progress/simple-quiz", "/app/mood", "/app/food-diary", "/app/food-choices", "/app/companion", "/app/fitness", "/app/supplements", "/app/resources", "/app/settings",
  "/app/sharing-request", "/app/saved-result"];
const ADMIN_PAGES = ["/admin", "/admin/members", "/admin/members/trends", "/admin/members/invitations", "/admin/finance", "/admin/finance?tab=plans", "/admin/assessments", "/admin/care", "/admin/requests", "/admin/content", "/admin/insights", "/admin/settings", "/admin/companion/conversations", "/admin/companion/settings/guided-experiences",
  "/admin/members/prospects", "/admin/members/deletions", "/admin/care/fitness-library", "/admin/care/custom-foods",
  // Added 15 Nov 2026: Knowledge Sources ran 55px past a 390px screen and the
  // settings sections squeezed their row controls, and this list never
  // visited them.
  "/admin/companion/knowledge-sources", "/admin/companion/feedback", "/admin/companion/settings",
  "/admin/settings?section=product", "/admin/settings?section=administrators", "/admin/settings?section=features"];

/** Headings must step down one level at a time, in document order.
 *
 *  My Progress went h1 -> h3 (its module tiles use no headings at all, so the
 *  Health Number card was the first one below the title) and Resources went
 *  h1 -> h3 five times before reaching its h2. A reader navigating by heading
 *  is told there is a level in between that does not exist. */
/** Every visible control must be addressable by a name.
 *
 *  A control whose label is hidden by CSS at some width keeps its box and
 *  loses its accessible name, and nothing on screen looks wrong. That is how
 *  the public site's only call to action became a 34x16 empty pill below 920px
 *  and how the console's nine rail links announced nothing between 761 and
 *  1024 — neither of which any test saw, because nothing asked at a width
 *  where the label was hidden.
 *
 *  `aria-hidden` controls are excluded: they are hidden from assistive
 *  technology on purpose, decoration a mouse can reach and a reader is told
 *  to ignore. */
async function expectEveryControlIsNamed(page: Page, path: string) {
  const unnamed = await page.evaluate(() => {
    const out: string[] = [];
    const describe = (el: Element) => {
      const cls = typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/)[0] : "";
      const text = (el.textContent ?? "").replace(/\s+/g, " ").trim().slice(0, 30);
      return `${el.tagName.toLowerCase()}${cls}${text ? ` (text: ${text})` : ""}`;
    };
    // The text a person can see, node by node. `innerText` is empty in WebKit for
    // unselectable text, which is perfectly visible; hidden text still counts as none.
    const shown = (node: Element): string => {
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      let text = "";
      while (walker.nextNode()) if (walker.currentNode.parentElement?.checkVisibility({ visibilityProperty: true })) text += walker.currentNode.nodeValue ?? "";
      return text.trim();
    };
    for (const el of document.querySelectorAll('button, a[href], input:not([type="hidden"]), select, textarea, [role="button"]')) {
      if (el.closest('[aria-hidden="true"]')) continue;
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") continue;
      const box = el.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) continue;

      const labelled = (el as HTMLInputElement).labels?.length
        ? [...(el as HTMLInputElement).labels!].map((l) => l.innerText).join(" ") : "";
      const by = el.getAttribute("aria-labelledby");
      const name = (el.getAttribute("aria-label") ?? "").trim()
        || (el.getAttribute("title") ?? "").trim()
        || shown(el)
        || labelled.trim()
        || (by ? (document.getElementById(by)?.innerText ?? "").trim() : "")
        || (el.getAttribute("placeholder") ?? "").trim()
        || ((el as HTMLInputElement).value ?? "").trim();
      if (!name) out.push(describe(el));
    }
    return out;
  });
  expect(unnamed, `${path}: control(s) with no accessible name`).toEqual([]);
}

async function expectHeadingOrder(page: Page, path: string) {
  const jumps = await page.evaluate(() => {
    const out: string[] = [];
    let previous = 0;
    for (const h of document.querySelectorAll("h1,h2,h3,h4,h5,h6")) {
      const style = getComputedStyle(h);
      if (style.display === "none" || style.visibility === "hidden") continue;
      const level = Number(h.tagName[1]);
      if (previous && level > previous + 1) out.push(`h${previous} -> h${level} at "${(h.textContent ?? "").trim().slice(0, 40)}"`);
      previous = level;
    }
    return out;
  });
  expect(jumps, `${path}: heading levels skip a step`).toEqual([]);
}

function watchConsole(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => { if (message.type() === "error" && !/hmr|favicon|ERR_CONNECTION_REFUSED.*ws/i.test(message.text())) errors.push(message.text()); });
  page.on("pageerror", (error) => { if (!cancelledPrefetch(page, error.message)) errors.push(`pageerror: ${error.message}`); });
  return errors;
}

for (const size of WIDTHS) {
  test.describe(`${size.name}px`, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    test(`public pages`, async ({ page }) => {
      const errors = watchConsole(page);
      for (const path of PUBLIC) {
        await open(page, path);
        await expectNoHorizontalOverflow(page);
        await expectHeadingOrder(page, path);
        await expectEveryControlIsNamed(page, path);
        // The site's only call to action has to be findable by its name at
        // every width. `.nav__cta span { display: none }` hid BOTH spans below
        // 920px — the "Get Started" label and the arrow glyph meant to replace
        // it — leaving a 34x16 bordered pill with nothing inside and no
        // accessible name: getByRole found nothing at 920, 768 or 390.
        if (MARKETING.includes(path)) {
          const cta = page.getByRole("link", { name: /^Get Started$/i }).first();
          await expect(cta, `${path} at ${size.name}: the nav CTA has no accessible name`).toHaveCount(1);
          const box = await cta.boundingBox();
          expect(box?.width ?? 0, `${path} at ${size.name}: the nav CTA collapsed to an empty pill`).toBeGreaterThan(50);
        }
      }
      expect(errors).toEqual([]);
    });

    test(`member pages`, async ({ page }) => {
      const errors = watchConsole(page);
      await memberSignIn(page, ADITYA.email, ADITYA.password);
      await expectMemberDashboard(page);
      for (const path of MEMBER) {
        await open(page, path);
        await expect(page.locator("main")).toBeVisible();
        await expectNoHorizontalOverflow(page);
        await expectHeadingOrder(page, path);
        await expectEveryControlIsNamed(page, path);
      }
      expect(errors).toEqual([]);
    });

    // Below 768px the console's stylesheet hides the tab strip and shows a
    // labelled section selector instead. The selector was never rendered, so
    // a phone had no way between the sections of 17 screens (15 Nov 2026).
    if (size.width <= 768) {
      test(`admin sections are reachable from the section selector`, async ({ page }) => {
        await adminSignIn(page, ADMIN.email, ADMIN.password);
        await expectAdminHome(page);
        await open(page, "/admin/settings");
        await expect(page.locator(".subnav")).toBeHidden();
        const picker = page.getByRole("combobox", { name: "Section" });
        await expect(picker).toBeVisible();
        await picker.selectOption({ label: "Product settings" });
        await expect(page).toHaveURL(/section=product/);
        await expect(page.getByTestId("support-email-input")).toBeVisible();

        await open(page, "/admin/companion/conversations");
        await page.getByRole("combobox", { name: "Section" }).selectOption({ label: "Knowledge Sources" });
        await expect(page).toHaveURL(/\/admin\/companion\/knowledge-sources/);
        await expectNoHorizontalOverflow(page);

        if (size.width <= 640) {
          // A row's control takes the whole row, not the 40px icon column.
          await open(page, "/admin/settings?section=product");
          const box = await page.getByTestId("retention-apply").boundingBox();
          expect(box?.width ?? 0, "a row control was squeezed into the icon column").toBeGreaterThan(120);
        }
      });
    }

    test(`admin pages`, async ({ page }) => {
      const errors = watchConsole(page);
      await adminSignIn(page, ADMIN.email, ADMIN.password);
      await expectAdminHome(page);

      // Between 761px and 1024px the rail is icon-only
      // (`.nav-link span { display: none }`), and the accessible name went with
      // the label: nine links and a Sign out button announcing nothing at all.
      // navigation.spec.ts addresses the rail by name but only at the default
      // width, so it never saw this.
      const rail = page.getByRole("navigation", { name: "Main" });
      for (const label of ["Home", "Members", "Care Studio", "Assessments", "Companion", "Requests & Inbox", "Content", "Insights", "Settings"]) {
        await expect(rail.getByRole("link", { name: label, exact: true }),
                     `the rail's "${label}" has no accessible name at ${size.name}px`).toHaveCount(1);
      }

      for (const path of ADMIN_PAGES) {
        await open(page, path);
        await expect(page.locator("#main-content")).toBeVisible();
        await expectNoHorizontalOverflow(page);
        await expectHeadingOrder(page, path);
        await expectEveryControlIsNamed(page, path);
      }
      expect(errors).toEqual([]);
    });
  });
}
