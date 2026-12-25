"use client";

import { usePathname } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { useSession } from "@/components/session";
import { APPEARANCE_CHOICES, applyAppearance, cacheAppearance, cachedAppearance, isAppearance, type Appearance, type AppearancePortal } from "@/lib/appearance";
import { updateMyConsoleAppearance } from "@/lib/admin-console-api";
import { updateAppearance } from "@/lib/member-api";

/* Keeps <html data-theme> right as the person moves about and as the account
   answers. The inline script in <head> drew the first paint from this
   browser's cache; here the cache is checked against the account (/auth/me),
   and every in-page navigation is drawn by the same rule. */
export function AppearanceSync() {
  const pathname = usePathname();
  const { member, admin } = useSession();
  const memberChoice = member?.appearance;
  const adminChoice = admin?.appearance;

  useEffect(() => { applyAppearance(); }, [pathname]);
  useEffect(() => { if (isAppearance(memberChoice)) cacheAppearance("member", memberChoice); }, [memberChoice]);
  useEffect(() => { if (isAppearance(adminChoice)) cacheAppearance("admin", adminChoice); }, [adminChoice]);
  return null;
}

const SAVE: Record<AppearancePortal, (value: Appearance) => Promise<unknown>> = {
  member: updateAppearance,
  admin: updateMyConsoleAppearance,
};

/** The three choices, saved on the signed-in account of ONE portal. The page
 *  changes at once; if the account refuses, it changes back and says so. */
function useAppearanceChoice(portal: AppearancePortal) {
  const session = useSession();
  const account = portal === "admin" ? session.admin : session.member;
  const saved = isAppearance(account?.appearance) ? account.appearance : cachedAppearance(portal);
  const [value, setValue] = useState<Appearance>(saved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (!busy) setValue(saved); }, [saved, busy]);

  async function choose(next: Appearance) {
    if (next === value) return;
    const before = value;
    setValue(next); setError(""); setBusy(true);
    cacheAppearance(portal, next, true);
    try {
      await SAVE[portal](next);
      // A dual-access person has one choice: the other portal's cache follows.
      const other: AppearancePortal = portal === "admin" ? "member" : "admin";
      const otherAccount = other === "admin" ? session.admin : session.member;
      if (otherAccount && otherAccount.id === account?.id) cacheAppearance(other, next);
      await session.refresh();
    } catch (reason) {
      setValue(before);
      cacheAppearance(portal, before, true);
      setError(reason instanceof Error ? reason.message : "Your appearance could not be saved. Please try again.");
    } finally {
      setBusy(false);
    }
  }
  return { value, busy, error, choose };
}

/** Member Settings: a card in the member app's own style. */
export function MemberAppearanceCard({ mark }: { mark: string }) {
  const { value, busy, error, choose } = useAppearanceChoice("member");
  const name = useId();
  return (
    <section className="settings-card fade-in d2" data-testid="settings-appearance">
      <div className="settings-card__head"><div><span className="settings-kicker">Preferences</span><h2>Appearance</h2></div><span className="settings-card__mark">{mark}</span></div>
      <fieldset className="settings-appearance" aria-describedby={`${name}-help`}>
        <legend className="sr-only">Appearance</legend>
        {APPEARANCE_CHOICES.map((choice) => (
          <label key={choice.value} className="settings-appearance__opt">
            <input type="radio" name={name} value={choice.value} checked={value === choice.value} aria-disabled={busy || undefined}
                   onChange={() => void choose(choice.value)} data-testid={`appearance-${choice.value}`} />
            <span className="settings-appearance__face"><b>{choice.label}</b><small>{choice.note}</small></span>
          </label>
        ))}
      </fieldset>
      <p className="settings-help" id={`${name}-help`}>Saved to your account, so it follows you to any device you sign in on.</p>
      {error && <p className="settings-help settings-note" role="alert" data-testid="appearance-error">{error}</p>}
    </section>
  );
}

/** Console Settings → Your account: the console's own segmented radios. */
export function ConsoleAppearanceCard() {
  const { value, busy, error, choose } = useAppearanceChoice("admin");
  const name = useId();
  return (
    <div className="card" data-testid="settings-admin-appearance">
      <div className="card__body">
        <fieldset className="dset">
          <legend className="dset__legend">Appearance</legend>
          <p className="dset__desc">Saved to your account. If you also use the member application, it changes there too.</p>
          <div className="segbar">
            {APPEARANCE_CHOICES.map((choice) => (
              <label key={choice.value} className="segbar__opt">
                <input type="radio" name={name} value={choice.value} checked={value === choice.value} aria-disabled={busy || undefined}
                       onChange={() => void choose(choice.value)} data-testid={`appearance-${choice.value}`} />
                <span className="segbar__face"><span className="segbar__label">{choice.label}</span><span className="segbar__note">{choice.note}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        {error && <p className="errorbar" role="alert" data-testid="appearance-error">{error}</p>}
      </div>
    </div>
  );
}
