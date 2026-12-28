import { expect, test } from "@playwright/test";
import { ADITYA, freshMember } from "../fixtures/accounts";
import { expectMemberDashboard, linkFrom, memberSignIn, portalSessions, signUpMember, submitSignUp, toPath, waitForMail, open } from "../fixtures/helpers";

test.describe("Member portal — sign-up, verification, sign-in, reset", () => {
  test("a visitor signs up, is asked to check their email, verifies (Mailpit), then signs in", async ({ page }) => {
    const member = freshMember("signup");
    // Signing up says "check your email" and signs nobody in.
    await submitSignUp(page, member);
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    await expect(page).toHaveURL(/\/signup$/);
    expect((await portalSessions(page)).member).toBeNull();

    // Before the address is proven, the right password is still not a sign-in.
    await memberSignIn(page, member.email, member.password);
    await expect(page.getByTestId("login-unverified")).toContainText("Please verify your email address first");
    await expect(page).toHaveURL(/\/login/);
    expect((await portalSessions(page)).member).toBeNull();

    // The link arrives in the local mailbox, proves the address once, and signs nobody in.
    const mail = await waitForMail(member.email, "Verify your Veye email address");
    await open(page, toPath(linkFrom(mail.text, "verify-email")));
    await expect(page.getByText("Your email address is verified.")).toBeVisible();
    expect((await portalSessions(page)).member).toBeNull();
    await expect(page.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", /\/login\?flash=verified/);
    await open(page, toPath(linkFrom(mail.text, "verify-email")));
    await expect(page.getByText(/already been used/)).toBeVisible();

    // Verified: the same password now signs in, as a MEMBER session only.
    await memberSignIn(page, member.email, member.password);
    await expect(page).toHaveURL(/\/(app|onboarding)/);
    const sessions = await portalSessions(page);
    expect(sessions.member?.email).toBe(member.email);
    expect(sessions.admin).toBeNull();
    await open(page, "/app");
    await expectMemberDashboard(page);
  });

  test("an unverified sign-in can have the link sent again", async ({ page }) => {
    const member = freshMember("signup");
    await submitSignUp(page, member);
    await memberSignIn(page, member.email, member.password);
    const notice = page.getByTestId("login-unverified");
    await expect(notice).toContainText("Please verify your email address first");
    await notice.getByTestId("login-resend").click();
    await expect(notice.getByTestId("login-resent")).toHaveText("Sent — check your inbox.");
  });

  test("signing up with an address that already has an account gets the same answer", async ({ page }) => {
    // ADITYA is a seeded, verified member. The screen must not say so.
    const answers: { status: number; body: string }[] = [];
    page.on("response", async (response) => {
      if (response.url().endsWith("/api/v1/auth/sign-up") && response.request().method() === "POST") {
        answers.push({ status: response.status(), body: await response.text().catch(() => "") });
      }
    });
    await submitSignUp(page, { email: ADITYA.email, password: "Another-Password!2026", firstName: "Someone", lastName: "Else" });
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    // Next's route announcer is an empty alert outside <main>; nothing in the page warns.
    await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
    expect((await portalSessions(page)).member).toBeNull();

    const fresh = freshMember("signup");
    await submitSignUp(page, fresh);
    await expect.poll(() => answers.length).toBe(2);
    // Same status and the same body shape for a known and an unknown address.
    expect(answers[0].status).toBe(answers[1].status);
    expect(answers[0].body).toBe(answers[1].body);
  });

  test("somebody else signed up with the address first: whoever has the mailbox chooses the password", async ({ page }) => {
    const stranger = freshMember("signup"), owner = { ...stranger, password: `${stranger.password}-mine` }, chosen = `${stranger.password}-chosen`;
    await submitSignUp(page, stranger);
    await submitSignUp(page, owner);        // the same answer: nothing says that somebody was first
    const mail = await waitForMail(owner.email, "Verify your Veye email address");
    await open(page, toPath(linkFrom(mail.text, "verify-email")));
    await expect(page.getByText("One more step: choose your password.")).toBeVisible();
    await page.getByRole("link", { name: "Choose your password" }).click();
    await page.getByPlaceholder("New password", { exact: true }).fill(chosen);
    await page.getByPlaceholder("Confirm new password").fill(chosen);
    await page.getByRole("button", { name: "Save new password" }).click();
    await expect(page).toHaveURL(/\/login\?flash=reset/);
    await memberSignIn(page, stranger.email, stranger.password);
    await expect(page.getByText(/do not match/)).toBeVisible();
    await memberSignIn(page, owner.email, chosen);
    await expect(page).toHaveURL(/\/(app|onboarding)/);
  });

  test("a seeded member signs in and out; signing out ends only the member session", async ({ page }) => {
    await memberSignIn(page, ADITYA.email, ADITYA.password);
    await expectMemberDashboard(page);
    await expect(page.getByRole("heading", { name: `Welcome back ${ADITYA.firstName}` })).toBeVisible();

    await page.getByRole("button", { name: "Log out" }).click();
    await expect(page).toHaveURL(/\/$/);
    expect((await portalSessions(page)).member).toBeNull();

    // The member portal is closed now.
    await open(page, "/app");
    await expect(page).toHaveURL(/\/login\?next=%2Fapp/);
  });

  test("wrong credentials are refused without saying which part was wrong", async ({ page }) => {
    await memberSignIn(page, ADITYA.email, "not-the-password-2026");
    await expect(page.getByText("That email address and password do not match.")).toBeVisible();
    await expect(page).toHaveURL(/\/login/);
  });

  test("forgot / reset password by email returns to the member sign-in", async ({ page }) => {
    const member = freshMember("reset");
    // create (and verify) the member through the real screens, then sign out
    await signUpMember(page, member);
    await page.context().clearCookies();

    await open(page, "/login");
    await page.getByRole("button", { name: "Forgot your password?" }).click();
    await page.getByRole("button", { name: /Reset by email/ }).click();
    await page.locator("#pwEmail").fill(member.email);
    await page.getByRole("button", { name: "Send reset link" }).click();
    await expect(page.getByText(`A reset link has now been emailed to ${member.email}, if it belongs to a Veye account.`)).toBeVisible();

    const mail = await waitForMail(member.email, "Reset your Veye password");
    const link = linkFrom(mail.text, "reset-password");
    expect(link).not.toContain("portal=admin");
    await open(page, toPath(link));
    const newPassword = `${member.password}-new`;
    await page.getByPlaceholder("New password", { exact: true }).fill(newPassword);
    await page.getByPlaceholder("Confirm new password").fill(newPassword);
    await page.getByRole("button", { name: "Save new password" }).click();
    await expect(page).toHaveURL(/\/login\?flash=reset/);
    await expect(page.getByText("Your password has been changed.")).toBeVisible();

    await memberSignIn(page, member.email, member.password);
    await expect(page.getByText("That email address and password do not match.")).toBeVisible();
    await memberSignIn(page, member.email, newPassword);
    await expect(page).toHaveURL(/\/(app|onboarding)/);
  });
});
