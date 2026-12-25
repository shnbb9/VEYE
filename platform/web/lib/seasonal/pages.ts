/* Which screens carry the seasonal look, and which parts of each screen it may
   touch. This is the only file that knows Veye's class names. It reads the
   page; it never changes a word, a control or a React element's attributes. */

import type { Look, Place, SeasonView } from "./settings";

/** full: snow may fall and be played with. calm: a still trim, for pages people
 *  work on. off: nothing at all. */
export type Level = "full" | "calm" | "off";

/* Anything not named here stays plain, so a new screen starts without the look
   and somebody decides. Sign-in, sign-up, the assessment, saved results, Mood,
   My Progress, sharing requests, the Food Diary's forms, Sprout's chat and a
   member's record in the console are left out on purpose. */
const LEVELS: [RegExp, Place, Level][] = [
  [/^\/$/, "site", "full"],
  [/^\/(why-veye|about|help|pricing)$/, "site", "full"],
  [/^\/(terms|privacy)$/, "site", "calm"],
  [/^\/app$/, "portal", "full"],
  [/^\/app\/(food-choices|supplements|fitness|mindfulness|resources)$/, "portal", "full"],
  [/^\/app\/(meal-planning|settings)$/, "portal", "calm"],
  [/^\/admin$/, "console", "full"],
  [/^\/admin\/(care|content|insights|finance|requests|settings|members)$/, "console", "calm"],
  [/^\/admin\/care\/fitness-library$/, "console", "calm"],
  [/^\/admin\/companion\/(knowledge-sources|settings|settings\/guided-experiences)$/, "console", "calm"],
];

export function placeOf(path: string): Place | null {
  if (path === "/admin/login" || path === "/admin/accept-invitation") return null;
  if (path === "/admin" || path.startsWith("/admin/")) return "console";
  if (path === "/app" || path.startsWith("/app/")) return "portal";
  return LEVELS.find(([pattern]) => pattern.test(path))?.[1] ?? null;
}

export function levelOf(path: string): Level {
  const clean = path.length > 1 ? path.replace(/\/+$/, "") : path;
  return LEVELS.find(([pattern]) => pattern.test(clean))?.[2] ?? "off";
}

export type SceneKind = "wide" | "welcome" | "rail";
/** `man` is where a snowman would like to stand on it, as a share of its width (-1: near its right end).
 *  `foot`: the snow lies along its lower edge. */
export type Ledge = { el: HTMLElement; man?: number; foot?: boolean };
export type PageParts = {
  /** Holds the snow, so the browser scrolls it together with the cards. */
  host: HTMLElement;
  /** The area snow may fall in, and the bar it starts under. */
  field: HTMLElement;
  header: HTMLElement | null;
  ledges: Ledge[];
  /** Cards and controls: everything passes behind them. */
  solid: HTMLElement[];
  /** Words straight on the page: snow fades before it reaches them. */
  words: HTMLElement[];
  /** The same for words that are part of a picture: where in it they are, as shares of its size. */
  painted: { el: HTMLElement; x: number; y: number; w: number; h: number }[];
  scenes: { el: HTMLElement; kind: SceneKind }[];
};

const LEDGES: Record<Place, string> = {
  // "How it works" is not here: its cards and step lines stay clear.
  site: ".conditions, .page-banner, .band--assess, .band--cta, .review-card, .help-ask, .help-contact, .plans-soon, .footer",
  portal: ".card, .activity-card, .tracker-card, .fc-card-tile, .fc-card, .day-card, .days-empty, .fit-rec, .fit-card, .sup-card, .res-card, .res-feature, .mind-card, .settings-card",
  console: ".lead, .kpis, .card, .metrics, .table-wrap",
};
/** A picture across the page: snow lies along its foot, as if on a sill, and may fall over it. */
const SILLS = ".page-banner";
/** Drawn boxes that are neither cards nor controls, and still have to stay clear. */
const CLEAR = ".howto, .hero-stat, .stat, .faq__item";
/** Where the snowman would like to stand; anywhere free will do. */
const STAND: Record<Place, [string, number?][]> = {
  site: [[".conditions", 0.405], [SILLS, 0.42], [".footer"]],
  portal: [[".beta-card"]],
  console: [[".lead"]],
};
const CONTROLS = "a, button, input, select, textarea, label, summary, video, iframe, table, [role=button], [role=tab], [tabindex]";
const WORDS = "h1, h2, h3, h4, p, li, dt, dd, .page__desc, .breadcrumb, .subnav";
const MOST_LEDGES = 14, MOST_PARTS = 220;

