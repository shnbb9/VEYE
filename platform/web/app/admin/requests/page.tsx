"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Chip, EmptyState, Icon, PageHead, fmtDate } from "@/components/admin/admin-chrome";
import { ask } from "@/components/confirm-dialog";
import { useSession } from "@/components/session";
import { SubmissionKey } from "@/lib/api";
import { clearDraft, draftKey, useDraft } from "@/lib/drafts";
import { PRIORITY_OPTIONS, PriorityChip, PrioritySelect } from "@/components/admin/member-cells";
import {
  REQUEST_KIND_LABELS,
  getRequest,
  listRequests,
  replyToRequest,
  setRequestPriority,
  setRequestStatus,
  type ConsoleRequest,
  type Priority,
  type RequestKind,
  type RequestStatus,
  type RequestsPage,
  type RequestsView,
  type TeamNotice,
} from "@/lib/admin-console-api";

/* Requests & Inbox (admin prototype screens/requests.js): one simple place for
   Contact Us messages, Help questions and Join Beta submissions — a list with
   Open / All / Resolved, the selected request on the right, and three plain
   status moves. Every row is a real submission from the public site or the
   member application. Answering is done here too: the reply is emailed to the
   address on the request and kept against it, so the next person to open it
   can see what was already said. */

const VIEWS: { key: RequestsView; label: string }[] = [{ key: "open", label: "Open" }, { key: "awaiting_reply", label: "Awaiting a reply" }, { key: "all", label: "All" }, { key: "resolved", label: "Resolved" }];
const KINDS = Object.keys(REQUEST_KIND_LABELS) as RequestKind[];
const STATUS_TONE: Record<RequestStatus, string> = { new: "attention", in_progress: "info", resolved: "live" };

/* The email that told the team this request arrived, at the support address in
   Settings. Said as it happened: one that has not left is not reported as sent. */
function teamNotice(notice: TeamNotice): string {
  const detail = notice.detail ? `: ${notice.detail}` : "";
  switch (notice.status) {
    case "sent": return `Sent to ${notice.to_email} on ${fmtDate(notice.sent_at)}. The email says a request arrived, not what is in it.`;
    case "queued": case "sending": return `Being sent to ${notice.to_email}.`;
    case "retry": return `Not delivered to ${notice.to_email} yet${detail}. It is tried again automatically.`;
    case "failed": return `Not delivered to ${notice.to_email}${detail}. It will not be tried again.`;
    default: return `Not sent to ${notice.to_email}.`;
  }
}

export default function RequestsPage() {
  return <Suspense fallback={null}><Requests /></Suspense>;
}

