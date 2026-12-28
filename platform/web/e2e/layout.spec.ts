import { expect, test } from "@playwright/test";
import { ADMIN, MAYA } from "./fixtures/accounts";
import { adminSignIn, expectAdminHome, expectMemberDashboard, memberSignIn, open } from "./fixtures/helpers";

/* What the screen sweep of 28 Dec 2026 found that "nothing scrolls sideways"
   cannot see: words against the edge of a phone, a badge hanging out of its
   card, and table rows squeezed until their buttons covered them. */

for (const path of ["/about", "/why-veye", "/terms", "/privacy"]) {
  test(`${path}: no sentence touches the edge of a narrow screen`, async ({ page }) => {
    for (const width of [320, 390, 768, 1100]) {
      await page.setViewportSize({ width, height: 844 });
      if (width === 320) await open(page, path);
      const touching = await page.evaluate(() => [...document.querySelectorAll(".public-site p, .public-site h1, .public-site h2, .public-site h3")]
        .filter((el) => !el.closest("footer, .footer, [class*=announce]") && el.checkVisibility() && el.textContent?.trim())
        .filter((el) => { const g = document.createRange(); g.selectNodeContents(el); const r = g.getBoundingClientRect(); return r.left < 12 || r.right > document.documentElement.clientWidth - 12; })
        .map((el) => el.textContent!.trim().slice(0, 40)));
      expect(touching, `${path} at ${width}`).toEqual([]);
    }
  });
}

test("a reply from Veye stays inside the Contact Us card", async ({ page }) => {
  const reply = { id: "r1", body: "Hello", sent_at: "2026-12-28T10:00:00Z", created_at: "2026-12-28T10:00:00Z" };
  await page.route("**/api/v1/members/me/requests", (route) => route.request().method() !== "GET" ? route.fallback() : route.fulfill({
    contentType: "application/json", headers: { "Access-Control-Allow-Origin": new URL(page.url()).origin, "Access-Control-Allow-Credentials": "true" },
    body: JSON.stringify([{ id: "q1", kind: "contact_us", kind_label: "Contact Us", status: "resolved", status_label: "Resolved", source: "dashboard", name: "Maya", email: "maya@demo.veye.test",
      subject: "", message: "Hi", created_at: "2026-12-28T09:00:00Z", updated_at: "2026-12-28T10:00:00Z", replies: Array.from({ length: 12 }, (_, i) => ({ ...reply, id: `r${i}` })) }]),
  }));
  await memberSignIn(page, MAYA.email, MAYA.password); await expectMemberDashboard(page);
  const flag = page.getByTestId("contact-replies");
  await expect(flag).toHaveText("12 replies from Veye");
  for (const width of [320, 390, 768, 1024, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => flag.evaluate((el) => {
      const a = el.getBoundingClientRect(), b = el.closest(".mini-card")!.getBoundingClientRect();
      return Math.min(b.bottom - a.bottom, a.left - b.left, b.right - a.right, a.top - b.top);
    }), { message: `at ${width}` }).toBeGreaterThanOrEqual(4);
  }
});

test("on a phone a version of a guide is a card, and its buttons cover nothing", async ({ page }) => {
  await adminSignIn(page, ADMIN.email, ADMIN.password); await expectAdminHome(page);
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of ["/admin/companion/settings/guided-experiences", "/admin/settings?section=audit"]) {
    await open(page, path);
    const row = page.locator(".table--stack tbody tr").first();
    await expect(row).toBeVisible();
    const found = await row.evaluate((tr) => {
      const cells = [...tr.children].filter((td) => td.checkVisibility()).map((td) => td.getBoundingClientRect()), box = tr.getBoundingClientRect();
      return {
        named: [...tr.children].every((td) => !!td.getAttribute("data-label")),
        inside: cells.every((c) => c.left >= box.left && c.right <= box.right + 1),
        stacked: cells.every((c, i) => i === 0 || c.top >= cells[i - 1].bottom - 1),
      };
    });
    expect(found, path).toEqual({ named: true, inside: true, stacked: true });
  }
});

test("Why Veye's words never lie on its photographs", async ({ page }) => {
  for (const width of [390, 768, 1025, 1100, 1240, 1325, 1326, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    if (width === 390) await open(page, "/why-veye");
    const lying = await page.evaluate(() => {
      const photos = [...document.querySelectorAll(".why-block__media img")].map((el) => el.getBoundingClientRect());
      return [...document.querySelectorAll(".why-block__body > *")].filter((el) => {
        const g = document.createRange(); g.selectNodeContents(el); const r = g.getBoundingClientRect();
        return photos.some((p) => Math.min(r.right, p.right) - Math.max(r.left, p.left) > 1 && Math.min(r.bottom, p.bottom) - Math.max(r.top, p.top) > 1);
      }).map((el) => el.textContent!.trim().slice(0, 30));
    });
    expect(lying, `at ${width}`).toEqual([]);
  }
});
