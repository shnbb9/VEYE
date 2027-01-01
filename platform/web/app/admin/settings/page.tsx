"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { ask, type Question } from "@/components/confirm-dialog";
import { Chip, Icon, PageHead, Subnav, fmtDate } from "@/components/admin/admin-chrome";
import { Drawer, Field } from "@/components/admin/drawer";
import { PrivacyProspectsCard } from "@/components/admin/privacy-prospects-card";
import { HealthSharingCard } from "@/components/admin/health-sharing-card";
import { DailyTipCard } from "@/components/admin/daily-tip-card";
import { SeasonalLookCard } from "@/components/seasonal/seasonal-look-card";
import { LegalPagesCard } from "@/components/admin/legal-pages-card";
import { SafetyWords } from "@/components/admin/safety-words";
import { AUDIT_AREAS, AuditTable } from "@/components/admin/audit-table";
import { AlertsSection } from "@/components/admin/alerts-section";
import type { AuditArea } from "@/lib/admin-api";
import { ConsoleAppearanceCard } from "@/components/appearance";
import dynamic from "next/dynamic";
import { useSession } from "@/components/session";
import { forgotPassword } from "@/lib/auth-api";
import {
  INVITATION_LABELS,
  INVITATION_TONES,
  administratorAction,
  administratorPhotoUrl,
  changeMyConsolePassword,
  createMyMemberProfile,
  myConsolePhotoUrl,
  recropMyConsolePhoto,
  removeMyConsolePhoto,
  uploadMyConsolePhoto,
  getFeatureStates,
  getSupportSettings,
  inviteAdministrator,
  listAccountActivity,
  listAdministrators,
  listMyConsoleSessions,
  saveSupportSettings,
  signOutMyOtherConsoleSessions,
  type AdminAction,
  type AccountActivity,
  type AdministratorRow,
  type AdministratorsPage,
  type ConsoleSession,
  type FeatureState,
  type SupportDetails,
} from "@/lib/admin-console-api";
import { PHOTO_ACCEPT, photoProblem } from "@/lib/photo-file";

/* Settings (admin prototype screens/settings.js): the small set of account
   and product controls the Beta needs — your own account, who may use the
   console, the support details member surfaces print, and an honest
   read-only list of what is available and what waits on the client.

   Administrators are provisioned by invitation, but there are still no roles,
   teams or permission levels: every administrator gets the same console. */

const MODES = [
  { key: "account", label: "Your account", href: "/admin/settings?section=account" },
  { key: "administrators", label: "Administrators", href: "/admin/settings?section=administrators" },
  { key: "product", label: "Product settings", href: "/admin/settings?section=product" },
  { key: "alerts", label: "Notifications and alerts", href: "/admin/settings?section=alerts" },
  { key: "seasonal", label: "Seasonal look", href: "/admin/settings?section=seasonal" },
  { key: "legal", label: "Privacy and Terms", href: "/admin/settings?section=legal" },
  { key: "words", label: "Safety and permission words", href: "/admin/settings?section=words" },
  { key: "features", label: "Feature states", href: "/admin/settings?section=features" },
  { key: "audit", label: "Audit log", href: "/admin/settings?section=audit" },
] as const;

const STATE_TONE: Record<FeatureState["state"], string> = { available: "live", holding: "draft", client_input: "attention", phase_2: "archived" };

const AvatarCropDialog = dynamic(() => import("@/components/avatar-crop-dialog").then((m) => m.AvatarCropDialog), { ssr: false });

export default function SettingsPage() {
  return <Suspense fallback={null}><Settings /></Suspense>;
}

/* The whole console's record (owner, 26 Dec 2026), by area. Sprout's part is
   also under Companion -> Advanced -> Companion audit. */
