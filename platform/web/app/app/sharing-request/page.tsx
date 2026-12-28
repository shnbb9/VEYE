"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useToast } from "@/components/member/member-chrome";
import { SharingTermsFacts } from "@/components/member/permission-terms";
import { resendVerification } from "@/lib/auth-api";
import {
  declineHealthPermission, getHealthPermission, getSharingRequest, grantHealthPermission,
  type HealthPermission, type SharingTerms,
} from "@/lib/member-api";

/* The consent screen (architecture V2 §4.4). Reached from the emailed
   "Review sharing request" button — which only identified the request — or
   from Settings. Everything the member is agreeing to is on this page before
   either button: who asks, what is shared, with whom, why, for how long, what
   is not covered, what declining means and how to withdraw. The two choices
   carry equal weight; nothing is pre-selected. Deciding needs a verified
   address, and the decision is sent with the exact terms version shown here,
   so it can never be credited to words the member did not read. */

export default function SharingRequestPage() {
  return <Suspense fallback={null}><SharingRequest /></Suspense>;
}

function SharingRequest() {
  const params = useSearchParams();
  const router = useRouter();
  const toast = useToast();
  const ref = params.get("request");
  const [permission, setPermission] = useState<HealthPermission | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState<"allow" | "deny" | "verify" | null>(null);
  const [note, setNote] = useState("");

  const [mine, setMine] = useState<HealthPermission | null>(null);

  useEffect(() => {
    (ref ? getSharingRequest(ref) : getHealthPermission())
      .then(setPermission)
      .catch((reason) => {
        setProblem(reason instanceof Error ? reason.message : "This request could not be opened.");
        // A link that is no longer open (usually one already answered) still
        // shows the member where their own choice stands. Nothing of the
        // request behind the link is read: only their own permission.
        if (ref) getHealthPermission().then(setMine).catch(() => undefined);
      });
  }, [ref]);

  async function decide(allow: boolean, terms: SharingTerms) {
    setBusy(allow ? "allow" : "deny"); setNote("");
    try {
      const outcome = await (allow ? grantHealthPermission : declineHealthPermission)({ terms, requestRef: ref });
      setPermission(outcome);
      toast.flash(allow ? "Sharing is on" : "Your results stay private");
    } catch (reason) {
      setNote(reason instanceof Error ? reason.message : "Your choice could not be saved.");
      // The terms may have changed under the member: show the current ones.
      if (reason instanceof Error && /terms changed/i.test(reason.message)) {
        getHealthPermission().then(setPermission).catch(() => undefined);
      }
    } finally { setBusy(null); }
  }

  async function verify() {
    setBusy("verify");
    try {
      const delivery = await resendVerification();
      setNote(delivery.status === "sent" ? "We sent a new verification link to your inbox." : `The link could not be sent: ${delivery.detail ?? "mail unavailable"}.`);
    } catch (reason) {
      setNote(reason instanceof Error ? reason.message : "The link could not be sent.");
    } finally { setBusy(null); }
  }

  const terms = permission?.terms ?? null;
  const decided = permission && ["granted", "declined"].includes(permission.state) && !ref;
  const answered = permission && ref && permission.state !== "requested";
  const asking = permission?.open_request ?? null;
  // Sharing already, under words that have been changed since.
  const again = permission?.asked_again === true && permission.email_verified !== false;

  return (
    <div className="consent-page">
      <header className="settings-hero fade-in">
        <div>
          <span className="settings-eyebrow">Your health records</span>
          <h1 className="fd-title">{asking ? "A request to share your health information" : "Sharing your health information"}</h1>
          <p>Nothing is shared unless you allow it, and you can change your mind at any time.</p>
        </div>
      </header>

      {problem && (
        <section className="settings-card consent consent--closed fade-in" data-testid="sharing-request-problem">
          <h2 className="consent__title">This link is no longer open</h2>
          <p className="settings-help" role="alert">{problem} If you have already answered it, nothing has changed: your choice stands until you change it.</p>
          {mine && (
            <p className="consent__status" data-testid="sharing-request-mine">
              <span className={`consent__dot${mine.shares_health_data ? " is-on" : ""}`} aria-hidden="true" />
              Your choice today: <strong>{mine.state_label}</strong>
            </p>
          )}
          <div className="consent__links">
            <Link className="settings-save" href="/app/settings?section=privacy">Go to your privacy settings</Link>
            <Link className="settings-outline" href="/app">Back to your dashboard</Link>
          </div>
        </section>
      )}

      {permission && terms && (
        <section className="settings-card consent fade-in d1" data-testid="sharing-request" aria-labelledby="consentWho">
          <div className="consent__ask">
            <span className="consent__ask-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6l7-3z" /><path d="M9 12l2 2 4-4" /></svg>
            </span>
            <div>
              <h2 id="consentWho" className="consent__title" data-testid="sharing-request-who">
                {asking
                  ? asking.automatic
                    ? `Veye asked when you verified your email${asking.requested_at ? ` on ${longDay(asking.requested_at)}` : ""}`
                    : `The Veye team asked${asking.requested_at ? ` on ${longDay(asking.requested_at)}` : ""}`
                  : "Your choice about sharing with the Veye team"}
              </h2>
              {/* Generated by the API from a validated tree; every text node escaped. */}
              <div className="consent__rich" dangerouslySetInnerHTML={{ __html: terms.summary_html }} />
            </div>
          </div>

          <SharingTermsFacts terms={terms} />

          <details className="consent__details">
            <summary>Read the full terms</summary>
            <div className="consent__rich" dangerouslySetInnerHTML={{ __html: terms.details_html }} />
          </details>

          <div className="consent__decide">
            {again ? (
              <>
                <h3 className="consent__heading">These words have changed</h3>
                <p className="settings-help" data-testid="sharing-request-again">
                  You are sharing with the Veye team under the words you read before, and that stands until you decide otherwise.
                  Please read the new ones above.
                </p>
                <div className="consent__choices" role="group" aria-label="Your choice">
                  <button className="consent__choice" type="button" disabled={busy !== null} onClick={() => void decide(true, terms)} data-testid="sharing-agree-updated">
                    {busy === "allow" ? "Saving…" : "Agree to the new words"}
                  </button>
                  <button className="consent__choice" type="button" disabled={busy !== null} onClick={() => router.push("/app/settings?section=privacy")} data-testid="sharing-change-instead">Change my choice in Settings</button>
                </div>
              </>
            ) : decided || answered ? (
              <p className="consent__status" role="status" data-testid="sharing-request-decided">
                <span className={`consent__dot${permission.shares_health_data ? " is-on" : ""}`} aria-hidden="true" />
                <span><strong>{permission.state_label}.</strong> {permission.shares_health_data
                  ? "The Veye team can open your saved results while they are helping you. You can stop at any time."
                  : "Nobody at Veye can open your saved results."}{" "}
                <Link href="/app/settings?section=privacy">Change this in Settings</Link>.</span>
              </p>
            ) : permission.email_verified === false ? (
              <div className="settings-note settings-note--error" role="status" data-testid="sharing-request-verify">
                <p className="settings-help">Verify your email address before you decide, so we know this choice is yours.</p>
                <button className="settings-outline" type="button" disabled={busy !== null} onClick={() => void verify()}>
                  {busy === "verify" ? "Sending…" : "Send me a verification link"}
                </button>
              </div>
            ) : (
              <>
                <h3 className="consent__heading">Your choice</h3>
                <div className="consent__choices" role="group" aria-label="Your choice">
                  <button className="consent__choice" type="button" disabled={busy !== null} onClick={() => void decide(true, terms)} data-testid="sharing-allow">
                    {busy === "allow" ? "Saving…" : "Allow sharing with the Veye team"}
                  </button>
                  <button className="consent__choice" type="button" disabled={busy !== null} onClick={() => void decide(false, terms)} data-testid="sharing-deny">
                    {busy === "deny" ? "Saving…" : "Don't allow sharing"}
                  </button>
                </div>
              </>
            )}
            {note && <p className="settings-help settings-note settings-note--error" role="alert" data-testid="sharing-request-note">{note}</p>}
          </div>

          <div className="consent__foot">
            <p className="consent__meta" data-testid="sharing-request-version">
              Terms version {terms.version === 0 ? "1 (initial)" : terms.version}{terms.published_at ? `, published ${longDay(terms.published_at)}` : ""}. See also our <Link href="/privacy">Privacy Policy</Link>.
            </p>
            <button className="settings-link" type="button" onClick={() => router.push("/app/settings?section=privacy")}>Back to Settings</button>
          </div>
        </section>
      )}
      {!permission && !problem && <section className="settings-card consent"><p className="settings-help">Loading…</p></section>}
    </div>
  );
}

/** "December 24, 2026": a date a person reads, not a form field. */
function longDay(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
}
