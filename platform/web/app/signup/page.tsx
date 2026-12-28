"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { AuthFrame, FormError, PasswordField } from "@/components/auth/auth-frame";
import { useHumanCheck } from "@/components/use-human-check";
import { usePublishedSignupWords } from "@/components/auth/signup-words";
import { resendVerification, signUp } from "@/lib/auth-api";
import { PENDING_ANSWERS_KEY, PREFILL_EMAIL_KEY } from "@/lib/auth-keys";
import type { Answers } from "@/lib/health-number";
import { forgetSavedResultTokens, heldSavedResultToken } from "@/lib/prospects-api";

/* Approved sign-up (build/signup.html). The email typed at the onboarding
   result gate is pre-filled from sessionStorage and the assessment answers are
   attached to the new account so the API stores the Health Number.

   Signing up does not sign anybody in (owner, 24 Dec 2026): a member proves
   their address first. The API answers every address the same way, new or
   already registered, so this screen says the same thing to everyone: check
   your email, open the link, then sign in. */

export default function SignUpPage() {
  const published = usePublishedSignupWords();
  const [form, setForm] = useState({ first_name: "", last_name: "", email: "", phone: "", postal_code: "", password: "", confirm: "", remember: true });
  const [answers, setAnswers] = useState<Answers | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [heldToken, setHeldToken] = useState<string | null>(null);
  const human = useHumanCheck();
  // Set once the API has accepted the sign-up: the address the link went to,
  // and whether a saved result is waiting on that address being proven.
  const [sent, setSent] = useState<{ email: string; savedPending: boolean } | null>(null);

  useEffect(() => {
    try {
      const prefill = sessionStorage.getItem(PREFILL_EMAIL_KEY);
      if (prefill) setForm((current) => ({ ...current, email: current.email || prefill }));
      const pending = sessionStorage.getItem(PENDING_ANSWERS_KEY);
      if (pending) setAnswers(JSON.parse(pending) as Answers);
    } catch { /* storage unavailable */ }
    setHeldToken(heldSavedResultToken()?.token ?? null);
  }, []);

  const set = (key: keyof typeof form) => (value: string | boolean) => setForm((current) => ({ ...current, [key]: value }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!form.first_name.trim() || !form.last_name.trim()) { setError("Enter your first and last name."); return; }
    if (!/^[^\s@]+@[^\s@]+\.[A-Za-z]{2,}$/.test(form.email.trim())) { setError("Please enter a valid email address."); return; }
    if (form.password.length < 12) { setError("Choose a password of at least 12 characters."); return; }
    if (form.password !== form.confirm) { setError("The two passwords do not match."); return; }
    setBusy(true);
    try {
      const email = form.email.trim();
      const result = await human.send((headers) => signUp({
        first_name: form.first_name.trim(), last_name: form.last_name.trim(), email, password: form.password,
        confirm_password: form.confirm, phone: form.phone.trim(), postal_code: form.postal_code.trim(), remember: form.remember,
        answers: answers ?? undefined, prospectClaimToken: heldToken ?? undefined,
      }, headers));
      try { sessionStorage.removeItem(PREFILL_EMAIL_KEY); sessionStorage.removeItem(PENDING_ANSWERS_KEY); } catch { /* ignore */ }
      // An older API said outright that the saved result now waits on the
      // address; then the tab no longer needs to hold the capability.
      if (result?.prospect_link === "pending_verification") forgetSavedResultTokens();
      setSent({ email, savedPending: Boolean(heldToken) || result?.prospect_link === "pending_verification" });
      window.scrollTo(0, 0);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Your account could not be created right now.");
    } finally { setBusy(false); }
  }

  if (sent) return <CheckYourEmail email={sent.email} savedPending={sent.savedPending} />;

  return (
    <AuthFrame photo="signup">
      {/* method="post": an unhydrated submit of a method-less form is a GET,
          which put the chosen password in the URL. */}
      <form className="auth__form" method="post" onSubmit={submit} noValidate>
        <h1 className="auth__title">Get Started</h1>
        <p className="auth__subtitle">Welcome to a healthier you!</p>
        {/* No notice here: the approved Sign-up page carries the assessment
            over silently (owner decision, 14 Nov 2026). It is still saved. */}

        <div className="auth__fields auth__fields--tight">
          <div className="field"><input className="field__input" type="text" placeholder="Enter your first name" autoComplete="given-name" aria-label="First name" value={form.first_name} onChange={(e) => set("first_name")(e.target.value)} /></div>
          <div className="field"><input className="field__input" type="text" placeholder="Enter your last name" autoComplete="family-name" aria-label="Last name" value={form.last_name} onChange={(e) => set("last_name")(e.target.value)} /></div>
          <div className="field"><input className="field__input" type="email" placeholder="Enter your email" autoComplete="email" aria-label="Email" value={form.email} onChange={(e) => set("email")(e.target.value)} /></div>
          <div className="field"><input className="field__input" type="tel" placeholder="Phone number (optional)" autoComplete="tel" aria-label="Phone number (optional)" value={form.phone} onChange={(e) => set("phone")(e.target.value)} /></div>
          <div className="field"><input className="field__input" type="text" inputMode="numeric" placeholder="ZIP code (optional)" autoComplete="postal-code" aria-label="ZIP code (optional)" value={form.postal_code} onChange={(e) => set("postal_code")(e.target.value)} /></div>
          <PasswordField name="password" value={form.password} onChange={set("password") as (v: string) => void} placeholder="Enter your password" autoComplete="new-password" />
          <PasswordField name="confirm" value={form.confirm} onChange={set("confirm") as (v: string) => void} placeholder="Confirm your password" autoComplete="new-password" />
        </div>

        <div className="auth__row">
          <label className="check">
            <input type="checkbox" checked={form.remember} onChange={(e) => set("remember")(e.target.checked)} />
            <span className="check__box" />
            Remember me
          </label>
        </div>

        <p className="legal legal--terms">By signing in to Veye, you&rsquo;re agreeing to our <Link href="/terms">Terms and Conditions</Link>, and <Link href="/privacy">Privacy Policy</Link>.</p>
        <div ref={human.box} className="human-check" hidden />
        <FormError message={error} />

        <button type="submit" className="btn btn--primary btn--mt" disabled={busy}>{busy ? "Creating your account…" : "Sign Up"}</button>

        {/* The prototype's small print word for word (build/signup.html; owner
            decision, 14 Nov 2026). "Bank-level security" and "not shared with
            third parties" are listed for counsel in RELEASE_READINESS. Said
            until others are published from Settings -> Safety and permission
            words; the API made that HTML, with every word escaped. */}
        {published ? <div className="legal legal--privacy" data-testid="signup-privacy" dangerouslySetInnerHTML={{ __html: published }} />
          : <p className="legal legal--privacy" data-testid="signup-privacy">We take your privacy very seriously. Your data is completely confidential and encrypted with bank-level security. We do not share your data with third parties and we do not send spam.</p>}
      </form>
    </AuthFrame>
  );
}

