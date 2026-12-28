"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useExitGhost } from "@/components/use-exit-ghost";
import { Fragment, createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { MemberAvatar } from "@/components/member/member-avatar";
import { MEMBER_NAV, activeNavKey, type NavKey } from "@/components/member/member-nav";
import { NavIcon } from "@/components/member/nav-icons";
import { ScreenStyles } from "@/components/screen-styles";
import { MemberSkeleton } from "@/components/skeleton";
import { RequirePortal, useSession } from "@/components/session";
import { usePageFade } from "@/components/use-page-fade";
import { recordActivity } from "@/lib/member-api";

/* Member application chrome, ported from the approved consumer prototype
   (build/dashboard.html): the 22px green strip, the white sidebar (208px of
   content plus a 6px scrollbar gutter, since 15 Nov 2026) with its traced
   icon rail, and the cream main canvas with the white action pill.
   The stylesheet is the prototype's own <style> block copied verbatim to
   /member-css/dashboard.css, so every class name below is the prototype's. */

const MEMBER_FONTS =
  "https://fonts.googleapis.com/css2?family=Lora:ital,wght@0,400;0,500;0,600;0,700;1,400;1,500;1,600;1,700&family=Nunito+Sans:wght@300;400;500;600;700;800;900&family=DM+Mono:wght@400;500&family=Kumbh+Sans:wght@200;300;400;500;600;700&family=Teachers:wght@400;500;600&display=swap";

/* The bell is not connected yet, so it must not say that nothing is waiting:
   replies from Veye and a request to share can be (UAT row 14, 24 Dec 2026).
   It says where each one is instead. */
const BELL_NOTE = "Notifications are not connected yet. Replies from Veye are under Contact Us on your dashboard, and a request to share your results is in Settings → Privacy.";
// The last is generated from the first two (theme/build.mjs) and applies only
// under html[data-theme="dark"]: the approved sheets are untouched.
const MEMBER_SHEETS = ["/member-css/dashboard.css", "/member-css/member.css?v=5", "/theme/member-dark.css?v=1"];

type ToastApi = { message: string; flash: (message: string) => void };
const ToastContext = createContext<ToastApi | null>(null);

function useToastState(): ToastApi {
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!message) return;
    // Long enough to read: a long note or an error was gone in 1.8 s (human test, 26 Dec 2026).
    const timer = setTimeout(() => setMessage(""), Math.min(9000, Math.max(2400, message.length * 50)));
    return () => clearTimeout(timer);
  }, [message]);
  return { message, flash: setMessage };
}

/** The frame's toast. Pages flash messages into the one toast the member
 *  chrome renders; outside the chrome the hook falls back to local state. */
export function useToast(): ToastApi {
  const shared = useContext(ToastContext);
  const local = useToastState();
  return shared ?? local;
}

function Toast({ message }: { message: string }) {
  // The words stay while the toast fades: it used to empty first and fade a blank pill.
  const [words, setWords] = useState("");
  useEffect(() => {
    if (message) { setWords(message); return; }
    const timer = setTimeout(() => setWords(""), 200);
    return () => clearTimeout(timer);
  }, [message]);
  return (
    <div
      id="veyeToast"
      role="status"
      aria-live="polite"
      style={{
        position: "fixed", bottom: 24, right: 16, maxWidth: "min(420px, calc(100vw - 32px))", background: "#446514", color: "white",
        padding: "10px 18px", borderRadius: 8, fontFamily: "Nunito Sans, sans-serif", fontSize: 13,
        fontWeight: 700, lineHeight: 1.4, boxShadow: "0 10px 24px rgba(56,76,12,0.28)", zIndex: 300,
        opacity: message ? 1 : 0, transform: message ? "none" : "translateY(6px)",
        transition: "opacity .18s ease, transform .18s ease", pointerEvents: "none",
      }}
    >
      {message || words}
    </div>
  );
}