function AuditSection() {
  const search = useSearchParams();
  const router = useRouter();
  const area = (AUDIT_AREAS.find((a) => a.key === search.get("area"))?.key ?? "all") as AuditArea;
  return (
    <div className="stack gap-4" data-testid="audit-log">
      <div className="row gap-3 wrap" style={{ alignItems: "center" }}>
        <label className="field__label" htmlFor="auditArea" style={{ margin: 0 }}>Show</label>
        <select className="select input--sm" id="auditArea" value={area} style={{ maxWidth: 280 }}
                onChange={(e) => router.replace(`/admin/settings?section=audit${e.target.value === "all" ? "" : `&area=${e.target.value}`}`, { scroll: false })}>
          {AUDIT_AREAS.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
        </select>
        <span className="t-support">Who changed what in the console, newest first. Nothing here can be edited or removed.</span>
      </div>
      <AuditTable area={area} />
    </div>
  );
}

function Settings() {
  const search = useSearchParams();
  const mode = MODES.find((m) => m.key === search.get("section"))?.key ?? "account";
  return (
    <div className="page">
      <PageHead title="Settings" desc="The small set of account and product controls the Beta needs." crumbs={[{ label: "Home", href: "/admin" }, { label: "Settings" }]} />
      <Subnav items={MODES} active={mode} />
      {mode === "account" && <AccountSection />}
      {mode === "administrators" && <AdministratorsSection />}
      {mode === "product" && <ProductSection />}
      {mode === "alerts" && <AlertsSection />}
      {mode === "seasonal" && <SeasonalLookCard />}
      {mode === "legal" && <LegalPagesCard />}
      {mode === "words" && <SafetyWords open={search.get("text")} />}
      {mode === "features" && <FeaturesSection />}
      {mode === "audit" && <AuditSection />}
    </div>
  );
}

function AccountSection() {
  const session = useSession();
  const account = session.admin;
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"password" | "link" | "sessions" | null>(null);
  const [changing, setChanging] = useState(false);
  const [passwords, setPasswords] = useState({ current: "", next: "", confirm: "" });
  const [sessions, setSessions] = useState<ConsoleSession[] | null>(null);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [photoNote, setPhotoNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const [cropping, setCropping] = useState<{ src: string; file?: File; initial?: { x: number; y: number; size: number } } | null>(null);

  const loadSessions = () => listMyConsoleSessions().then((result) => setSessions(result.rows)).catch(() => setSessions(null));
  useEffect(() => { void loadSessions(); }, []);

  if (!account) return null;
  const initials = `${account.first_name[0] ?? ""}${account.last_name[0] ?? ""}`.toUpperCase();

  // A chosen file opens the circular crop editor first; nothing is uploaded
  // until the square is saved (owner request, 15 Nov 2026).
  function choosePhoto(file: File | undefined) {
    if (fileRef.current) fileRef.current.value = "";
    if (!file) return;
    setPhotoNote(null);
    const problem = photoProblem(file);
    if (problem) { setPhotoNote({ tone: "error", text: problem }); return; }
    setCropping({ src: URL.createObjectURL(file), file });
  }

  function adjustPhoto() {
    if (!account?.photo_version || !account.photo_crop) return;
    const { x, y, size } = account.photo_crop;
    setPhotoNote(null);
    setCropping({ src: myConsolePhotoUrl(account.photo_version, "original"), initial: { x, y, size } });
  }

  function closeCropper() {
    if (cropping?.file) URL.revokeObjectURL(cropping.src);
    setCropping(null);
  }

  async function saveCrop(square: { x: number; y: number; size: number }) {
    if (!cropping) return;
    if (cropping.file) await uploadMyConsolePhoto(cropping.file, square); else await recropMyConsolePhoto(square);
    await session.refresh();
    closeCropper();
    setPhotoNote({ tone: "ok", text: "Your picture is updated." + (account?.member_access ? " It is the same picture in the member application." : "") });
  }

  async function dropPhoto() {
    setPhotoBusy(true); setPhotoNote(null);
    try {
      await removeMyConsolePhoto();
      await session.refresh();
      setPhotoNote({ tone: "ok", text: "Picture removed — your initials are shown instead." });
    } catch (reason) {
      setPhotoNote({ tone: "error", text: reason instanceof Error ? reason.message : "The picture could not be removed." });
    } finally { setPhotoBusy(false); }
  }

  async function savePassword(event: FormEvent) {
    event.preventDefault();
    setNote("");
    if (passwords.next.length < 12) { setNote("Choose a password of at least 12 characters."); return; }
    if (passwords.next !== passwords.confirm) { setNote("The two new passwords do not match."); return; }
    setBusy("password");
    try {
      const result = await changeMyConsolePassword(passwords.current, passwords.next);
      setPasswords({ current: "", next: "", confirm: "" });
      setChanging(false);
      setNote(result.message ?? "Your password has been changed.");
      await loadSessions();
    } catch (reason) {
      setNote(reason instanceof Error ? reason.message : "That password could not be changed.");
    } finally { setBusy(null); }
  }

  async function endOtherSessions() {
    setBusy("sessions"); setNote("");
    try {
      const result = await signOutMyOtherConsoleSessions();
      setNote(result.message ?? "Other sessions were signed out.");
      await loadSessions();
    } catch (reason) {
      setNote(reason instanceof Error ? reason.message : "Those sessions could not be ended.");
    } finally { setBusy(null); }
  }

  async function emailResetLink() {
    setBusy("link"); setNote("");
    try {
      const result = await forgotPassword(account!.email, "admin");
      setNote(result.delivery && result.delivery.status !== "sent"
        ? `The password-change link could not be sent: ${result.delivery.detail ?? "mail service unavailable"}.`
        : "A password-change link has been emailed to you (local development mailbox). It works once and expires in 30 minutes.");
    } catch (reason) {
      setNote(reason instanceof Error ? reason.message : "The password-change link could not be sent.");
    } finally { setBusy(null); }
  }

  // Flipped: the dense card here is Account security, not the identity card
  // beside it. In the default 1.62fr/1fr order the security rows had about
  // 110px for their text and wrapped to one word a line, while half the row
  // sat empty.
  return (
    <div className="stackgap">
    <div className="hgrid hgrid--flip" data-testid="settings-account">
      <div className="card">
        <div className="card__head"><div><h2 className="card__title">{account.first_name} {account.last_name}</h2><p className="t-support">Administrator</p></div>
          {account.photo_version
            ? <span className="avatar avatar--lg avatar--photo" data-testid="settings-admin-photo"><img src={myConsolePhotoUrl(account.photo_version, "full")} alt="" crossOrigin="use-credentials" /></span>
            : <span className="avatar avatar--lg" data-testid="settings-admin-initials">{initials}</span>}</div>
        <div className="card__body stack gap-5">
          <div className="row gap-2 wrap" style={{ alignItems: "center" }}>
            <input ref={fileRef} type="file" accept={PHOTO_ACCEPT} hidden onChange={(event) => choosePhoto(event.target.files?.[0])} data-testid="admin-photo-input" />
            <button className="btn btn--secondary btn--sm" type="button" disabled={photoBusy} onClick={() => fileRef.current?.click()} data-testid="admin-photo-change">{photoBusy ? "Saving…" : account.photo_version ? "Change picture" : "Add a picture"}</button>
            {account.photo_version && account.photo_crop && <button className="btn btn--ghost btn--sm" type="button" disabled={photoBusy} onClick={adjustPhoto} data-testid="admin-photo-adjust">Adjust</button>}
            {account.photo_version && <button className="btn btn--ghost btn--sm" type="button" disabled={photoBusy} onClick={() => void dropPhoto()} data-testid="admin-photo-remove">Remove</button>}
            <span className="t-support">JPG, PNG or WebP, up to 10 MB. Location and camera details are removed.</span>
          </div>
          {cropping && (
            <AvatarCropDialog src={cropping.src} initial={cropping.initial} primaryClass="btn btn--primary" secondaryClass="btn btn--ghost"
                              title={cropping.file ? "Crop your new picture" : "Adjust your picture"} saveLabel="Save picture"
                              onCancel={closeCropper} onSave={saveCrop} />
          )}
          {photoNote && <p className={photoNote.tone === "error" ? "errorbar" : "t-support"} role="status" data-testid="admin-photo-note">{photoNote.text}</p>}
          <div><div className="t-eyebrow">Email</div><p data-testid="settings-admin-email">{account.email}</p></div>
          <div><div className="t-eyebrow">Access</div><p>Full VEYE administration{account.member_access ? " · also holds a member profile (signs into the member application separately at /login)" : ""}</p></div>
          <div data-testid="settings-member-access">
            <div className="t-eyebrow">Member application</div>
            {account.member_access ? (
              <p>You have your own member profile. <Link href="/login?next=/app" data-testid="open-member-app">Open the member application</Link> — it has its own sign-in, and shows only your own records.</p>
            ) : (
              <p>You do not have a member profile, so <code>/login</code> refuses this account.{" "}
                <button className="btn btn--secondary btn--sm" type="button" onClick={() => setProfileOpen(true)} data-testid="create-member-profile">Create my member profile</button></p>
            )}
          </div>
          <div className="notice notice--quiet"><Icon name="info" size={18} /><div>This Beta console has one administrator capability. Roles, teams and organisation hierarchies are intentionally not included: every administrator account can do the same things. Who holds that access is managed under <Link href="/admin/settings?section=administrators">Administrators</Link>.</div></div>
        </div>
      </div>
      <div className="card" data-testid="settings-admin-security">
        <div className="card__head"><div><h2 className="card__title">Account security</h2><p className="t-support">Your own password and the places this account is signed in.</p></div></div>
        <div className="card__body card__body--flush"><div className="rows">
          {changing ? (
            <form className="rowitem rowitem--form" method="post" onSubmit={(event) => void savePassword(event)} noValidate>
              <span className="rowitem__icon"><Icon name="lock" size={18} /></span>
              <div className="stack gap-3" style={{ minWidth: 0 }}>
                <div className="rowitem__title">Change your password</div>
                <div className="field"><label className="field__label" htmlFor="curPw">Current password</label>
                  <input className="input" id="curPw" type="password" autoComplete="current-password" required value={passwords.current}
                         onChange={(e) => { const v = e.target.value; setPasswords((c) => ({ ...c, current: v })); }} data-testid="admin-password-current" /></div>
                <div className="field"><label className="field__label" htmlFor="newPw">New password</label>
                  <input className="input" id="newPw" type="password" autoComplete="new-password" required value={passwords.next}
                         onChange={(e) => { const v = e.target.value; setPasswords((c) => ({ ...c, next: v })); }} data-testid="admin-password-new" /></div>
                <div className="field"><label className="field__label" htmlFor="confPw">Confirm new password</label>
                  <input className="input" id="confPw" type="password" autoComplete="new-password" required value={passwords.confirm}
                         onChange={(e) => { const v = e.target.value; setPasswords((c) => ({ ...c, confirm: v })); }} data-testid="admin-password-confirm" /></div>
                <div className="row gap-2 wrap">
                  <button className="btn btn--primary btn--sm" type="submit" disabled={busy === "password"} data-testid="admin-password-save">
                    {busy === "password" ? "Saving…" : "Save new password"}
                  </button>
                  <button className="btn btn--ghost btn--sm" type="button" onClick={() => { setChanging(false); setNote(""); }}>Cancel</button>
                </div>
                <p className="t-support">At least 12 characters. You stay signed in here; every other session of this account ends — including the member application, because the password is the same one.</p>
              </div>
            </form>
          ) : (
            <div className="rowitem">
              <span className="rowitem__icon"><Icon name="lock" size={18} /></span>
              <div><div className="rowitem__title">Password</div><div className="rowitem__meta">Change it here with your current one, or have a single-use link emailed to {account.email}.</div></div>
              <span className="row gap-2">
                <button className="btn btn--secondary btn--sm" type="button" onClick={() => { setChanging(true); setNote(""); }} data-testid="admin-open-password">Change password</button>
                <button className="btn btn--ghost btn--sm" type="button" disabled={busy === "link"} onClick={() => void emailResetLink()} data-testid="admin-email-link">
                  {busy === "link" ? "Sending…" : "Email a link"}
                </button>
              </span>
            </div>
          )}

          <div className="rowitem">
            <span className="rowitem__icon"><Icon name="users" size={18} /></span>
            <div style={{ minWidth: 0 }}>
              <div className="rowitem__title">Where you are signed in</div>
              <div className="rowitem__meta" data-testid="admin-sessions">
                {sessions === null ? "Checking…" : describeSessions(sessions)}
              </div>
            </div>
            {/* Offered only when there is something to end: a disabled button
                with nothing to explain it is exactly what the control audit
                forbids, and the line above already says you are alone here. */}
            {sessions && sessions.some((s) => !s.current) ? (
              <button className="btn btn--secondary btn--sm" type="button" data-testid="admin-revoke-others"
                      disabled={busy === "sessions"} onClick={() => void endOtherSessions()}>
                {busy === "sessions" ? "Signing out…" : "Sign out everywhere else"}
              </button>
            ) : <span />}
          </div>

          <div className="rowitem"><span className="rowitem__icon rowitem__icon--off"><Icon name="shield" size={18} /></span><div><div className="rowitem__title">Two-step verification</div><div className="rowitem__meta">Not switched on yet. A second sign-in step with an authenticator app is built for this console and will be switched on before launch. Text-message codes will not be offered.</div></div><Chip label="Ready, not live" tone="info" /></div>
          <div className="rowitem"><span className="rowitem__icon"><Icon name="log-out" size={18} /></span><div><div className="rowitem__title">Sign out</div><div className="rowitem__meta">Ends this console session only; a member session in the same browser stays.</div></div><button className="btn btn--secondary btn--sm" type="button" onClick={() => void session.signOut("admin", "/admin/login?flash=signed-out")}>Sign out</button></div>
        </div></div>
        {note && <div className="card__foot"><p className="t-support" role="status" data-testid="admin-security-note">{note}</p></div>}
      </div>
      {profileOpen && <MemberProfileDrawer onClose={() => setProfileOpen(false)} onCreated={async () => { await session.refresh(); }} />}
    </div>
    <ConsoleAppearanceCard />
    </div>
  );
}

/* Create my member profile (architecture V2 §5.2): the same account gains its
   own member profile. Not impersonation and not a way to see anyone else's
   data; the member application still needs its own sign-in. */
function MemberProfileDrawer({ onClose, onCreated }: { onClose: () => void; onCreated: () => Promise<void> }) {
  const [password, setPassword] = useState("");
  const [understood, setUnderstood] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!understood) { setError("Tick the box to confirm you have read this."); return; }
    setBusy(true); setError("");
    try {
      const result = await createMyMemberProfile(password);
      setDone(result.message);
      setPassword("");
      await onCreated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Your member profile could not be created.");
    } finally { setBusy(false); }
  }

  return (
    <Drawer eyebrow="Your account" title="Create my member profile" onClose={onClose}
            desc="A member profile for you personally, on this same account."
            foot={done ? <button className="btn btn--primary" type="button" onClick={onClose}>Close</button> : <>
              <button className="btn btn--primary" type="submit" form="memberProfileForm" disabled={busy || !understood || !password} data-testid="member-profile-submit">{busy ? "Creating…" : "Create my member profile"}</button>
              <button className="btn btn--ghost" type="button" onClick={onClose}>Cancel</button>
            </>}>
      {done ? (
        <div className="stack gap-3" data-testid="member-profile-done">
          <p>{done}</p>
          <p className="t-support">Your administrator access is unchanged. The two applications stay separate: signing in at <code>/login</code> gives you the member application with your own records; <code>/admin/login</code> gives you this console.</p>
          <Link className="btn btn--secondary" href="/login?next=/app">Go to the member sign-in</Link>
        </div>
      ) : (
        <form id="memberProfileForm" className="stack gap-4" method="post" onSubmit={(event) => void submit(event)}>
          <ul className="t-support" style={{ paddingLeft: 18, margin: 0 }}>
            <li>This creates <b>your own</b> member profile. Anything you record in the member application is your personal health data.</li>
            <li>It is not a way to see or act as any other member, and it gives you nothing in the console you do not already have.</li>
            <li>You keep one account and one password; the member application has its own sign-in at <code>/login</code>.</li>
            <li>Your health records follow the same sharing rules as everyone else&rsquo;s: the console sees them only if you choose to share.</li>
          </ul>
          <label className="row gap-2" style={{ alignItems: "flex-start" }}>
            <input type="checkbox" checked={understood} onChange={(event) => setUnderstood(event.target.checked)} data-testid="member-profile-understood" />
            <span>I understand this creates personal health data about me, and is not impersonation.</span>
          </label>
          <Field id="mpPassword" label="Your current password" hint="Confirms it is really you before anything changes.">
            <input className="input" id="mpPassword" type="password" autoComplete="current-password" required value={password}
                   onChange={(event) => setPassword(event.target.value)} data-testid="member-profile-password" />
          </Field>
          {error && <p className="errorbar" role="alert">{error}</p>}
        </form>
      )}
    </Drawer>
  );
}

