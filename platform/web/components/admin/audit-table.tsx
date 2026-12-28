"use client";

import { useEffect, useState } from "react";
import { fmtDate } from "@/components/admin/admin-chrome";
import { getAudit, type AuditArea, type AuditPage as AuditPageData } from "@/lib/admin-api";

/* The console's record, one page of 100 at a time, newest first. Shown whole
   (or by area) under Settings -> Audit log, and Sprout's part on its own under
   Companion -> Advanced -> Companion audit (owner, 26 Dec 2026). */

const PAGE_SIZE = 100;

export const AUDIT_AREAS: { key: AuditArea; label: string }[] = [
  { key: "all", label: "Everything" },
  { key: "members", label: "Members and their data" },
  { key: "requests", label: "Requests" },
  { key: "content", label: "Content and Care" },
  { key: "companion", label: "Sprout and AI" },
  { key: "settings", label: "Settings" },
  { key: "administrators", label: "Administrators" },
];

export function AuditTable({ area }: { area: AuditArea }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<AuditPageData | null>(null);
  const [error, setError] = useState("");

  useEffect(() => { setPage(1); }, [area]);
  useEffect(() => {
    let live = true;
    setData(null); setError("");
    getAudit(page, PAGE_SIZE, area)
      .then((next) => { if (live) setData(next); })
      .catch((reason) => { if (live) setError(reason instanceof Error ? reason.message : "The audit log could not be loaded."); });
    return () => { live = false; };
  }, [page, area]);

  const rows = data?.rows ?? null;
  // The first row of this window counted from the start of the whole log, so
  // the caption reads as a position in the record rather than a page number.
  const from = data && data.total > 0 ? (data.page - 1) * data.page_size + 1 : 0;
  const to = data ? from + data.rows.length - 1 : 0;
  const hasMore = data ? data.page * data.page_size < data.total : false;

  return (
    <>
      {error && <p className="errorbar">{error}</p>}
      <div className="card">
        <div className="card__body card__body--flush">
          {rows === null && !error && <p className="loading-row">Loading…</p>}
          {rows && rows.length === 0 && page === 1 && <p className="empty-row">No administrator actions recorded yet.</p>}
          {rows && rows.length > 0 && (
            <div className="table-wrap">
              <table className="table table--compact table--stack">
                <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id}>
                      <td className="t-nowrap" data-label="When">{fmtDate(row.created_at)}</td>
                      <td className="t-nowrap" data-label="Who">{row.actor_name}</td>
                      <td data-label="What">{row.action}</td>
                      <td className="mono" data-label="Entity">{row.entity_type}{row.entity_id ? ` ${row.entity_id.slice(0, 8)}…` : ""}</td>
                      <td className="t-support" data-label="Details">{Object.entries(row.details).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : String(value ?? "—")}`).join(" · ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data && data.total > 0 && (
            <div className="pager">
              <span className="pager__info" data-testid="audit-range">
                {data.total <= data.page_size
                  ? `All ${data.total} entries`
                  : `Entries ${from}–${to} of ${data.total}, newest first`}
              </span>
              {data.total > data.page_size && (
                <span className="row gap-2">
                  <button className="btn btn--secondary btn--sm" type="button" data-testid="audit-newer"
                          disabled={data.page <= 1} onClick={() => setPage((c) => c - 1)} title="Previous page: newer entries">Newer</button>
                  <button className="btn btn--secondary btn--sm" type="button" data-testid="audit-older"
                          disabled={!hasMore} onClick={() => setPage((c) => c + 1)} title="Next page: older entries">Older</button>
                </span>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