/** After sign-up: the same words for a new address and one Veye already
 *  knows, so the screen never says which addresses have accounts. */
function CheckYourEmail({ email, savedPending }: { email: string; savedPending: boolean }) {
  const [resend, setResend] = useState<{ state: "idle" | "sending" | "sent" | "failed"; message?: string }>({ state: "idle" });

  const human = useHumanCheck();

  async function again() {
    setResend({ state: "sending" });
    try {
      await human.send((headers) => resendVerification(email, headers));
      setResend({ state: "sent" });
    } catch (reason) {
      setResend({ state: "failed", message: reason instanceof Error ? reason.message : "The link could not be sent just now. Please try again in a little while." });
    }
  }

  return (
    <AuthFrame photo="signup">
      <div className="auth__form" data-testid="signup-check-email">
        <h1 className="auth__title">Check your email</h1>
        <p className="auth__subtitle">Welcome to a healthier you!</p>
        <p className="auth__status">We&rsquo;ve sent a link to <b>{email}</b>. Open it to verify your email, then sign in.</p>
        {savedPending && (
          <p className="auth__notice" data-testid="signup-saved-pending">
            Your saved result will be added to your account as soon as you verify your email address.
          </p>
        )}
        {resend.state !== "sent" && <div ref={human.box} className="human-check" hidden />}
        {resend.state === "sent"
          ? <p className="auth__notice" role="status" data-testid="signup-resent">Sent — check your inbox.</p>
          : <button type="button" className="btn btn--primary btn--mt" disabled={resend.state === "sending"} onClick={() => void again()} data-testid="signup-resend">
              {resend.state === "sending" ? "Sending…" : "Send it again"}
            </button>}
        {resend.state === "failed" && <FormError message={resend.message ?? ""} />}
        <p className="auth__links"><Link href="/login">Sign in</Link></p>
      </div>
    </AuthFrame>
  );
}