const outermost = (list: HTMLElement[]) => list.filter((el) => !list.some((other) => other !== el && other.contains(el)));

/** The parts of the page in front of us, or null while its shell is not there yet. */
export function readPage(doc: Document, place: Place): PageParts | null {
  const one = (selector: string) => doc.querySelector<HTMLElement>(selector);
  const host = place === "site" ? one(".public-site") : place === "portal" ? one(".app > .main") : doc.body;
  const field = place === "site" ? host : place === "portal" ? host : one(".app > .main");
  const area = place === "site" ? host : place === "portal" ? one(".main > .content") : one("#main-content");
  if (!host || !field || !area) return null;
  const header = place === "site" ? one(".public-site > .nav") : place === "portal" ? one(".top-strip") : one(".main > .topbar");
  const mine = (el: Element) => el.closest(".ws") !== null || header?.contains(el);
  const all = (selector: string, root: HTMLElement = area) => [...root.querySelectorAll<HTMLElement>(selector)].filter((el) => !mine(el));

  const found = all(LEDGES[place]), sills = found.filter((el) => el.matches(SILLS));
  const shelves = [...sills, ...outermost(found.filter((el) => !sills.includes(el)))].slice(0, MOST_LEDGES);
  const wanted = STAND[place].map(([selector, at]) => ({ el: shelves.find((el) => el.matches(selector)), at })).find((one) => one.el);
  const stand = wanted?.el ?? shelves[0];
  const ledges = shelves.map((el): Ledge => ({ el, foot: sills.includes(el), ...(el === stand ? { man: wanted?.at ?? -1 } : {}) }));

  // Groups such as the console's figures are a ledge whose own children are the cards.
  const cards = shelves.filter((el) => !sills.includes(el)).flatMap((el) => (el.matches(".kpis, .metrics") ? [...el.children] as HTMLElement[] : [el]));
  const loose = outermost(all(`${CONTROLS}, ${CLEAR}`).filter((el) => !cards.some((card) => card.contains(el))));
  const bar = place === "portal" ? all(".topbar-actions, .topbar-actions > *", host) : [];
  const solid = [...cards, ...loose, ...bar].slice(0, MOST_PARTS);
  const words = outermost(all(WORDS).filter((el) => !solid.some((card) => card.contains(el)))).slice(0, MOST_PARTS);
  // The title and the opening lines of each public page are drawn into its banner.
  const painted = sills.map((el) => ({ el, x: 0.07, y: 0.25, w: 0.24, h: 0.55 }));
  return { host, field, header, ledges, solid, words, painted, scenes: [] };
}

/* "Snow day" needs somewhere to draw its hills. On the home page that is a
   strip between the hero and the conditions; on the dashboard it is the empty
   space behind the greeting; in the console it is the foot of the menu. Other
   pages keep to a snowman and two small firs on one card. The elements are
   ours, are hidden from assistive technology, and leave with the look. */
export function placeScenes(doc: Document, view: SeasonView, path: string): PageParts["scenes"] {
  if (view.season === "off" || view.look !== ("day" satisfies Look)) return [];
  const add = (kind: SceneKind, place: (el: HTMLElement) => void) => {
    const el = doc.createElement("div");
    el.className = `ws ws-scene ws-scene--${kind}`;
    el.setAttribute("aria-hidden", "true");
    place(el);
    return { el, kind };
  };
  if (view.place === "site" && path === "/") {
    const hero = doc.querySelector(".public-site .hero");
    return hero ? [add("wide", (el) => hero.after(el))] : [];
  }
  if (view.place === "portal" && path === "/app") {
    const main = doc.querySelector(".app > .main");
    // A phone has no empty space behind the greeting, so it gets the one card instead.
    return main && main.getBoundingClientRect().width >= 620 ? [add("welcome", (el) => main.append(el))] : [];
  }
  if (view.place === "console") {
    const rail = doc.querySelector(".app > .rail");
    return rail ? [add("rail", (el) => rail.append(el))] : [];
  }
  return [];
}