function Requests() {
  const search = useSearchParams();
  const initial = search.get("id");
  const [view, setView] = useState<RequestsView>(() => VIEWS.find((v) => v.key === search.get("view"))?.key ?? "open");
  const [kind, setKind] = useState<RequestKind | "">("");
  const [source, setSource] = useState<"member" | "public" | "">("");
  const [priority, setPriority] = useState<Priority | "unassigned" | "">("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState<RequestsPage | null>(null);
  const [pageNo, setPageNo] = useState(1);
  const [selected, setSelected] = useState<string | null>(initial);
  const [note, setNote] = useState("");
  const [reply, setReply] = useState("");
  const [sent, setSent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const adminId = useSession().admin?.id;
  // One key per reply: sent again after no answer arrived, the same words to
  // the same request carry the same key, so the person gets one email.
  const replyKey = useRef(new SubmissionKey("reply"));

  const turn = useRef(0);
  const wanted = useRef(initial);
  const load = useCallback(() => {
    const mine = ++turn.current;
    listRequests({ view, kind, source, priority, q, page: pageNo, page_size: 25 })
      .then(async (data) => {
        // A link to one request opens it even when it is not on this page.
        const id = wanted.current;
        if (id && !data.rows.some((r) => r.id === id)) {
          const row = await getRequest(id).catch(() => null);
          if (row) data = { ...data, rows: [row, ...data.rows] };
        }
        if (mine !== turn.current) return;   // a newer search has been asked since
        wanted.current = null;
        setPage(data);
        setSelected((current) => (current && data.rows.some((r) => r.id === current) ? current : data.rows[0]?.id ?? null));
      })
      .catch((reason) => { if (mine === turn.current) setError(reason instanceof Error ? reason.message : "Requests could not be loaded."); });
  }, [view, kind, source, priority, q, pageNo]);
  useEffect(() => { load(); }, [load]);

  const item = page?.rows.find((r) => r.id === selected) ?? null;
  const noteChanged = item !== null && note.trim() !== (item.resolution_note ?? "").trim() && note.trim() !== "";
  useEffect(() => { setNote(item?.resolution_note ?? ""); }, [item?.id, item?.resolution_note]);
  // A half-typed reply belongs to the request it was typed on, not to whatever
  // is selected next: each request keeps its own draft in this tab, which also
  // brings it back after a session that expired mid-sentence and a sign-in.
  const replyDraft = item ? draftKey("admin-reply", adminId, item.id) : null;
  useDraft(replyDraft, reply, (text) => !text.trim(), (saved) => setReply(saved ?? ""));
  useEffect(() => { setSent(""); }, [item?.id]);

  /** Opening another request with an unsent reply asks first; leaving it
   *  discards that reply. */
  async function choose(id: string) {
    if (id === selected) return;
    // An internal note typed and not saved is asked about too (human test, 26 Dec 2026).
    if (noteChanged && !(await ask({
      title: "Discard this note?", text: "The internal note you typed on this request has not been saved.",
      confirm: "Discard note", cancel: "Keep writing", danger: true }))) {
      document.getElementById("rqNote")?.focus();
      return;
    }
    if (item?.email && reply.trim() && !(await ask({
      title: "Discard this reply?", text: `What you wrote to ${item.email} has not been sent.`,
      confirm: "Discard reply", cancel: "Keep writing", danger: true }))) {
      document.getElementById("rqReply")?.focus();
      return;
    }
    clearDraft(replyDraft);
    setReply("");
    setSelected(id);
  }

  /* Keep the request just handled on screen even when the current filter no
     longer includes it, and refresh the counts around it. */
  async function refreshAround(updated: ConsoleRequest) {
    const fresh = await listRequests({ view, kind, source, priority, q, page: pageNo, page_size: 25 });
    const rows = fresh.rows.some((r) => r.id === updated.id)
      ? fresh.rows.map((r) => (r.id === updated.id ? updated : r))
      : [updated, ...fresh.rows];
    setPage({ ...fresh, rows });
    setSelected(updated.id);
  }

  async function move(status: RequestStatus) {
    if (!item) return;
    setBusy(true); setError(""); setSent("");
    try {
      await refreshAround(await setRequestStatus(item.id, status, note));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That change could not be saved.");
    } finally { setBusy(false); }
  }

  async function label(next: Priority | null) {
    if (!item) return;
    setBusy(true); setError(""); setSent("");
    try {
      await refreshAround(await setRequestPriority(item.id, next));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The importance could not be saved.");
    } finally { setBusy(false); }
  }

  async function send() {
    if (!item || reply.trim().length < 2) { setError("Write a reply before sending it."); return; }
    setBusy(true); setError(""); setSent("");
    const body = reply.trim();
    let updated: ConsoleRequest;
    try {
      updated = await replyToRequest(item.id, body, replyKey.current.for(`${item.id}\n${body}`));
      replyKey.current.settle();
    } catch (reason) {
      replyKey.current.settle(reason);
      setError(reason instanceof Error ? reason.message : "That reply could not be sent.");
      setBusy(false);
      return;
    }
    const latest = updated.replies[updated.replies.length - 1];
    setReply("");
    // Say what actually happened. A send that failed must not be reported as
    // a reply that arrived.
    const outcome = latest && latest.delivery_status === "failed"
      ? `That reply could not be delivered to ${latest.to_email}. It is kept below so you can try again.`
      : `Sent to ${latest?.to_email ?? "the address on this request"}.`;
    setSent(outcome);
    // The reply is answered for; the list around it is a separate question.
    // A list that could not be refreshed must not read as a reply that failed.
    try {
      await refreshAround(updated);
    } catch {
      setPage((current) => current ? { ...current, rows: current.rows.map((r) => (r.id === updated.id ? updated : r)) } : current);
      setSent(`${outcome} The list could not be refreshed just now; reload the page to see the latest.`);
    } finally { setBusy(false); }
  }

  const counts = page?.counts;

  return (
    <div className="page">
      <PageHead title="Requests & Inbox" desc="One simple place for Contact Us messages, Help questions and Join Beta submissions."
                crumbs={[{ label: "Home", href: "/admin" }, { label: "Requests & Inbox" }]} />
      {/* With a request open, the error shows once, beside its buttons (request-action-error). */}
      {error && !item && <p className="errorbar">{error}</p>}

      <section className="lead">
        <div><h2>Member requests</h2><p>Start with the newest messages, answer from the request itself, mark what you are handling and resolve when done. Every reply you send is emailed to the person and kept here.</p></div>
        <div className="minirow" style={{ minWidth: 330 }} data-testid="requests-counts">
          <div className="mini"><span className="mini__n">{counts?.new ?? "—"}</span><span className="mini__l">New</span></div>
          <div className="mini"><span className="mini__n">{counts?.in_progress ?? "—"}</span><span className="mini__l">In progress</span></div>
          <div className="mini"><span className="mini__n">{counts?.resolved ?? "—"}</span><span className="mini__l">Resolved</span></div>
        </div>
      </section>

      <div className="review2">
        <div className="card">
          <div className="findbar findbar--stack">
            <div className="modeswitch" role="tablist" aria-label="Which requests">
              {VIEWS.map((v) => (
                <button key={v.key} className="modeswitch__btn" type="button" role="tab" aria-selected={view === v.key} onClick={() => { setView(v.key); setPageNo(1); }}>{v.label}</button>
              ))}
            </div>
            <label className="sr-only" htmlFor="rqKind">Kind</label>
            <select className="select" id="rqKind" value={kind} onChange={(e) => { setKind(e.target.value as RequestKind | ""); setPageNo(1); }}>
              <option value="">All kinds</option>
              {KINDS.map((k) => <option key={k} value={k}>{REQUEST_KIND_LABELS[k]}</option>)}
            </select>
            <label className="sr-only" htmlFor="rqSource">From</label>
            <select className="select" id="rqSource" value={source} onChange={(e) => { setSource(e.target.value as typeof source); setPageNo(1); }}>
              <option value="">From anyone</option><option value="member">From members</option><option value="public">From visitors</option>
            </select>
            <label className="sr-only" htmlFor="rqPriority">Importance</label>
            <select className="select" id="rqPriority" value={priority} onChange={(e) => { setPriority(e.target.value as typeof priority); setPageNo(1); }}>
              <option value="">Any importance</option>
              {PRIORITY_OPTIONS.filter((p) => p.value).map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
              <option value="unassigned">Not set</option>
            </select>
            <div className="search" style={{ flex: "1 1 160px", position: "relative" }}>
              <span className="search__icon"><Icon name="search" size={18} /></span>
              <label className="sr-only" htmlFor="rqSearch">Search requests</label>
              <input className="search__input" id="rqSearch" type="search" maxLength={120} placeholder="Name, email or words" value={q} onChange={(e) => { setQ(e.target.value); setPageNo(1); }} />
            </div>
          </div>
          <div className="flaglist" id="rqList" data-testid="requests-list">
            {!page && !error && <p className="loading-row">Loading…</p>}
            {page && page.rows.length === 0 && <div className="card__body"><EmptyState icon="inbox" title="No requests here" msg="Choose another filter, or wait for the next message." /></div>}
            {page?.rows.map((r) => (
              <button key={r.id} className={`flag${r.id === selected ? " is-active" : ""}`} type="button" data-rq={r.id} onClick={() => void choose(r.id)}>
                <span className="flag__top">
                  <span className="flag__who">{r.name || "Visitor"}</span>
                  {r.status === "new" && <span className="chip chip--attention chip--sm">New</span>}
                  {/* Answering does not move the status, so the row has to say
                      it — otherwise a New request that was already answered
                      looks untouched and gets answered twice. */}
                  {r.reply_state === "replied" && <span className="chip chip--live chip--sm">Answered</span>}
                  {r.reply_state === "failed" && <span className="chip chip--error chip--sm">Reply not delivered</span>}
                  <PriorityChip priority={r.priority} />
                </span>
                <span className="flag__why">{r.subject || r.message.slice(0, 80)}</span>
                <span className="t-support">{r.kind_label} · {fmtDate(r.created_at)}</span>
              </button>
            ))}
          </div>
          {page && page.total > page.page_size && (
            <div className="card__foot" style={{ justifyContent: "space-between" }}>
              <button className="btn btn--ghost btn--sm" type="button" disabled={pageNo <= 1} onClick={() => setPageNo((n) => n - 1)}>Previous</button>
              <span className="t-support">Page {page.page} of {Math.ceil(page.total / page.page_size)}</span>
              <button className="btn btn--ghost btn--sm" type="button" disabled={pageNo >= Math.ceil(page.total / page.page_size)} onClick={() => setPageNo((n) => n + 1)}>Next</button>
            </div>
          )}
        </div>

        <div className="card" id="rqDetail" data-testid="request-detail">
          {!item && <div className="card__body"><EmptyState icon="inbox" title="Nothing selected" msg="Pick a request from the list." /></div>}
          {item && (
            <>
              <div className="card__head">
                <div><h2 className="card__title">{item.subject || item.kind_label}</h2><p className="t-support">{item.name || "Visitor"}{item.email ? ` · ${item.email}` : ""} · {fmtDate(item.created_at)}</p></div>
                <Chip label={item.status_label} tone={STATUS_TONE[item.status]} />
              </div>
              <div className="card__body stack gap-5">
                <PrioritySelect id="rqImportance" value={item.priority} disabled={busy} onChange={(next) => void label(next)} />
                <div><div className="t-eyebrow">Source</div><p>{item.kind_label} · {item.source === "member" ? "signed-in member" : "public website"}{item.page ? ` · ${item.page}` : ""}</p></div>
                {item.team_notice && <div data-testid="request-team-notice"><div className="t-eyebrow">Team email</div><p className="t-support">{teamNotice(item.team_notice)}</p></div>}
                <div><div className="t-eyebrow">Message</div><p style={{ whiteSpace: "pre-wrap" }}>{item.message || <span className="t-support">No message — a Join Beta request carries only the member&rsquo;s identity.</span>}</p></div>
                {item.member_id && <div><div className="t-eyebrow">Member</div><p><Link href={`/admin/members/${item.member_id}`}>Open Member 360</Link></p></div>}
                {(item.handled_by || item.handled_at) && <div><div className="t-eyebrow">Handling</div><p className="t-support">{item.handled_by ?? "—"} · {fmtDate(item.handled_at)}</p></div>}

                {item.replies.length > 0 && (
                  <div data-testid="request-replies">
                    <div className="t-eyebrow">{item.replies.length === 1 ? "Reply sent" : `${item.replies.length} replies sent`}</div>
                    <div className="replies">
                      {item.replies.map((r) => (
                        <div className={`reply${r.delivery_status === "failed" ? " reply--failed" : ""}`} key={r.id} data-reply={r.id}>
                          <div className="reply__meta">
                            {r.sent_by_name} · {fmtDate(r.created_at)} · to {r.to_email}
                            {r.delivery_status === "failed" && <Chip label="Not delivered" tone="error" />}
                          </div>
                          <p className="reply__body">{r.body}</p>
                          {r.delivery_status === "failed" && (
                            <p className="reply__warn">This one never left the server{r.delivery_detail ? `: ${r.delivery_detail}` : ""}. Nobody received it — send it again.</p>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div>
                  <label className="t-eyebrow" htmlFor="rqReply">Reply{item.email ? ` to ${item.email}` : ""}</label>
                  {item.email ? (
                    <>
                      <textarea className="textarea" id="rqReply" rows={4} value={reply} onChange={(e) => { setReply(e.target.value); setSent(""); }}
                                placeholder="Write the answer in your own words. It is sent exactly as typed." data-testid="request-reply" />
                      <p className="t-support" style={{ marginTop: 6 }}>
                        Sent as written, over Veye&rsquo;s wording, and kept on this request. The person is asked to write back to the
                        support address in Settings, not to this message. Sending does not change the status.
                      </p>
                    </>
                  ) : (
                    <p className="t-support">
                      Nobody left an email address on this request, so there is nothing to reply to. Record what you know in the
                      internal note below.
                    </p>
                  )}
                  {sent && <p className="t-support" role="status" data-testid="request-reply-result">{sent}</p>}
                </div>

                <div>
                  <label className="t-eyebrow" htmlFor="rqNote">Internal note</label>
                  <textarea className="textarea" id="rqNote" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Anything the next person needs to know. The member never sees this." data-testid="request-note" />
                </div>
                <div className="notice notice--quiet"><Icon name="info" size={18} /><div>The reply above is emailed to the person; the internal note is not — it stays in the console for whoever opens this request next.</div></div>
              </div>
              {/* Said where the button was pressed, not only at the top of the page (human test, 26 Dec 2026). */}
              {error && <p className="errorbar" role="alert" style={{ margin: "0 16px 8px" }} data-testid="request-action-error">{error}</p>}
              <div className="card__foot">
                {item.email && <button className="btn btn--primary btn--sm" type="button" disabled={busy || reply.trim().length < 2} onClick={() => void send()} data-testid="request-send-reply">{busy ? "Sending…" : "Send reply"}</button>}
                {item.status !== "in_progress" && item.status !== "resolved" && <button className="btn btn--secondary btn--sm" type="button" disabled={busy} onClick={() => move("in_progress")} data-testid="request-progress">Mark in progress</button>}
                {item.status !== "resolved" && <button className="btn btn--secondary btn--sm" type="button" disabled={busy} onClick={() => move("resolved")} data-testid="request-resolve">Resolve</button>}
                {item.status === "resolved" && <button className="btn btn--secondary btn--sm" type="button" disabled={busy} onClick={() => move("new")} data-testid="request-reopen">Reopen</button>}
                {/* Any request can keep a note, without changing its status (human test, 26 Dec 2026). */}
                {(noteChanged || item.status === "in_progress") && <button className="btn btn--ghost btn--sm" type="button" disabled={busy || !noteChanged} onClick={() => move(item.status)} data-testid="request-save-note">Save note</button>}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