/** The dimmed page beside the open phone menu: it dims in and clears again with it. */
function NavScrim({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLButtonElement>(null);
  useExitGhost(ref, undefined, 200);
  return <button type="button" ref={ref} className="nav-scrim" aria-label="Close the menu" onClick={onClose} />;
}

export function MemberChrome({ children }: { children: ReactNode }) {
  return (
    <ScreenStyles sheets={MEMBER_SHEETS} fonts={MEMBER_FONTS} waiting={<MemberSkeleton />}>
      <RequirePortal portal="member" fallback={<SigningIn />}>
        <MemberFrame>{children}</MemberFrame>
      </RequirePortal>
    </ScreenStyles>
  );
}

function SigningIn() {
  return <MemberSkeleton />;
}

function MemberFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  // The prototype keeps the sidebar on the screen the member came from: the
  // Health Number opened from the dashboard leaves Dashboard highlighted
  // (openSubView never moves the active link). Read from the address after
  // each navigation, so no search-param hook holds up the frame.
  const [fromDashboard, setFromDashboard] = useState(false);
  useEffect(() => {
    setFromDashboard(new URLSearchParams(window.location.search).get("from") === "dashboard");
  }, [pathname]);
  const active: NavKey | null = pathname === "/app/progress/health-number" && fromDashboard ? "dashboard" : activeNavKey(pathname);
  const toast = useToastState();
  const session = useSession();
  useEffect(() => { void recordActivity(); }, []);

  const view = useRef<HTMLDivElement>(null);
  usePageFade(view, pathname ?? "");

  // Phones (<=600px, member.css) hide the icon rail and open the full labelled
  // sidebar as a drawer from the bar's menu button (owner, 24 Dec 2026). The
  // drawer closes on every navigation, on Escape and on the scrim.
  const [navOpen, setNavOpen] = useState(false);
  useEffect(() => { setNavOpen(false); }, [pathname]);
  useEffect(() => {
    if (!navOpen) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") setNavOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [navOpen]);
  // Focus goes into the open drawer and back to the menu button when it
  // closes; the page behind is inert meanwhile, so Tab cannot reach it
  // (human test, 26 Dec 2026).
  const navToggle = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (navOpen) document.querySelector<HTMLElement>("#memberSidebar .sidebar-nav a")?.focus();
    else if (wasOpen.current) navToggle.current?.focus({ preventScroll: true });
    wasOpen.current = navOpen;
  }, [navOpen]);

  async function logOut() {
    // End the MEMBER session on the server, then a full navigation to the
    // site: the next page asks the API afresh, so the guard never races.
    await session.signOut("member", "/");
  }

  return (
    <ToastContext.Provider value={toast}>
      <div className="top-strip" />

      <div className={`app${navOpen ? " is-nav-open" : ""}`}>
        {/* A tap on a link closes the drawer at once, so the tap visibly took
            while the next page loads. */}
        {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- hears the links inside it, which are links */}
        <aside className="sidebar" id="memberSidebar" aria-label="Member menu"
               onClick={(event) => { if (navOpen && (event.target as Element).closest("a")) setNavOpen(false); }}>
          <Link href="/" className="sidebar-logo" title="Back to site">
            <img src="/VeyeLogo.png" alt="Veye" className="sidebar-logo-img" />
          </Link>

          <nav className="sidebar-nav">
            {MEMBER_NAV.map((item) => (
              <Fragment key={item.key}>
                {item.separatorBefore && <div className="nav-sep" role="separator" aria-orientation="horizontal" />}
                <NavLink item={item} active={active === item.key} />
              </Fragment>
            ))}
          </nav>

          <div className="sidebar-bottom">
            <Link href="/app/settings" className={`nav-link${active === "settings" ? " active" : ""}`} aria-label="Settings" aria-current={active === "settings" ? "page" : undefined}>
              <NavIcon name="settings" />
              <span>Settings</span>
            </Link>
            <button type="button" className="nav-link logout" aria-label="Log out" onClick={() => void logOut()}>
              <NavIcon name="logout" />
              <span>Log out</span>
            </button>
          </div>
        </aside>
        {navOpen && <NavScrim onClose={() => setNavOpen(false)} />}

        {/* Sprout keeps its bar and heading still and scrolls only the conversation
            (owner, 24 Dec 2026); every other page scrolls as a page. */}
        <main className={`main${pathname?.startsWith("/app/companion") ? " main--chat" : ""}`} inert={navOpen || undefined}>
          <header className="topbar">
            <button type="button" ref={navToggle} className="icon-btn nav-toggle" aria-label={navOpen ? "Close the menu" : "Open the menu"}
                    aria-expanded={navOpen} aria-controls="memberSidebar" onClick={() => setNavOpen((open) => !open)}>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
            </button>
            <div className="topbar-actions">
              <button className="icon-btn" aria-label="Notifications" type="button" onClick={() => toast.flash(BELL_NOTE)}>
                <NavIcon name="bell" />
                {/* No unread dot while notifications are not connected: it told
                    every member something was waiting when nothing was (UAT
                    22 Dec 2026). It comes back with the feature. */}
              </button>
              <Link className="icon-btn" href="/app/companion" aria-label="Open Veye Companion chat">
                <NavIcon name="chat" />
              </Link>
              <Link className="icon-btn" href="/app/settings" aria-label="Settings">
                <NavIcon name="settings" />
              </Link>
              <Link className="avatar avatar-button avatar-link" href="/app/settings" aria-label="Open profile settings">
                {session.member && <MemberAvatar account={session.member} className="avatar-face" size="small" testId="topbar-avatar" />}
              </Link>
            </div>
          </header>

          <section className="content">
            {/* The prototype's one view-specific compound rule is
                `.view.view-bot.active` (the Companion fills the content area so
                the chat fits without page scroll); the wrapper carries
                view-bot there so that rule applies. */}
            <div ref={view} className={`view active${pathname?.startsWith("/app/companion") ? " view-bot" : ""}`}>{children}</div>
          </section>
        </main>
      </div>
      <Toast message={toast.message} />
    </ToastContext.Provider>
  );
}

function NavLink({ item, active }: { item: (typeof MEMBER_NAV)[number]; active: boolean }) {
  return (
    <Link href={item.href} className={`nav-link${active ? " active" : ""}`} aria-label={item.label} aria-current={active ? "page" : undefined}>
      <NavIcon name={item.key} />
      <span>{item.label}</span>
    </Link>
  );
}
