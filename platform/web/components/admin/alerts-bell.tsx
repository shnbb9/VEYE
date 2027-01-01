"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "@/components/admin/admin-chrome";
import { useExitGhost } from "@/components/use-exit-ghost";
import { getAlerts, type Alerts } from "@/lib/admin-console-api";
import styles from "./alerts-bell.module.css";

/** The console's bell: what is wrong in Veye itself, and how many messages wait
 *  for an answer. Looked at again with each page and when the tab comes back.
 *  The dot means that there is something, never that it could not be asked. */
export function AlertsBell() {
  const pathname = usePathname();
  const [alerts, setAlerts] = useState<Alerts | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const around = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const load = useCallback(() => { getAlerts().then((now) => { setAlerts(now); setFailed(false); }).catch(() => setFailed(true)); }, []);

  useEffect(() => { setOpen(false); load(); }, [pathname, load]);
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") load(); };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [load]);
  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => { if (!around.current?.contains(event.target as Node)) setOpen(false); };
    const key = (event: KeyboardEvent) => { if (event.key === "Escape") { setOpen(false); button.current?.focus(); } };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", key); };
  }, [open]);

  const count = (alerts?.open.length ?? 0) + (alerts?.waiting ?? 0);
  return (
    <div className={styles.around} ref={around}>
      <button className="icon-btn" ref={button} type="button" aria-expanded={open} aria-controls="alertsPanel" data-testid="alerts-bell"
              aria-label={count ? `Notifications and alerts, ${count} open` : "Notifications and alerts"} onClick={() => { if (!open) load(); setOpen(!open); }}>
        <Icon name="bell" />
        {count > 0 && <span className={styles.dot} data-testid="alerts-dot" />}
      </button>
      {open && <Panel alerts={alerts} failed={failed} onLeave={() => setOpen(false)} />}
    </div>
  );
}

function Panel({ alerts, failed, onLeave }: { alerts: Alerts | null; failed: boolean; onLeave: () => void }) {
  const panel = useRef<HTMLElement>(null);
  useExitGhost(panel, "translateY(-6px)", 160);
  const nothing = alerts !== null && !alerts.open.length && !alerts.waiting;
  return (
    <section className={`card ${styles.panel}`} id="alertsPanel" ref={panel} aria-labelledby="alertsTitle" data-testid="alerts-panel">
      <div className="card__head"><h2 className="card__title" id="alertsTitle">Notifications and alerts</h2></div>
      <div className="card__body">
        {!alerts && <p className="t-support" role="status">{failed ? "This could not be loaded just now. Please try again in a moment." : "Loading…"}</p>}
        {nothing && <p className="t-support" role="status">Veye is running as it should, and nobody waits for an answer.</p>}
        {alerts && !nothing && (
          <ul className={styles.list}>
            {alerts.open.slice(0, 5).map((alert) => (
              <li key={alert.id}><Link className={styles.item} href="/admin/settings?section=alerts" onClick={onLeave}><b>{alert.title}</b><span className="t-support">{alert.place}{alert.times > 1 ? `, ${alert.times} times` : ""}</span></Link></li>
            ))}
            {alerts.waiting > 0 && <li><Link className={styles.item} href="/admin#attention" onClick={onLeave}><b>{alerts.waiting === 1 ? "One message waits" : `${alerts.waiting} messages wait`} for an answer</b><span className="t-support">From members and visitors, or handed over by Sprout</span></Link></li>}
          </ul>
        )}
        <p style={{ margin: "12px 0 0" }}><Link href="/admin/settings?section=alerts" onClick={onLeave}>All alerts, and who is emailed</Link></p>
      </div>
    </section>
  );
}
