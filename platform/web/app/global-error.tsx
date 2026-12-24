"use client";

import { useEffect } from "react";
import { AuthFrame } from "@/components/auth/auth-frame";

/* The last resort: the root layout itself failed, so this draws its own
   document. It brings the sign-in screens' frame and stylesheets with it
   (global CSS does not reach here), says so calmly and offers a retry. */
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  return (
    <html lang="en">
      <body>
        <title>Something went wrong — Veye</title>
        <AuthFrame photo="login">
          <div className="auth__form" role="alert" data-testid="global-error">
            <h1 className="auth__title">Something went wrong</h1>
            <p className="auth__subtitle">Veye could not show this page.</p>
            <p className="auth__status">Nothing you saved has been lost. Please try again in a moment.</p>
            <button className="btn btn--primary btn--mt" type="button" onClick={() => retry()}>Try again</button>
            {/* A plain link: the router may be what failed. */}
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <p className="auth__links"><a href="/">Veye home page</a></p>
          </div>
        </AuthFrame>
      </body>
    </html>
  );
}
