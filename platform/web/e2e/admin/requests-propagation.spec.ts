import { expect, test, type Browser, type Page } from "@playwright/test";
import { ADMIN, ADMIN_TWO, ADITYA, freshMember } from "../fixtures/accounts";
import { adminSignIn, expectAdminHome, expectMemberDashboard, memberSignIn, open, portalSessions, signUpMember, waitForMail, waitForMailWith, confirmDialog } from "../fixtures/helpers";

/* Admin ↔ member propagation, both directions:
   - a member's Contact Us / Join Beta and a visitor's Help question land in
     Requests & Inbox, are answered from the request itself, move through the
     statuses, and show on Member 360;
   - the console's support details, a published daily tip and an edited FAQ
     reach the member dashboard and the public Help page;
   - two administrator accounts have the same plain capability. */

const stamp = Date.now().toString(36);

async function memberBrowser(browser: Browser, email: string, password: string): Promise<Page> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await memberSignIn(page, email, password);
  await expectMemberDashboard(page);
  return page;
}

test.describe.serial("Requests & Inbox and content propagation", () => {
  test("member Contact Us and Join Beta reach the inbox; the answer reaches the member; status moves show back to the member and on Member 360", async ({ browser, page }) => {
    const member = freshMember("e2e");
    const mayaContext = await browser.newContext();
    const maya = await mayaContext.newPage();
    await signUpMember(maya, member);
    await open(maya, "/app");
    await expectMemberDashboard(maya);
    // Contact Us from the dashboard card.
    await maya.getByTestId("contact-us").click();
    await maya.locator("#contactSubject").fill(`E2E contact ${stamp}`);
    await maya.locator("#contactMessage").fill("Is my first Health Number kept when I retake the assessment?");
    await maya.getByTestId("contact-send").click();
    await expect(maya.getByTestId("contact-dialog")).toHaveCount(0);
    // (The dashboard's Join Beta button was removed for prototype parity,
    // 14 Nov 2026; Contact Us is the member's request here.)

    await adminSignIn(page, ADMIN.email, ADMIN.password);
    await expectAdminHome(page);
    await expect(page.getByTestId("home-requests-open")).toHaveText(/^\d+$/);
    expect(Number(await page.getByTestId("home-requests-open").textContent())).toBeGreaterThanOrEqual(1);

    await page.getByRole("link", { name: "Requests & Inbox" }).first().click();
    await expect(page).toHaveURL(/\/admin\/requests/);
    await page.getByLabel("Search requests").fill(`E2E contact ${stamp}`);
    const row = page.getByTestId("requests-list").locator(".flag").first();
    await expect(row).toContainText(`${member.firstName} ${member.lastName}`);
    await row.click();
    const detail = page.getByTestId("request-detail");
    await expect(detail).toContainText("Is my first Health Number kept");
    await expect(detail).toContainText(member.email);

    /* The team's support address was told that it arrived, and only that
       (owner, 26 Nov 2026); the console says where the email went. */
    const api = process.env.E2E_API_URL ?? "http://localhost:8001";
    const support = ((await (await page.request.get(`${api}/api/v1/settings/support`)).json()) as { support_email: string }).support_email;
    await expect(page.getByTestId("request-team-notice")).toContainText(`Sent to ${support}`);
    const sentByMember = (await maya.evaluate(async (base) => (await fetch(`${base}/api/v1/members/me/requests`, { credentials: "include" })).json(), api)) as { id: string; subject: string }[];
    const requestId = sentByMember.find((r) => r.subject === `E2E contact ${stamp}`)!.id;
    const told = await waitForMailWith(support, "Veye: a new Contact Us message", `/admin/requests?id=${requestId}`);
    expect(told.text).toContain("a signed-in member");
    for (const privateBit of [member.email, member.lastName, `E2E contact ${stamp}`, "Is my first Health Number kept"]) expect(told.text).not.toContain(privateBit);

    await page.getByTestId("request-progress").click();
    await expect(detail.locator(".chip").first()).toHaveText("In progress");

    /* Answer from the request itself: the reply is emailed to the address on
       the request, kept against it, and leaves the status where it was. */
    const answer = `Yes — every result you save is kept (E2E ${stamp}).`;
    await page.getByTestId("request-reply").fill(answer);
    await page.getByTestId("request-send-reply").click();
    await expect(page.getByTestId("request-reply-result")).toContainText(`Sent to ${member.email}`);
    await expect(page.getByTestId("request-replies")).toContainText(answer);
    await expect(page.getByTestId("request-replies")).toContainText(member.email); // who it went to
    await expect(page.getByTestId("request-reply")).toHaveValue("");
    await expect(detail.locator(".chip").first()).toHaveText("In progress"); // replying is not resolving
    // …so the row has to carry it, or an answered request looks untouched.
    await expect(page.getByTestId("requests-list").locator(".flag").first()).toContainText("Answered");
    const delivered = await waitForMail(member.email, "Veye replied to your message");
    expect(delivered.text).toContain(answer);

    // The member sees it against their own message, without the internal note.
    await open(maya, "/app");
    await expect(maya.getByTestId("contact-replies")).toHaveText("1 reply from Veye");
    await maya.getByTestId("contact-us").click();
    await expect(maya.getByTestId("contact-history")).toContainText(answer);
    await expect(maya.getByTestId("contact-history")).toContainText(`E2E contact ${stamp}`);
    await maya.getByTestId("contact-dialog").getByRole("button", { name: "Cancel" }).click();

    await page.getByTestId("request-note").fill("Answered in the console; nothing outstanding.");
    await page.getByTestId("request-resolve").click();
    await expect(detail.locator(".chip").first()).toHaveText("Resolved");
    // it moved out of Open and into Resolved
    await page.getByRole("tab", { name: "Resolved" }).click();
    await expect(page.getByTestId("requests-list")).toContainText(`E2E contact ${stamp}`);

    // Member 360 → Requests tab lists it with the new status; the member's own list agrees.
    await page.getByRole("link", { name: "Open Member 360" }).click();
    await expect(page).toHaveURL(/\/admin\/members\/[0-9a-f-]{36}/);
    await page.getByRole("link", { name: "Requests", exact: true }).click();
    await expect(page.getByTestId("m360-requests")).toContainText(`E2E contact ${stamp}`);
    await expect(page.getByTestId("m360-requests")).toContainText("Resolved");
    const mine = await maya.evaluate(async (api) => (await fetch(`${api}/api/v1/members/me/requests`, { credentials: "include" })).json(), process.env.E2E_API_URL ?? "http://localhost:8001") as Record<string, unknown>[];
    const thread = mine.find((r) => r.subject === `E2E contact ${stamp}`)!;
    expect(thread.status).toBe("resolved");
    expect((thread.replies as { body: string }[])[0].body).toBe(answer);
    // The console's own record is not on the member's wire at all.
    for (const internal of ["resolution_note", "handled_by", "handled_at"]) expect(thread).not.toHaveProperty(internal);
    await mayaContext.close();
  });

  test("support details, a published daily tip and an edited FAQ propagate to member and public surfaces", async ({ browser, page }) => {
    await adminSignIn(page, ADMIN.email, ADMIN.password);
    await expectAdminHome(page);

    // Support email (Settings → Product settings).
    await open(page, "/admin/settings?section=product");
    const emailField = page.getByTestId("support-email-input");
    await expect(emailField).toHaveValue(/@/);
    const original = await emailField.inputValue();
    await emailField.fill(`support.${stamp}@veye.test`);
    await page.getByTestId("support-save").click();
    await expect(page.getByTestId("support-saved")).toBeVisible();

    // Daily tip: publish the seeded draft with our own text. The original text
    // and status are put back at the end: this database is also the owner's
    // live demo, and a published "E2E daily tip" once stayed on every member
    // dashboard after this test.
    await open(page, "/admin/content?group=member_copy");
    const tipRow = page.getByTestId("content-table").locator("tr", { hasText: "daily_health_tip" });
    const originalTipStatus = ((await tipRow.locator(".chip").textContent()) ?? "").trim();
    await tipRow.getByRole("button", { name: "Edit" }).click();
    const originalTip = await page.locator("#ce-body").inputValue();
    await page.locator("#ce-body").fill(`E2E daily tip ${stamp}: drink a glass of water before each meal.`);
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-table").locator("tr", { hasText: "daily_health_tip" })).toContainText(`E2E daily tip ${stamp}`);
    const publish = page.getByTestId("content-table").locator("tr", { hasText: "daily_health_tip" }).getByRole("button", { name: "Publish", exact: true });
    if (await publish.count()) await publish.click();
    await expect(page.getByTestId("content-table").locator("tr", { hasText: "daily_health_tip" }).locator(".chip")).toHaveText("Published");

    // FAQ: edit one answer.
    await open(page, "/admin/content?group=help_faq");
    const faqRow = page.getByTestId("content-table").locator("tr", { hasText: "what_is_metabolism" });
    await faqRow.getByRole("button", { name: "Edit" }).click();
    const answer = page.locator("#ce-body");
    const originalAnswer = await answer.inputValue();
    await answer.fill(`${originalAnswer.replace(/ \(E2E [a-z0-9]+\)$/, "")} (E2E ${stamp})`);
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-save")).toHaveCount(0); // drawer closed = saved
    // the table truncates long answers; confirm through the editor itself
    await faqRow.getByRole("button", { name: "Edit" }).click();
    await expect(page.locator("#ce-body")).toHaveValue(new RegExp(String.raw`\(E2E ${stamp}\)$`));
    await page.getByRole("button", { name: "Cancel" }).click();

    // Member dashboard shows the new support address and the published tip.
    const aditya = await memberBrowser(browser, ADITYA.email, ADITYA.password);
    await expect(aditya.getByTestId("support-email")).toHaveText(`support.${stamp}@veye.test`);
    await expect(aditya.getByTestId("daily-tip")).toContainText(`E2E daily tip ${stamp}`);
    await aditya.context().close();

    // Public Help page shows the edited answer (rendered per request).
    await open(page, "/help");
    await expect(page.locator('.faq__item[data-key="what_is_metabolism"]')).toContainText(`(E2E ${stamp})`);

    // ...and does NOT take the support address from Product settings. The two
    // addresses are a deliberate client split, carried from the approved
    // prototype (login + help = help@veye.co; dashboard + terms + privacy =
    // contact@veye.co). The console used to tell the administrator that saving
    // here reached "the public Help page", which would have sent members to an
    // address nobody had been told was live.
    await expect(page.locator(".help-contact")).toContainText("help@veye.co");
    await expect(page.locator(".help-contact")).not.toContainText(`support.${stamp}@veye.test`);

    // Restore the support address and the FAQ wording so the seed stays recognisable.
    await open(page, "/admin/settings?section=product");
    await page.getByTestId("support-email-input").fill(original);
    await page.getByTestId("support-save").click();
    await expect(page.getByTestId("support-saved")).toBeVisible();
    await open(page, "/admin/content?group=help_faq");
    await page.getByTestId("content-table").locator("tr", { hasText: "what_is_metabolism" }).getByRole("button", { name: "Edit" }).click();
    await page.locator("#ce-body").fill(originalAnswer.replace(/ \(E2E [a-z0-9]+\)$/, ""));
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-save")).toHaveCount(0);
    await open(page, "/help");
    await expect(page.locator('.faq__item[data-key="what_is_metabolism"]')).not.toContainText("(E2E");

    // ...and the daily tip: its own words, and unpublished again if it was a draft.
    await open(page, "/admin/content?group=member_copy");
    const tipAgain = () => page.getByTestId("content-table").locator("tr", { hasText: "daily_health_tip" });
    await tipAgain().getByRole("button", { name: "Edit" }).click();
    await page.locator("#ce-body").fill(originalTip);
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-save")).toHaveCount(0);
    if (originalTipStatus !== "Published") { await tipAgain().getByRole("button", { name: "Unpublish" }).click(); await confirmDialog(page); }
    await expect(tipAgain().locator(".chip")).toHaveText(originalTipStatus);
    await expect(tipAgain()).not.toContainText(`E2E daily tip ${stamp}`);
  });

  test("the development sections' status line is the published Member copy entry", async ({ browser, page }) => {
    await adminSignIn(page, ADMIN.email, ADMIN.password);
    await expectAdminHome(page);
    await open(page, "/admin/content?group=member_copy");
    const row = () => page.getByTestId("content-table").locator("tr", { hasText: "development_section_note" });
    await expect(row().locator(".chip")).toHaveText("Published");
    await row().getByRole("button", { name: "Edit" }).click();
    // A run stopped half-way leaves its own words behind; never keep those.
    const found = await page.locator("#ce-body").inputValue();
    const original = /\(E2E [a-z0-9]+\)/.test(found) ? "Under development \u2014 more coming." : found;
    await page.locator("#ce-body").fill(`Coming in the spring (E2E ${stamp}).`);
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-save")).toHaveCount(0);

    // Every development section reads it: three with content, one holding screen.
    const aditya = await memberBrowser(browser, ADITYA.email, ADITYA.password);
    for (const path of ["/app/supplements", "/app/fitness", "/app/resources", "/app/mindfulness"]) {
      await open(aditya, path);
      await expect(aditya.locator(".dev-more")).toHaveText(`Coming in the spring (E2E ${stamp}).`);
    }

    // Put the approved wording back, and the screens follow it.
    await row().getByRole("button", { name: "Edit" }).click();
    await page.locator("#ce-body").fill(original);
    await page.getByTestId("content-save").click();
    await expect(page.getByTestId("content-save")).toHaveCount(0);
    await open(aditya, "/app/fitness");
    await expect(aditya.locator(".dev-more")).toHaveText(original);
    await aditya.context().close();
  });

  test("a second administrator has the same plain capability; the console never grants member access", async ({ page }) => {
    await adminSignIn(page, ADMIN_TWO.email, ADMIN_TWO.password);
    await expectAdminHome(page);
    await open(page, "/admin/requests");
    await expect(page.getByTestId("requests-counts")).toBeVisible();
    await open(page, "/admin/settings");
    await expect(page.getByTestId("settings-admin-email")).toHaveText(ADMIN_TWO.email);
    await expect(page.getByText("one administrator capability")).toBeVisible();
    await open(page, "/admin/settings?section=features");
    await expect(page.getByTestId("settings-features")).toContainText("Requests & Inbox");
    // an admin-only account still cannot enter the member application
    const sessions = await portalSessions(page);
    expect(sessions.admin?.email).toBe(ADMIN_TWO.email);
    expect(sessions.member).toBeNull();
    await open(page, "/app");
    await expect(page).toHaveURL(/\/login\?next=%2Fapp/);
  });
});
