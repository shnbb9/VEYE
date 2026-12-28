"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Chip, Icon } from "@/components/admin/admin-chrome";
import { Drawer } from "@/components/admin/drawer";
import { clearMemberLimit, costWords, dayWords, dollars, getMemberUsage, plural, setMemberLimit, type MemberUse, type MemberUsePage, type UsagePeriod } from "@/lib/ai-usage-api";
import { wholeNumber } from "./limits-card";

/* Who used it, the most expensive first. Amounts only, so it does not depend on
   health sharing, and nothing that does is shown here. A slower earlier answer
   never replaces a newer one. */
export function UsageByMember({ period, everyone }: { period: UsagePeriod; everyone: number | null }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<MemberUsePage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [again, setAgain] = useState(0);
  const [open, setOpen] = useState<MemberUse | null>(null);
  const [saved, setSaved] = useState("");

  useEffect(() => { setPage(1); }, [period]);
  useEffect(() => {
    let live = true;
    setLoading(true); setError("");
    const timer = setTimeout(() => {
      getMemberUsage(period, q, page)
        .then((next) => { if (live) setData(next); })
        .catch((reason) => { if (live) { setData(null); setError(reason instanceof Error ? reason.message : "The members could not be loaded."); } })
        .finally(() => { if (live) setLoading(false); });
    }, q ? 200 : 0);
    return () => { live = false; clearTimeout(timer); };
  }, [period, q, page, again]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const limit = (row: MemberUse) => {
    const own = row.messages_a_day === null ? "No limit" : `${row.messages_a_day.toLocaleString("en-US")} a day`;
    return row.own_limit ? `${own}, their own` : everyone === null ? "No limit" : `${everyone.toLocaleString("en-US")} a day`;
  };

  return (
    <div className="card" data-testid="usage-by-member">
      <div className="card__head"><div><h2 className="card__title">By member</h2><p className="t-support">Who used Sprout how much, the most expensive first. Only the amount is counted, never what was said.</p></div></div>
      <div className="findbar">
        <div className="search" style={{ flex: "1 1 260px", maxWidth: 360, position: "relative" }}>
          <span className="search__icon"><Icon name="search" size={18} /></span>
          <label className="sr-only" htmlFor="usageSearch">Search members</label>
          <input className="search__input" id="usageSearch" type="search" maxLength={120} placeholder="Search by name or email" value={q} onChange={(event) => { setQ(event.target.value); setPage(1); }} />
        </div>
      </div>
      {saved && <p className="t-support" role="status" style={{ padding: "0 var(--s-6)" }}>{saved}</p>}
      {error && <div className="card__body"><p className="errorbar" role="alert">{error} <button className="btn btn--ghost btn--sm" type="button" onClick={() => setAgain((n) => n + 1)}>Try again</button></p></div>}
      {!data && !error && <p className="loading-row" role="status">Loading the members…</p>}
      {data && data.rows.length === 0 && <p className="empty-row">{q.trim() ? "No member matches that search." : "No member has used Sprout in this time."}</p>}
      {data && data.rows.length > 0 && (
        <div className="table-wrap" aria-busy={loading} style={{ opacity: loading ? 0.55 : 1, transition: "opacity .15s ease" }}>
          <table className="table table--stack">
            <caption className="sr-only">AI usage by member, {data.rows.length} of {data.total} shown</caption>
            <thead><tr><th scope="col">Member</th><th scope="col">Answers</th><th scope="col" aria-sort="descending">Cost</th><th scope="col">Share of the total</th><th scope="col">Last used</th><th scope="col">Messages</th><th scope="col"><span className="sr-only">Change</span></th></tr></thead>
            <tbody>
              {data.rows.map((row) => (
                <tr key={row.member_id} data-member={row.member_id}>
                  <td data-label="Member"><div><div className="cell-primary"><Link href={`/admin/members/${row.member_id}`}>{row.name}</Link> {row.archived && <Chip label="Archived" tone="archived" />}</div><div className="cell-sub">{row.email}</div></div></td>
                  <td className="t-num" data-label="Answers">{row.answers.toLocaleString("en-US")}</td>
                  <td className="t-num" data-label="Cost">{costWords(row)}</td>
                  <td className="t-num" data-label="Share">{share(row.share)}</td>
                  <td data-label="Last used">{row.last_used ? dayWords(row.last_used) : "Not in this time"}</td>
                  <td data-label="Messages">{limit(row)}</td>
                  <td data-label="Action" style={{ textAlign: "right" }}><button className="btn btn--secondary btn--sm" type="button" onClick={() => { setSaved(""); setOpen(row); }}>Set limit<span className="sr-only"> for {row.name}</span></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && (data.rows.length > 0 || data.total_usd > 0) && (
        <div className="pager">
          <span className="pager__info">Showing {data.rows.length} of {plural(data.total, "member")}</span>
          {data.rest_usd > 0 && <span className="t-support" data-testid="usage-rest">Another {dollars(data.rest_usd)} is no one member&rsquo;s: tips for everyone, the team&rsquo;s own tests and documents, and members who have since been deleted.</span>}
          {pages > 1 && (
            <span className="row gap-2">
              <button className="btn btn--ghost btn--sm" type="button" disabled={data.page <= 1} onClick={() => setPage(data.page - 1)}>Previous</button>
              <span className="t-support">Page {data.page} of {pages}</span>
              <button className="btn btn--ghost btn--sm" type="button" disabled={data.page >= pages} onClick={() => setPage(data.page + 1)}>Next</button>
            </span>
          )}
        </div>
      )}
      {open && <MemberLimit member={open} everyone={everyone} onClose={() => setOpen(null)}
                            onSaved={(words) => { setOpen(null); setSaved(words); setAgain((n) => n + 1); }} />}
    </div>
  );
}

function share(value: number | null): string {
  if (value === null) return "—";
  return value > 0 && value < 0.005 ? "under 1%" : `${Math.round(value * 100)}%`;
}

type Choice = "everyone" | "none" | "number";

function MemberLimit({ member, everyone, onClose, onSaved }: { member: MemberUse; everyone: number | null; onClose: () => void; onSaved: (words: string) => void }) {
  const [choice, setChoice] = useState<Choice>(!member.own_limit ? "everyone" : member.messages_a_day === null ? "none" : "number");
  const [typed, setTyped] = useState(member.messages_a_day === null ? "" : String(member.messages_a_day));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    const messages = wholeNumber(typed);
    if (choice === "number" && typeof messages !== "number") { setError("Type a whole number from 1 to 10,000."); return; }
    setBusy(true); setError("");
    try {
      if (choice === "everyone") await clearMemberLimit(member.member_id);
      else await setMemberLimit(member.member_id, choice === "none" ? null : (messages as number));
      onSaved(choice === "everyone" ? `${member.name} has the same limit as everyone.` : choice === "none" ? `${member.name} has no limit on messages.` : `${member.name} may have ${plural(messages as number, "message")} answered a day.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The limit could not be saved.");
      setBusy(false);
    }
  }

  const option = (key: Choice, label: string) => (
    <label className="check"><input type="radio" name="memberLimit" checked={choice === key} onChange={() => { setChoice(key); setError(""); }} /><span className="check__text">{label}</span></label>
  );
  return (
    <Drawer eyebrow="Messages a day" title={member.name} desc="How many messages Sprout answers for this member in one day." onClose={onClose}
            foot={<><button className="btn btn--ghost" type="button" onClick={onClose}>Cancel</button><button className="btn btn--primary" type="button" disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save"}</button></>}>
      <form className="stack gap-4" id="memberLimitForm" method="post" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <fieldset className="stack gap-3" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="sr-only">Limit for {member.name}</legend>
          {option("everyone", `The same as everyone (${everyone === null ? "no limit" : `${everyone.toLocaleString("en-US")} a day`})`)}
          {option("none", "No limit for this member")}
          {option("number", "Their own number")}
        </fieldset>
        {choice === "number" && (
          <div className="field" style={{ maxWidth: 200 }}>
            <label htmlFor="memberLimitNumber">Messages a day</label>
            <input className="input" id="memberLimitNumber" inputMode="numeric" autoComplete="off" value={typed} aria-invalid={Boolean(error)} aria-describedby={error ? "memberLimitError" : undefined} onChange={(event) => setTyped(event.target.value)} />
          </div>
        )}
        {error && <p className="errorbar" role="alert" id="memberLimitError">{error}</p>}
        <p className="t-support">Somebody who may not be safe is always answered, whatever the limit says.</p>
      </form>
    </Drawer>
  );
}