function ProductSection() {
  const [saved, setSaved] = useState<SupportDetails | null>(null);
  const [form, setForm] = useState({ support_email: "", support_phone: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    getSupportSettings().then((data) => { setSaved(data); setForm({ support_email: data.support_email, support_phone: data.support_phone }); })
      .catch((reason) => setError(reason instanceof Error ? reason.message : "Settings could not be loaded."));
  }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError(""); setNotice("");
    try {
      const data = await saveSupportSettings(form);
      setSaved(data);
      setForm({ support_email: data.support_email, support_phone: data.support_phone });
      setNotice("Support details saved. The member dashboard's Contact Us card reads them on its next load, and account emails and request replies carry them from now on.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The settings could not be saved.");
    } finally { setBusy(false); }
  }

  return (
    <div className="hgrid" data-testid="settings-product">
      <form className="card" method="post" onSubmit={(event) => void save(event)}>
        {/* Only the places this value actually reaches. It said "and offered on
            the Help page", which it is not: the public Help page carries its own
            approved address in static copy and nothing here changes it. An
            administrator who changed this and believed the public page had
            followed would have been sending people to an unwatched mailbox. */}
        <div className="card__head"><div><h2 className="card__title">Member support</h2><p className="t-support">The address on the member dashboard&rsquo;s Contact Us card, and the one Veye&rsquo;s account emails and request replies tell members to write to. Each new Contact Us message, Help question and Join Beta request is announced to it by email, without what is in it. The public Help page is not changed from here.</p></div></div>
        <div className="card__body stack gap-5">
          {error && <p className="errorbar">{error}</p>}
          {!saved && !error && <p className="loading-row">Loading…</p>}
          {saved && <>
          <div className="field"><label className="field__label" htmlFor="supportEmail">Support email</label><input className="input" id="supportEmail" type="email" required value={form.support_email} onChange={(e) => { const value = e.target.value; setForm((current) => ({ ...current, support_email: value })); }} data-testid="support-email-input" /></div>
          <div className="field"><label className="field__label" htmlFor="supportPhone">Support phone <span className="t-support">(optional)</span></label><input className="input" id="supportPhone" type="tel" value={form.support_phone} onChange={(e) => { const value = e.target.value; setForm((current) => ({ ...current, support_phone: value })); }} maxLength={40} data-testid="support-phone-input" /></div>
          </>}
          {saved?.updated_at && <p className="t-support">Last saved {fmtDate(saved.updated_at)}{saved.updated_by ? ` by ${saved.updated_by}` : ""}.</p>}
          {notice && <p className="t-support" role="status" data-testid="support-saved">{notice}</p>}
        </div>
        <div className="card__foot"><button className="btn btn--primary" type="submit" disabled={busy || !saved} data-testid="support-save">{busy ? "Saving…" : "Save support details"}</button></div>
      </form>
      <div className="card">
        <div className="card__head"><div><h2 className="card__title">Beta defaults</h2><p className="t-support">Behaviour the console could switch once it exists.</p></div></div>
        <div className="card__body card__body--flush"><div className="rows">
          <div className="rowitem"><span className="rowitem__icon"><Icon name="edit" size={18} /></span><div><div className="rowitem__title">Daily health tip</div><div className="rowitem__meta">Written by the team in <Link href="/admin/content?group=member_copy">Content → Member copy</Link> (key <code>daily_health_tip</code>), or by AI: choose in <a href="#daily-tip">Daily health tip</a> below. The dashboard shows the published text.</div></div><Chip label="Switch" tone="live" /></div>
          <div className="rowitem"><span className="rowitem__icon rowitem__icon--off"><Icon name="bell" size={18} /></span><div><div className="rowitem__title">Tracker reminders</div><div className="rowitem__meta">No reminder is sent yet; members see the same &ldquo;not connected&rdquo; note in their Settings. A switch will appear here with the reminder release.</div></div><Chip label="Not built" tone="draft" /></div>
          <div className="rowitem"><span className="rowitem__icon"><Icon name="sprout" size={18} /></span><div><div className="rowitem__title">Companion review queue</div><div className="rowitem__meta">Sensitive replies are held for review in <Link href="/admin/companion/settings">Companion → Settings</Link>, where Sprout&rsquo;s wording and topic rules live.</div></div><Chip label="Companion" tone="live" /></div>
        </div></div>
      </div>
      <div id="daily-tip" style={{ gridColumn: "1 / -1" }}><DailyTipCard /></div>
      <PrivacyProspectsCard />
      <HealthSharingCard />
    </div>
  );
}

