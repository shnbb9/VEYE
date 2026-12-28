"use client";

import { useState } from "react";
import { fmtDate } from "@/components/admin/admin-chrome";
import { Field } from "@/components/admin/drawer";
import { dollars, setUsageLimits, type UsageLimits } from "@/lib/ai-usage-api";
import { useUnsavedChanges } from "@/lib/unsaved";

/** What was typed: a number, nothing (no limit), or neither. */
export function wholeNumber(typed: string): number | null | "wrong" {
  const text = typed.trim().replace(/,/g, "");
  if (!text) return null;
  const n = Number(text);
  return /^\d+$/.test(text) && n >= 1 && n <= 10_000 ? n : "wrong";
}
function amountOfMoney(typed: string): number | null | "wrong" {
  const text = typed.trim().replace(/^\$/, "").replace(/,/g, "");
  if (!text) return null;
  const n = Number(text);
  return /^\d+(\.\d{1,2})?$|^\.\d{1,2}$/.test(text) && n >= 0.01 && n <= 10_000 ? n : "wrong";
}
const shown = (value: number | null) => (value === null ? "" : String(value));

/* Limits (owner, 28 Dec 2026: "no limit for now"). Present and off: an empty
   box is no limit, and both are empty until somebody fills them in. */
export function UsageLimitsCard({ limits, onSaved }: { limits: UsageLimits; onSaved: (limits: UsageLimits) => void }) {
  const [money, setMoney] = useState(shown(limits.dollars_a_day));
  const [messages, setMessages] = useState(shown(limits.messages_a_day));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const changed = money !== shown(limits.dollars_a_day) || messages !== shown(limits.messages_a_day);
  useUnsavedChanges(changed);

  async function save() {
    const dollarsADay = amountOfMoney(money), messagesADay = wholeNumber(messages);
    setNotice("");
    if (dollarsADay === "wrong") { setError("For dollars, type an amount such as 5 or 2.50, or leave it empty for no limit. To stop Sprout answering, switch it off in Companion Settings."); return; }
    if (messagesADay === "wrong") { setError("For messages, type a whole number from 1 to 10,000, or leave it empty for no limit."); return; }
    setBusy(true); setError("");
    try {
      const saved = await setUsageLimits({ dollars_a_day: dollarsADay, messages_a_day: messagesADay });
      setMoney(shown(saved.dollars_a_day)); setMessages(shown(saved.messages_a_day));
      setNotice(saved.dollars_a_day === null && saved.messages_a_day === null ? "Saved. There is no limit." : "Saved. It applies from the next message.");
      onSaved(saved);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The limits could not be saved.");
    } finally { setBusy(false); }
  }

  const off = limits.dollars_a_day === null && limits.messages_a_day === null;
  return (
    <form className="card" data-testid="usage-limits" method="post" noValidate onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <div className="card__head">
        <div><h2 className="card__title">Limits</h2><p className="t-support">{off ? "No limit is set. Leave a box empty to keep it that way." : "An empty box is no limit."}</p></div>
        <button className="btn btn--primary" type="submit" disabled={busy || !changed}>{busy ? "Saving…" : "Save limits"}</button>
      </div>
      <div className="card__body stack gap-4">
        {limits.all_spent && <p className="errorbar" role="status" data-testid="usage-limit-reached">Today&rsquo;s limit is used up. Sprout answers again after midnight UTC, or as soon as you raise the limit.</p>}
        <div className="inline-form">
          <Field id="limitDollars" label="Dollars a day, for all of Sprout together" hint={`So far today: ${dollars(limits.dollars_today)}, estimated.`}>
            <input className="input" id="limitDollars" inputMode="decimal" autoComplete="off" placeholder="No limit" value={money} onChange={(event) => { setMoney(event.target.value); setNotice(""); }} />
          </Field>
          <Field id="limitMessages" label="Messages a day, for each member" hint="One member can have a number of their own: Set limit, in the list above.">
            <input className="input" id="limitMessages" inputMode="numeric" autoComplete="off" placeholder="No limit" value={messages} onChange={(event) => { setMessages(event.target.value); setNotice(""); }} />
          </Field>
        </div>
        {error && <p className="errorbar" role="alert">{error}</p>}
        {notice && !changed && <p className="t-support" role="status">{notice}</p>}
        <p className="t-support">When a limit is reached, a member reads: &ldquo;{limits.member_reads}&rdquo; Somebody who may not be safe is always answered, whatever the limit says.</p>
        {limits.updated_at && <p className="t-support">Last changed {fmtDate(limits.updated_at)}{limits.updated_by ? ` by ${limits.updated_by}` : ""}.</p>}
      </div>
    </form>
  );
}
