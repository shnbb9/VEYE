"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Chip, fmtDate } from "@/components/admin/admin-chrome";
import {
  discardDailyTip, getDailyTip, publishDailyTip, setDailyTipMode, writeDailyTip,
  type DailyTip, type DailyTipMode, type DailyTipState,
} from "@/lib/admin-console-api";

/* Settings -> Product settings -> Daily health tip (owner, 22 Dec 2026).
   Who writes the one tip every member's dashboard shows: the team (Content ->
   Member copy, as before), a model that drafts it for the team to publish, or
   a model that publishes it itself. Members always read the published Member
   copy entry, so nothing changes on their side whichever is chosen. */

const MODE_NOTES: Record<DailyTipMode, string> = {
  team: "Nobody is asked to write it. Edit and publish it yourself in Content \u2192 Member copy.",
  ai_review: "Once a day a tip is written as a draft below. Members see it only after somebody presses Publish.",
  ai_auto: "Once a day a tip is written and published straight away. It still passes the safety rules, but nobody reads it first.",
};
const STATUS: Record<DailyTip["status"], { label: string; tone: "live" | "draft" | "attention" | "archived" }> = {
  published: { label: "Published", tone: "live" }, draft: { label: "Draft", tone: "attention" },
  discarded: { label: "Discarded", tone: "archived" }, failed: { label: "Not written", tone: "draft" },
  writing: { label: "Writing\u2026", tone: "archived" },
};

export function DailyTipCard() {
  const [state, setState] = useState<DailyTipState | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => getDailyTip().then(setState).catch((reason) => setError(reason instanceof Error ? reason.message : "The daily tip settings could not be loaded."));
  useEffect(() => { void load(); }, []);

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); await load(); setNotice(done); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "That did not work."); }
    finally { setBusy(false); }
  }
  const choose = (mode: DailyTipMode) => {
    // Shown at once; the reload after saving puts it back if it was refused.
    setState((current) => (current ? { ...current, mode } : current));
    return run(() => setDailyTipMode(mode), "Saved. The member dashboard follows this from now on.").then(() => { void load(); });
  };
  const write = () => run(async () => {
    const tip = await writeDailyTip();
    if (tip.status === "failed") throw new Error(`No tip was kept: ${tip.note || "the model did not write one that passes the rules"}. Try again.`);
  }, "A new tip was written.");

  const writer = state?.writer;
  return (
    <div className="card" data-testid="daily-tip-card" style={{ gridColumn: "1 / -1" }}>
      <div className="card__head">
        <div>
          <h2 className="card__title">Daily health tip</h2>
          <p className="t-support">The one tip every member&rsquo;s dashboard shows. Whoever writes it, members read the published <Link href="/admin/content?group=member_copy">Content &rarr; Member copy</Link> entry <code>daily_health_tip</code>.</p>
        </div>
        {state && <Chip label={state.mode_label} tone={state.mode === "team" ? "archived" : "live"} />}
      </div>
      <div className="card__body stack gap-5">
        {error && <p className="errorbar" role="alert">{error}</p>}
        {!state && !error && <p className="loading-row">Loading&hellip;</p>}
        {state && <>
          <div className="stack gap-3" role="radiogroup" aria-label="Who writes the daily tip">
            {state.modes.map((mode) => (
              <label key={mode.key} className="row gap-2">
                <input type="radio" name="dailyTipMode" checked={state.mode === mode.key} disabled={busy}
                       onChange={() => void choose(mode.key)} data-testid={`daily-tip-mode-${mode.key}`} />
                <span><strong>{mode.label}</strong> <span className="t-support">&mdash; {MODE_NOTES[mode.key]}</span></span>
              </label>
            ))}
          </div>
          {state.updated_at && <p className="t-support">Last changed {fmtDate(state.updated_at)}{state.updated_by ? ` by ${state.updated_by}` : ""}.</p>}
          <p className="t-support" data-testid="daily-tip-writer">
            Written by {writer?.provider === "mock" ? "the built-in stand-in (no real AI on this server)" : `${writer?.provider}${writer?.model ? ` (${writer.model})` : ""}`}
            {writer && !writer.configured ? " \u2014 not configured, so nothing can be written." : ". It is given no member\u2019s data, and a tip that names a condition, supplement, dose, medicine or test, states an amount, promises a result or asks a question is never kept."}
          </p>
          <div><button className="btn btn--ghost" type="button" disabled={busy} onClick={() => void write()} data-testid="daily-tip-write">{busy ? "Working\u2026" : "Write one now"}</button></div>
          {notice && <p className="t-support" role="status" data-testid="daily-tip-notice">{notice}</p>}
          <div className="rows" data-testid="daily-tip-list">
            {state.tips.length === 0 && <p className="t-support">No tip has been written yet.</p>}
            {state.tips.map((tip) => (
              <div key={tip.id} className="rowitem" data-testid="daily-tip-row" data-status={tip.status}>
                <div style={{ flex: 1 }}>
                  <div className="rowitem__title">{tip.body || <span className="t-support">{tip.note ? `Not written: ${tip.note}.` : "Not written."}</span>}</div>
                  <div className="rowitem__meta">
                    {fmtDate(tip.created_at)} &middot; {tip.origin === "daily" ? "the day\u2019s tip" : `asked for by ${tip.requested_by ?? "an administrator"}`}
                    {tip.decided_by ? ` \u00b7 ${tip.status} by ${tip.decided_by}` : ""}
                  </div>
                </div>
                <Chip label={STATUS[tip.status].label} tone={STATUS[tip.status].tone} />
                {tip.status === "draft" && (
                  <span className="row gap-2">
                    <button className="btn btn--primary btn--sm" type="button" disabled={busy} onClick={() => void run(() => publishDailyTip(tip.id), "Published. Members see it on their next dashboard load.")} data-testid="daily-tip-publish">Publish</button>
                    <button className="btn btn--ghost btn--sm" type="button" disabled={busy} onClick={() => void run(() => discardDailyTip(tip.id), "Discarded.")} data-testid="daily-tip-discard">Discard</button>
                  </span>
                )}
              </div>
            ))}
          </div>
        </>}
      </div>
    </div>
  );
}