function FeaturesSection() {
  const [rows, setRows] = useState<FeatureState[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { getFeatureStates().then(setRows).catch((reason) => setError(reason instanceof Error ? reason.message : "Feature states could not be loaded.")); }, []);
  return (
    <div className="card" data-testid="settings-features">
      <div className="card__head"><div><h2 className="card__title">Feature states</h2><p className="t-support">Derived from what is built and what the client has supplied — there is no switch here.</p></div></div>
      <div className="card__body card__body--flush">
        {error && <p className="errorbar">{error}</p>}
        {!rows && !error && <p className="loading-row">Loading…</p>}
        {rows && (
          <div className="table-wrap"><table className="table table--rows">
            <thead className="sr-only"><tr><th scope="col">Area</th><th scope="col">State</th><th scope="col">Note</th></tr></thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <td><div className="cell-primary">{row.label}</div></td>
                  <td style={{ whiteSpace: "nowrap" }}><Chip label={row.state_label} tone={STATE_TONE[row.state]} /></td>
                  <td className="t-support">{row.note}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
      </div>
    </div>
  );
}

/* Administrators — the page the admin audit asks for: name, email, invitation
   status, last active, account status, and the four actions. Deliberately no
   role column, no team column and no permission editor: there is one
   administrator capability and every row has it. */
function AdministratorsSection() {
  const [page, setPage] = useState<AdministratorsPage | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [inviting, setInviting] = useState(false);
  const [form, setForm] = useState({ first_name: "", last_name: "", email: "" });
  const [formError, setFormError] = useState("");

  const [activity, setActivity] = useState<AccountActivity[] | null>(null);

  const load = () => Promise.all([
    listAdministrators().then(setPage),
    listAccountActivity(8).then(setActivity).catch(() => setActivity(null)),
  ]).then(() => undefined)
    .catch((reason) => setError(reason instanceof Error ? reason.message : "Administrators could not be loaded."));
  useEffect(() => { void load(); }, []);

  async function invite(event: FormEvent) {
    event.preventDefault();
    setBusy("invite"); setFormError("");
    try {
      const result = await inviteAdministrator({ ...form, email: form.email.trim() });
      setInviting(false);
      setForm({ first_name: "", last_name: "", email: "" });
      setNotice(result.delivery && result.delivery.status !== "sent"
        ? `${result.row.email} was added, but the invitation email could not be sent: ${result.delivery.detail ?? "mail service unavailable"}.`
        : `An invitation has been emailed to ${result.row.email}. It works once and expires in 72 hours.`);
      await load();
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : "That invitation could not be sent.");
    } finally { setBusy(null); }
  }

  async function act(row: AdministratorRow, action: AdminAction) {
    const confirms: Partial<Record<AdminAction, Question>> = {
      "revoke-invitation": { title: `Withdraw the invitation for ${row.email}?`, text: "The link stops working immediately.", confirm: "Withdraw", cancel: "Keep it", danger: true },
      deactivate: { title: `Deactivate ${row.name}?`, text: "They are signed out at once and cannot sign in again until reactivated.", confirm: "Deactivate", danger: true },
    };
    const question = confirms[action];
    if (question && !(await ask(question))) return;
    setBusy(`${row.user_id}:${action}`); setNotice(""); setError("");
    try {
      const result = await administratorAction(row.user_id, action);
      const messages: Record<AdminAction, string> = {
        resend: `A fresh invitation has been emailed to ${row.email}.`,
        "revoke-invitation": `The invitation for ${row.email} has been withdrawn.`,
        deactivate: `${row.name} has been deactivated and signed out.`,
        reactivate: `${row.name} can use the console again.`,
      };
      setNotice(result.delivery && result.delivery.status !== "sent" && action === "resend"
        ? `The invitation could not be sent: ${result.delivery.detail ?? "mail service unavailable"}.`
        : messages[action]);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That action could not be completed.");
    } finally { setBusy(null); }
  }

  return (
    <div className="card" data-testid="settings-administrators">
      <div className="card__head">
        <div>
          <h2 className="card__title">Administrators</h2>
          <p className="t-support">
            Everyone who can open this console. Administrator access is provisioned here — there is no sign-up for it —
            and every administrator has exactly the same console.
          </p>
        </div>
        <button className="btn btn--primary btn--sm" type="button" onClick={() => { setInviting(true); setFormError(""); }} data-testid="invite-admin">
          Invite administrator
        </button>
      </div>
      <div className="card__body card__body--flush">
        {error && <p className="errorbar">{error}</p>}
        {notice && <p className="t-support" role="status" style={{ padding: "12px 20px 0" }} data-testid="admins-notice">{notice}</p>}
        {!page && !error && <p className="loading-row">Loading…</p>}
        {page && (
          <>
            <div className="minirow" style={{ padding: "var(--s-4) var(--s-5) 0" }} data-testid="admins-counts">
              <div className="mini"><span className="mini__n">{page.total}</span><span className="mini__l">Administrators</span></div>
              <div className="mini"><span className="mini__n">{page.active}</span><span className="mini__l">Active</span></div>
              <div className="mini"><span className="mini__n">{page.pending}</span><span className="mini__l">Invitation pending</span></div>
            </div>
            <div className="table-wrap"><table className="table table--rows" data-testid="admins-table">
              <thead><tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Invitation</th>
                <th scope="col" data-col-priority="medium">Last active</th>
                <th scope="col">Account</th>
                <th scope="col"><span className="sr-only">Actions</span></th>
              </tr></thead>
              <tbody>
                {page.rows.map((row) => (
                  <tr key={row.user_id}>
                    <td>
                      <div className="person">
                        {row.photo_version
                          ? <span className="avatar avatar--sm avatar--photo"><img src={administratorPhotoUrl(row.user_id, row.photo_version)} alt="" crossOrigin="use-credentials" /></span>
                          : <span className="avatar avatar--sm">{initialsOf(row.name)}</span>}
                        <div style={{ minWidth: 0 }}>
                          <div className="cell-primary">{row.name}{row.is_self && <span className="tag" style={{ marginLeft: 8 }}>you</span>}</div>
                          {row.also_member && <div className="cell-sub">Also a Veye member</div>}
                        </div>
                      </div>
                    </td>
                    {/* .cell-sub is display:block; on the <td> itself it took the cell out of
                        the table row and broke the row borders. */}
                    <td><span className="cell-sub">{row.email}</span></td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <Chip label={INVITATION_LABELS[row.invitation_status]} tone={INVITATION_TONES[row.invitation_status]} />
                      {row.invited_at && row.invitation_status !== "accepted" && <div className="cell-sub">Sent {fmtDate(row.invited_at)}{row.invited_by ? ` by ${row.invited_by}` : ""}</div>}
                      {row.accepted_at && <div className="cell-sub">Accepted {fmtDate(row.accepted_at)}</div>}
                    </td>
                    <td data-col-priority="medium">
                      {row.last_active_at ? fmtDate(row.last_active_at) : <span className="t-muted">Never</span>}
                      {/* Sessions that have not expired or been ended, not people active this minute (human test C21, 26 Dec 2026). */}
                      {row.active_sessions > 0 && <div className="cell-sub">{row.active_sessions} open session{row.active_sessions === 1 ? "" : "s"}</div>}
                    </td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <Chip label={row.is_active ? "Active" : "Deactivated"} tone={row.is_active ? "live" : "archived"} />
                      {!row.is_active && row.deactivated_at && <div className="cell-sub">{fmtDate(row.deactivated_at)}</div>}
                    </td>
                    <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                      {row.invitation_status === "pending" || row.invitation_status === "expired" ? (
                        <>
                          <button className="btn btn--secondary btn--sm" type="button" disabled={busy !== null || !row.is_active}
                                  onClick={() => void act(row, "resend")} data-testid={`resend-${row.email}`}>
                            {busy === `${row.user_id}:resend` ? "Sending…" : "Resend"}
                          </button>{" "}
                          <button className="btn btn--ghost btn--sm" type="button" disabled={busy !== null || row.is_self}
                                  onClick={() => void act(row, "revoke-invitation")} data-testid={`revoke-${row.email}`}>
                            Withdraw
                          </button>
                        </>
                      ) : row.is_active ? (
                        <button className="btn btn--danger-quiet btn--sm" type="button" disabled={busy !== null || row.is_self}
                                title={row.is_self ? "You cannot deactivate your own account" : undefined}
                                onClick={() => void act(row, "deactivate")} data-testid={`deactivate-${row.email}`}>
                          {busy === `${row.user_id}:deactivate` ? "Working…" : "Deactivate"}
                        </button>
                      ) : (
                        <button className="btn btn--secondary btn--sm" type="button" disabled={busy !== null}
                                onClick={() => void act(row, "reactivate")} data-testid={`reactivate-${row.email}`}>
                          {busy === `${row.user_id}:reactivate` ? "Working…" : "Reactivate"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          </>
        )}
      </div>
      {activity && activity.length > 0 && (
        <div className="card__body card__body--flush" data-testid="admins-activity">
          <div className="t-eyebrow" style={{ padding: "16px 20px 0" }}>Recent access changes</div>
          <div className="rows">
            {activity.map((row) => (
              <div className="rowitem" key={row.id}>
                <span className="rowitem__icon"><Icon name="shield" size={18} /></span>
                <div style={{ minWidth: 0 }}>
                  <div className="rowitem__title">{row.label}</div>
                  <div className="rowitem__meta">{row.email ?? "an account"} · by {row.actor_name}</div>
                </div>
                <span className="t-support" style={{ whiteSpace: "nowrap" }}>{fmtDate(row.at)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="card__foot">
        <span className="t-support">
          An invitation link works once and expires in 72 hours. Nobody can deactivate their own account, and the last
          active administrator cannot be deactivated — the console can never be left without a way in. Every action
          here is recorded above and in the full audit log.
        </span>
      </div>

      {inviting && (
        <Drawer eyebrow="Administrators" title="Invite an administrator"
                desc="They receive a single-use link, choose their own password, and then sign in at /admin/login. You never see or set it."
                onClose={() => setInviting(false)}
                foot={<>
                  <button className="btn btn--primary" type="submit" form="inviteAdminForm" disabled={busy === "invite"} data-testid="invite-send">
                    {busy === "invite" ? "Sending…" : "Send invitation"}
                  </button>
                  <button className="btn btn--ghost" type="button" onClick={() => setInviting(false)}>Cancel</button>
                  {formError && <span className="field__error" style={{ marginLeft: "auto" }}>{formError}</span>}
                </>}>
          <form id="inviteAdminForm" className="stack gap-4" method="post" onSubmit={(event) => void invite(event)}>
            <Field id="invFirst" label="First name">
              <input className="input" id="invFirst" required maxLength={120} value={form.first_name}
                     onChange={(e) => { const v = e.target.value; setForm((c) => ({ ...c, first_name: v })); }} data-testid="invite-first-name" />
            </Field>
            <Field id="invLast" label="Last name" hint="Optional">
              <input className="input" id="invLast" maxLength={120} value={form.last_name}
                     onChange={(e) => { const v = e.target.value; setForm((c) => ({ ...c, last_name: v })); }} data-testid="invite-last-name" />
            </Field>
            <Field id="invEmail" label="Email address" hint="The invitation is sent here; it becomes their sign-in address.">
              <input className="input" id="invEmail" type="email" required value={form.email}
                     onChange={(e) => { const v = e.target.value; setForm((c) => ({ ...c, email: v })); }} data-testid="invite-email" />
            </Field>
            <p className="t-support">
              Inviting someone who already has a Veye member account adds console access to that same account. They keep
              one password and sign in through whichever door they need.
            </p>
          </form>
        </Drawer>
      )}
    </div>
  );
}

/** A one-line summary of where this account is signed in. Counts, not a list:
 *  a long-lived account accumulates sessions and naming each one is noise. */
function describeSessions(rows: ConsoleSession[]): string {
  if (rows.length <= 1) return "This console session only.";
  const others = rows.filter((row) => !row.current);
  const consoles = others.filter((row) => row.portal === "admin").length;
  const members = others.length - consoles;
  const parts: string[] = [];
  if (consoles) parts.push(`${consoles} other console ${consoles === 1 ? "session" : "sessions"}`);
  if (members) parts.push(`${members} member application ${members === 1 ? "session" : "sessions"}`);
  return `${rows.length} sessions in all: this one, plus ${parts.join(" and ")}.`;
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/);
  return `${parts[0]?.[0] ?? ""}${parts.length > 1 ? parts[parts.length - 1][0] : ""}`.toUpperCase() || "?";
}
