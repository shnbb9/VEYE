/* Appearance: Light, Dark or Match device (owner, 25 Dec 2026).

   The choice is saved on the account (one per account, so a dual-access person
   sees the same in the member app and the console) and cached in this browser,
   so the next page is drawn right before it is painted and then checked
   against the account.

   Which pages it applies to:
     - the member app (/app/*) and the console (/admin/*): the account's choice;
     - pages before anybody is signed in (sign-in, sign-up, reset, invitation,
       the assessment): the device's own setting, as there is no account yet;
     - the approved marketing pages (/, /about, /help, /pricing, /privacy,
       /terms, /why-veye): always light. They have no dark design.

   `APPEARANCE_BOOT` is the one implementation of that rule. It runs inline in
   <head> on every full page load (app/layout.tsx) and installs
   `window.__veyeAppearance`, which the browser code below calls on every
   in-page navigation and every change. `tests/appearance.test.js` runs it. */

export type Appearance = "light" | "dark" | "device";
export type AppearancePortal = "member" | "admin";

export const APPEARANCE_CHOICES: readonly { value: Appearance; label: string; note: string }[] = [
  { value: "light", label: "Light", note: "Light backgrounds, dark text." },
  { value: "dark", label: "Dark", note: "Dark backgrounds, light text." },
  { value: "device", label: "Match device", note: "Follows this device's own setting." },
];

export const APPEARANCE_KEYS: Record<AppearancePortal, string> = {
  member: "veye-appearance-member",
  admin: "veye-appearance-admin",
};

export const isAppearance = (value: unknown): value is Appearance => value === "light" || value === "dark" || value === "device";

export const APPEARANCE_BOOT = `(function(){
var K={member:"${APPEARANCE_KEYS.member}",admin:"${APPEARANCE_KEYS.admin}"};
var mq=null;try{mq=window.matchMedia("(prefers-color-scheme: dark)")}catch(e){}
function surface(p){p=p||"/";
if(p==="/"||/^\\/(about|help|pricing|privacy|terms|why-veye)(\\/|$)/.test(p))return "fixed";
if(/^\\/app(\\/|$)/.test(p))return "member";
if(/^\\/admin\\/(login|accept-invitation)(\\/|$)/.test(p))return "device";
if(/^\\/admin(\\/|$)/.test(p))return "admin";
return "device"}
function stored(s){try{var v=localStorage.getItem(K[s]);if(v==="light"||v==="dark"||v==="device")return v}catch(e){}return "device"}
function apply(){var s=surface(location.pathname);
var c=s==="fixed"?"light":s==="device"?"device":stored(s);
var t=c==="device"?(mq&&mq.matches?"dark":"light"):c;
var d=document.documentElement;
d.setAttribute("data-appearance",c);d.setAttribute("data-theme",t);d.setAttribute("data-theme-surface",s==="fixed"?"fixed":"themed");
return t}
apply();
if(mq){if(mq.addEventListener)mq.addEventListener("change",apply);else if(mq.addListener)mq.addListener(apply)}
window.addEventListener("storage",function(e){if(!e.key||e.key===K.member||e.key===K.admin)apply()});
window.__veyeAppearance={apply:apply,surface:surface,keys:K};
})();`;

type BootApi = { apply: () => "light" | "dark"; surface: (path: string) => "fixed" | "device" | AppearancePortal };

function boot(): BootApi | null {
  if (typeof window === "undefined") return null;
  return (window as unknown as { __veyeAppearance?: BootApi }).__veyeAppearance ?? null;
}

/** Draw the current page as its rule says (after a navigation or a change). */
export function applyAppearance(): void {
  boot()?.apply();
}

/** What this browser last knew of the account's choice for one portal. */
export function cachedAppearance(portal: AppearancePortal): Appearance {
  try {
    const value = window.localStorage.getItem(APPEARANCE_KEYS[portal]);
    return isAppearance(value) ? value : "device";
  } catch {
    return "device";
  }
}

/** Keep the account's choice in this browser and redraw. `fade` lets the
 *  colours change over 160 ms (never under reduced motion, never layout). */
export function cacheAppearance(portal: AppearancePortal, value: Appearance, fade = false): void {
  try {
    if (window.localStorage.getItem(APPEARANCE_KEYS[portal]) === value && !fade) { applyAppearance(); return; }
    window.localStorage.setItem(APPEARANCE_KEYS[portal], value);
  } catch { /* storage refused: the page still follows the account for this visit */ }
  if (fade) fadeColours();
  applyAppearance();
}

let fadeTimer: ReturnType<typeof setTimeout> | null = null;

function fadeColours(): void {
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  const root = document.documentElement;
  root.classList.add("theme-changing");
  if (fadeTimer) clearTimeout(fadeTimer);
  fadeTimer = setTimeout(() => { root.classList.remove("theme-changing"); fadeTimer = null; }, 220);
}
