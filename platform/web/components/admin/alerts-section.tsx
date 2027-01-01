"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Icon } from "@/components/admin/admin-chrome";
import { getAlerts, saveAlertSettings, sendTestAlert, settleAlert, type Alerts, type SystemAlert } from "@/lib/admin-console-api";

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const words = (reason: unknown) => reason instanceof Error ? reason.message : "That did not work. Please try again.";

/** Settings → Notifications and alerts: what is wrong in Veye itself, what was,
 *  and who is emailed. */
export function AlertsSection() {
  const [alerts, setAlerts] = useState<Alerts | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => { getAlerts().then(setAlerts).catch((reason) => setError(words(reason))); }, []);

  async function settle(alert: SystemAlert) {
    setBusy(alert.id); setError("");
    try { setAlerts(await settleAlert(alert.id)); } catch (reason) { setError(words(reason)); } finally { setBusy(""); }
  }

  return (
    <div className="hgrid" data-testid="settings-alerts">
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card__head"><div><h2 className="card__title">Happening now</h2><p className="t-support">Veye looks after itself every fifteen minutes, and notes a failure as it happens. No names, messages or health information are kept here.</p></div></div>
        <div className={`card__body stack gap-4${alerts?.open.length ? " card__body--flush" : ""}`}>
          {error && <p className="errorbar">{error}</p>}
          {!alerts && !error && <p className="loading-row">Loading…</p>}
          {alerts && !alerts.open.length && <p className="t-support" role="status" data-testid="alerts-none">Nothing is wrong that Veye knows of.</p>}
          {alerts && alerts.open.length > 0 && (
            <div className="rows" data-testid="alerts-open">
              {alerts.open.map((alert) => (
                <div className="rowitem" key={alert.id}>
                  <span className="rowitem__icon"><Icon name="alert-circle" size={18} /></span>
                  <div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                    <div className="rowitem__title">{alert.title}</div>
                    <div className="rowitem__meta">{alert.place}{alert.detail ? ` · ${alert.detail}` : ""} · {alert.times > 1 ? `${alert.times} times, last` : "since"} {when(alert.times > 1 ? alert.last_at : alert.first_at)}</div>
                    <div className="rowitem__meta">{alert.advice}{alert.closes_itself ? " It leaves this list by itself when it stops." : ""}</div>
                  </div>
                  <div className="row gap-2 wrap">
                    {alert.opens && <Link className="btn btn--secondary btn--sm" href={alert.opens}>Open</Link>}
                    <button className="btn btn--ghost btn--sm" type="button" disabled={busy === alert.id} onClick={() => void settle(alert)}>{busy === alert.id ? "Saving…" : "Dealt with"}</button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      {alerts && <WhoIsTold alerts={alerts} onSaved={setAlerts} />}
      {alerts && (
        <div className="card">
          <div className="card__head"><div><h2 className="card__title">Before</h2><p className="t-support">The last twenty, kept for ninety days.</p></div></div>
          <div className={`card__body${alerts.settled.length ? " card__body--flush" : ""}`}>
            {!alerts.settled.length && <p className="t-support">None yet.</p>}
            <div className="rows">
              {alerts.settled.map((alert) => (
                <div className="rowitem" key={alert.id}><span className="rowitem__icon rowitem__icon--off"><Icon name="check-circle" size={18} /></span><div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  <div className="rowitem__title">{alert.title}</div>
                  <div className="rowitem__meta">{alert.place} · {when(alert.first_at)} to {when(alert.settled_at ?? alert.last_at)} · {alert.settled_by ? `dealt with by ${alert.settled_by}` : "stopped by itself"}</div>
                </div></div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function WhoIsTold({ alerts, onSaved }: { alerts: Alerts; onSaved: (now: Alerts) => void }) {
  const [on, setOn] = useState(alerts.email_on);
  const [email, setEmail] = useState(alerts.email);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const changed = on !== alerts.email_on || email !== alerts.email;

  async function run(work: () => Promise<string>) {
    setBusy(true); setNote(""); setError("");
    try { setNote(await work()); } catch (reason) { setError(words(reason)); } finally { setBusy(false); }
  }
  const save = (event: FormEvent) => { event.preventDefault(); void run(async () => { const now = await saveAlertSettings({ email_on: on, email }); onSaved(now); setEmail(now.email); return now.email_on ? `Saved. Alerts go to ${now.email}.` : "Saved. No emails; alerts are only shown here and at the bell."; }); };

  return (
    <form className="card" method="post" onSubmit={save}>
      <div className="card__head"><div><h2 className="card__title">Who is emailed</h2><p className="t-support">One email when something new goes wrong, and another a day later if it still does.</p></div></div>
      <div className="card__body stack gap-4">
        {error && <p className="errorbar">{error}</p>}
        <label className="row gap-2" style={{ alignItems: "center" }}><input type="checkbox" checked={on} onChange={(event) => setOn(event.target.checked)} data-testid="alerts-email-on" /> Email alerts</label>
        <div className="field"><label className="field__label" htmlFor="alertEmail">Send them to</label><input className="input" id="alertEmail" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></div>
        {note && <p className="t-support" role="status" data-testid="alerts-note">{note}</p>}
      </div>
      <div className="card__foot row gap-2 wrap">
        <button className="btn btn--primary" type="submit" disabled={busy || !changed} data-testid="alerts-save">Save</button>
        <button className="btn btn--secondary" type="button" disabled={busy || changed} data-testid="alerts-test" onClick={() => void run(async () => `A test is on its way to ${(await sendTestAlert()).to}.`)}>Send a test</button>
      </div>
    </form>
  );
}
