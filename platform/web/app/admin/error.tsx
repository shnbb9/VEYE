"use client";

import Link from "next/link";
import { useEffect } from "react";
import { Icon, PageHead } from "@/components/admin/admin-chrome";

/* A console screen that failed while drawing. The console chrome stays; this
   replaces only the page, in the console's own empty-state card, with a retry
   and a way back to the console home. */
export default function AdminError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  return (
    <div className="page">
      <PageHead title="This page could not be shown" crumbs={[{ label: "Home", href: "/admin" }, { label: "Error" }]} />
      <div className="card">
        <div className="card__body">
          <div className="state" role="alert" data-testid="admin-error">
            <span className="state__icon"><Icon name="info" /></span>
            <div className="state__title">Something went wrong on this screen</div>
            <p className="state__msg">Nothing was changed. Try again, or go back to the console home.</p>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 10, justifyContent: "center" }}>
              <button className="btn btn--primary" type="button" onClick={() => retry()}>Try again</button>
              <Link className="btn btn--secondary" href="/admin">Console home</Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
