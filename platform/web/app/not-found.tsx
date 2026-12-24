import type { Metadata } from "next";
import Link from "next/link";
import { AuthFrame } from "@/components/auth/auth-frame";

export const metadata: Metadata = { title: "Page not found — Veye" };

/* Any address Veye does not have. Drawn in the sign-in screens' frame (photo
   panel, logo, cream panel) so it is plainly Veye's, with the two ways on. */
export default function NotFound() {
  return (
    <AuthFrame photo="login">
      <div className="auth__form" data-testid="not-found">
        <h1 className="auth__title">Page not found</h1>
        <p className="auth__subtitle">We could not find that page.</p>
        <p className="auth__status">The link may be old, or the address may have a typo.</p>
        <Link className="btn btn--primary btn--mt" href="/app">Go to your dashboard</Link>
        <p className="auth__links"><Link href="/">Veye home page</Link> &middot; <Link href="/help">Help &amp; FAQs</Link></p>
      </div>
    </AuthFrame>
  );
}
