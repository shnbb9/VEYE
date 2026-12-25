"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { UNAUTHORIZED_EVENT } from "@/lib/api";
import { adminSignOut as apiAdminSignOut, me, signOut as apiSignOut, type Account, type Portal, type PortalSessions } from "@/lib/auth-api";
import { clearAllDrafts } from "@/lib/drafts";

/* The browser never decides who is signed in: it asks the API (`/auth/me`)
   and the API reads the HttpOnly session cookies — one per portal. The
   member application and the admin console are separate portals with
   separate sessions; a person may be signed into both at once, and signing
   out of one never touches the other. This provider caches the answer for the
   current page tree, and asks again when the API refuses a request as signed
   out (401) or when the tab comes back into view: a session that expired, or
   was ended on another device, then leads to sign-in instead of leaving every
   card saying "Please sign in to continue." with no way there. */

type SessionState = {
  /** "unreachable": the API could not be asked. That is not an answer — nobody
   *  is signed out, and nobody is let in, on the strength of it. */
  status: "loading" | "ready" | "unreachable";
  member: Account | null;
  admin: Account | null;
  refresh: () => Promise<PortalSessions>;
  /** Ends ONE portal session. With `redirectTo`, ends it on the server and
   *  performs a full navigation so the next page asks the API afresh — no
   *  in-page state change that a route guard could race against. */
  signOut: (portal: Portal, redirectTo?: string) => Promise<void>;
};

const RETRY_AFTER = [400, 1200];

const SessionContext = createContext<SessionState | null>(null);

// Set while a sign-out's full navigation is in flight, so a route guard that
// happens to re-run never bounces the person to a sign-in screen first.
let leaving = false;

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<SessionState["status"]>("loading");
  const [sessions, setSessions] = useState<PortalSessions>({ member: null, admin: null });

  const latest = useRef<PortalSessions>({ member: null, admin: null });
  const known = useRef(false);

  const refresh = useCallback(async () => {
    // A dropped connection or a restarting server is asked again before it
    // means anything: one failed check once sent signed-in people to the
    // sign-in screen.
    for (let attempt = 0; ; attempt += 1) {
      try {
        const current = await me();
        latest.current = current;
        known.current = true;
        setSessions(current);
        setStatus("ready");
        return current;
      } catch {
        if (attempt < RETRY_AFTER.length) { await new Promise((again) => setTimeout(again, RETRY_AFTER[attempt])); continue; }
        // Still nothing. Someone already in stays where they are; someone not
        // yet known waits, with words and a way to try again.
        setStatus(known.current ? "ready" : "unreachable");
        return latest.current;
      }
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    // Only when somebody is believed signed in: an anonymous page's 401 (a
    // wrong password) has nothing to correct, and must never become a loop.
    let asking = false;
    const recheck = () => {
      if (asking || leaving || !(latest.current.member || latest.current.admin)) return;
      asking = true;
      void refresh().finally(() => { asking = false; });
    };
    const onVisible = () => { if (document.visibilityState === "visible") recheck(); };
    window.addEventListener(UNAUTHORIZED_EVENT, recheck);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT, recheck);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh]);
  useEffect(() => {
    if (status !== "unreachable") return;
    const timer = setInterval(() => void refresh(), 10_000);
    return () => clearInterval(timer);
  }, [status, refresh]);

  const signOut = useCallback(async (portal: Portal, redirectTo?: string) => {
    try { await (portal === "admin" ? apiAdminSignOut() : apiSignOut()); } catch { /* the cookie is gone either way */ }
    // Signing out on purpose leaves nothing half written behind in this tab
    // (a session that merely expired keeps its drafts for the sign-in).
    clearAllDrafts();
    if (redirectTo) { leaving = true; window.location.assign(redirectTo); return; }
    latest.current = { ...latest.current, [portal]: null };
    setSessions(latest.current);
  }, []);

  return <SessionContext.Provider value={{ status, member: sessions.member, admin: sessions.admin, refresh, signOut }}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionState {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside SessionProvider");
  return value;
}

/** The account signed into ONE portal (null when that portal is anonymous). */
export function usePortalAccount(portal: Portal): Account | null {
  const session = useSession();
  return portal === "admin" ? session.admin : session.member;
}

const SIGN_IN: Record<Portal, string> = { member: "/login", admin: "/admin/login" };

/** Wraps a protected tree: sends visitors without a session on THIS portal
 *  to that portal's own sign-in (remembering where they were going). It
 *  never redirects on the strength of the other portal's session or of the
 *  account's flags — the portal the person chose is the portal they get. */
export function RequirePortal({ portal, children, fallback }: { portal: Portal; children: ReactNode; fallback?: ReactNode }) {
  const account = usePortalAccount(portal);
  const { status, refresh } = useSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (leaving) return;
    // The query string too: links in emails (a sharing request to review, a
    // conversation to read) carry what to open in it, and without it the
    // person landed on the right page with nothing selected.
    if (status === "ready" && !account) {
      const target = (pathname || "/") + (typeof window !== "undefined" ? window.location.search : "");
      router.replace(`${SIGN_IN[portal]}?next=${encodeURIComponent(target)}`);
    }
  }, [status, account, portal, router, pathname]);

  if (status === "unreachable") {
    return (
      <div className="quiet-wait" role="alert">
        <p>Veye cannot be reached right now. You have not been signed out.</p>
        <button type="button" onClick={() => void refresh()}>Try again</button>
      </div>
    );
  }
  if (status !== "ready" || !account) return <>{fallback ?? null}</>;
  return <>{children}</>;
}
