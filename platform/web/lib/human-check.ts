import { ApiError, apiJson } from "@/lib/api";

/* The "are you human" check on the public forms: Cloudflare Turnstile.

   Off until the API has both keys. The API is asked when a form is on screen,
   because one web image goes to every environment; when it answers "no key"
   nothing else happens: no script, nothing sent to Cloudflare, nothing drawn.
   It also answers "no key" to anybody who is signed in.

   On, most people see nothing: Cloudflare looks at the browser and hands over a
   token, and only asks for a tick when it is unsure. The form stays usable
   throughout. A token is good for one submission and five minutes, so a new one
   is fetched after every attempt and whenever one runs out; what was typed is
   not touched.

   The page never decides that somebody may pass. If Cloudflare's part did not
   load it says so, and the API finds out for itself whether Cloudflare is down
   (api/app/human_check/guard.py). */

export type HumanHeaders = Record<string, string>;
export const HUMAN_CHECK_HEADER = "X-Veye-Human-Check";
export const NOT_LOADED = "not-loaded";
export const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
/** How long a submission waits for the check before it goes without. */
export const LONGEST_WAIT_MS = 10_000;

const PLEASE_TICK = "Please tick the box to show that you are a person.";

type Turnstile = {
  render: (host: HTMLElement, options: Record<string, unknown>) => string | undefined;
  reset: (id: string) => void;
  remove: (id: string) => void;
};
const turnstile = () => (window as unknown as { turnstile?: Turnstile }).turnstile;

/** Cloudflare is waiting for the person, and they pressed the form's button. */
export class HumanCheckWaiting extends Error {}

/** The submission stopped at this check, whichever side said so. */
export const humanCheckRefused = (reason: unknown): boolean =>
  reason instanceof HumanCheckWaiting || (reason instanceof ApiError && reason.code === "human_check");

let loading: Promise<void> | null = null;

/** The script, once per page however many forms ask. A failed or endless load
 *  is forgotten, so that the next attempt tries again. */
function loadScript(): Promise<void> {
  if (turnstile()) return Promise.resolve();
  loading ??= new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    const failed = () => { clearTimeout(timer); loading = null; script.remove(); reject(new Error("The check did not load.")); };
    const timer = setTimeout(failed, LONGEST_WAIT_MS);
    script.src = TURNSTILE_SCRIPT;
    script.async = true;
    script.onload = () => { if (!turnstile()) { failed(); return; } clearTimeout(timer); loading = null; resolve(); };
    script.onerror = failed;
    document.head.appendChild(script);
  });
  return loading;
}

export type HumanCheck = {
  /** The header to send with a submission; empty when there is no check. Waits
   *  a little for a token that is still on its way. */
  headers: () => Promise<HumanHeaders>;
  /** After an attempt, whatever came of it: a token is used once. */
  renew: () => void;
  stop: () => void;
};

/** Starts the check in `host`, an empty hidden element inside the form. */
export function startHumanCheck(host: HTMLElement): HumanCheck {
  // "off": no check here. "failed": Cloudflare's part did not load.
  let state: "starting" | "off" | "running" | "failed" = "starting";
  let token: string | null = null;
  let widget: string | null = null;
  let asking = false;      // Cloudflare wants a tick
  let stopped = false;
  let waiting: (() => void)[] = [];

  const ask = document.createElement("p");
  ask.className = "human-check__ask";
  ask.setAttribute("role", "status");
  const frame = document.createElement("div");

  const changed = () => { const all = waiting; waiting = []; all.forEach((go) => go()); };
  const nextChange = (ms: number) => new Promise<void>((go) => { waiting.push(go); setTimeout(go, ms); });
  const setAsking = (now: boolean) => {
    asking = now;
    ask.hidden = !now;
    ask.textContent = now ? PLEASE_TICK : "";
  };

  const begin = async () => {
    state = "starting";
    let key: string | null = null;
    try {
      key = (await apiJson<{ site_key: string | null }>("/api/v1/human-check")).site_key;
    } catch { /* unknown is treated as off: the API still has the last word, and says what to do */ }
    if (stopped) return;
    if (!key) { state = "off"; changed(); return; }
    try {
      await loadScript();
      if (stopped) return;
      host.setAttribute("role", "group");
      host.setAttribute("aria-label", "Check that you are a person");
      host.replaceChildren(ask, frame);
      setAsking(false);
      host.hidden = false;
      widget = turnstile()!.render(frame, {
        sitekey: key,
        theme: document.documentElement.dataset.theme === "dark" ? "dark" : "light",
        // The wide box needs 300px; a narrow phone's dialog has less.
        size: host.clientWidth > 0 && host.clientWidth < 300 ? "compact" : "flexible",
        appearance: "interaction-only",
        "response-field": false,
        "refresh-expired": "auto",
        callback: (given: string) => { token = given; state = "running"; setAsking(false); changed(); },
        "expired-callback": () => { token = null; },
        "before-interactive-callback": () => { setAsking(true); changed(); },
        "after-interactive-callback": () => { setAsking(false); },
        // It keeps trying by itself; true says the page has taken note.
        "error-callback": () => { token = null; state = "failed"; setAsking(false); changed(); return true; },
        "unsupported-callback": () => { state = "failed"; changed(); },
      }) ?? null;
      if (widget === null) state = "failed";
      else if (state === "starting") state = "running";
    } catch {
      state = "failed";
    }
    changed();
  };
  void begin();

  return {
    async headers(): Promise<HumanHeaders> {
      const until = Date.now() + LONGEST_WAIT_MS;
      while (!token && !asking && !stopped && (state === "starting" || state === "running") && Date.now() < until) {
        await nextChange(until - Date.now());
      }
      if (token) {
        const once = token;
        token = null;
        return { [HUMAN_CHECK_HEADER]: once };
      }
      if (state === "off" || stopped) return {};
      if (asking) throw new HumanCheckWaiting(`${PLEASE_TICK} Then try again.`);
      return { [HUMAN_CHECK_HEADER]: NOT_LOADED };
    },
    renew() {
      if (stopped || state === "off" || state === "starting") return;
      if (widget === null) { void begin(); return; }
      // The person has not answered yet: leave their box where it is.
      if (asking) return;
      token = null;
      state = "running";
      try { turnstile()?.reset(widget); } catch { state = "failed"; }
    },
    stop() {
      stopped = true;
      token = null;
      if (widget !== null) { try { turnstile()?.remove(widget); } catch { /* already gone */ } }
      widget = null;
      host.replaceChildren();
      changed();
    },
  };
}

/** One submission with the check, if there is one, and a fresh token for the
 *  next one whatever came of it. */
export async function sendWithHumanCheck<T>(check: HumanCheck | null, send: (headers: HumanHeaders) => Promise<T>): Promise<T> {
  if (!check) return send({});
  const headers = await check.headers();
  try {
    return await send(headers);
  } finally {
    check.renew();
  }
}
