"use client";

import { useRouter, usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { NavIcon } from "@/components/member/nav-icons";
import { useExitGhost } from "@/components/use-exit-ghost";
import { getBell, sawBell, type Bell as BellState, type BellItem } from "@/lib/member-api";
import styles from "./bell.module.css";

/** Where each kind opens: the server says what is waiting, this page where it is. */
const opens = (item: BellItem) => item.kind === "reply" ? "/app?contact=1" : item.kind === "sharing_request" ? `/app/sharing-request?request=${encodeURIComponent(item.ref)}` : item.kind === "food" ? "/app/food-choices" : null;

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** The bell: what Veye is waiting for them to see (members/bell.py).
 *  The dot is there only when one of them is new, and never because it could
 *  not be asked. */
export function Bell() {
  const router = useRouter();
  const pathname = usePathname();
  const [bell, setBell] = useState<BellState | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const around = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  const load = useCallback(() => getBell().then((now) => { setBell(now); setFailed(false); return now; }).catch(() => { setFailed(true); return null; }), []);

  // Asked again with each page and when they come back to the tab.
  useEffect(() => { setOpen(false); void load(); }, [pathname, load]);
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") void load(); };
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

  async function toggle() {
    if (open) { setOpen(false); return; }
    setOpen(true);
    const now = await load();
    // What is new stays marked while they look at it; the dot goes.
    if (now?.new) { setBell({ ...now, new: 0 }); sawBell().catch(() => { /* it is new again next time */ }); }
  }

  const waiting = bell?.new ?? 0;
  return (
    <div className={styles.around} ref={around}>
      <button className="icon-btn" ref={button} type="button" aria-expanded={open} aria-controls="bellPanel"
              aria-label={waiting ? `Notifications, ${waiting} new` : "Notifications"} onClick={() => void toggle()}>
        <NavIcon name="bell" />
        {waiting > 0 && <span className={styles.dot} data-testid="bell-dot" />}
      </button>
      {open && <Panel bell={bell} failed={failed} onOpen={(item) => { const to = opens(item); setOpen(false); if (to) router.push(to); }} />}
    </div>
  );
}

function Panel({ bell, failed, onOpen }: { bell: BellState | null; failed: boolean; onOpen: (item: BellItem) => void }) {
  const panel = useRef<HTMLElement>(null);
  useExitGhost(panel, "translateY(-6px)", 160);
  return (
    <section className={styles.panel} id="bellPanel" ref={panel} aria-labelledby="bellTitle" data-testid="bell-panel">
      <h2 className={styles.title} id="bellTitle">Notifications</h2>
      {bell?.items.length ? (
        <ul className={styles.list}>
          {bell.items.map((item) => (
            <li key={`${item.kind}-${item.ref}`}>
              <button type="button" className={`${styles.item}${item.is_new ? ` ${styles.isNew}` : ""}`} onClick={() => onOpen(item)}>
                <b>{item.title}{item.is_new && <span className={styles.new}>New</span>}</b>
                <span>{item.text}</span>
                <small>{when(item.at)}</small>
              </button>
            </li>
          ))}
        </ul>
      ) : <p className={styles.none} role="status">{bell ? "Nothing is waiting for you. Replies from Veye and requests to share your results appear here." : failed ? "Your notifications could not be loaded just now. Please try again in a moment." : "Loading…"}</p>}
    </section>
  );
}
