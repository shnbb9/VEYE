"use client";

import Link from "next/link";
import { useEffect } from "react";

/* A member screen that failed while drawing. The member chrome (strip,
   sidebar, menu) stays: this replaces only the page, in the development-card
   language the member app already uses, with a way to try again and a way
   home. Nothing technical is shown; the error goes to the console. */
export default function MemberError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  return (
    <>
      <h1 className="fd-title">Something went wrong</h1>
      <div className="mind-card" role="alert" data-testid="member-error">
        <h2>This page did not load</h2>
        <p>Nothing you saved has been lost. Please try again, or go back to your dashboard.</p>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, justifyContent: "center", marginTop: 18 }}>
          <button className="btn-primary" type="button" onClick={() => retry()}>Try again</button>
          <Link className="btn-ghost" href="/app">Back to Dashboard</Link>
        </div>
      </div>
    </>
  );
}
