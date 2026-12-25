/* Veye's dark palette (owner, 25 Dec 2026: "I draft, you approve").

   DRAFT for the owner and Cara to approve from screenshots. Everything a
   person would want to adjust is here; theme/build.mjs turns it into
   public/theme/*-dark.css. After any change run

       node theme/build.mjs

   and commit the regenerated sheets (tests/appearance.test.js fails while they
   are out of date, and checks the contrast pairs listed at the bottom).

   How a light colour becomes a dark one:
     1. `vars`     — the approved sheets' own custom properties (the console's
                     tokens, the member app's --olive-* family …), by name;
     2. `literals` — a colour written straight into a rule, by its role and
                     value: "bg:ffffff" is white used as a background. Roles:
                     bg (background), fg (text, icons), ln (borders, outlines),
                     sh (shadows);
     3. otherwise  — `autoDark` below: pale backgrounds become the dark
                     surfaces, dark text becomes light text of the same hue,
                     hairlines darken, and Veye's saturated colours (the lime,
                     the status colours, the mood colours) stay as they are.
   A rule whose background is left as it is keeps its text colour too, so dark
   words on a lime button stay dark. */

import { fromOklch, formatColour, toOklch } from "./css-colours.mjs";

/* ---- the dark neutrals: green-black, so Veye still reads as Veye ---------- */
export const NEUTRALS = {
  page: "#10170E",        // the cream canvas
  surface: "#182116",     // white cards
  surface2: "#1F2A1C",    // the palest tints (#F7FAEE …)
  surface3: "#283424",    // sage-light tints
  line: "#33412E",        // hairlines
  lineStrong: "#66795C",  // field borders, stronger rules (3:1 on page, card and pale panel)
  ink: "#EEF3E6",         // headings, the darkest text
  body: "#D5DECA",        // body text
  muted: "#A9B49B",       // support text, placeholders
  green: "#B9DC7A",       // the dark greens used as text (#446514, #4D7A2E): a light olive-lime
  lime: "#B7E355",        // brand lime, unchanged
  accent: "#8DC412",      // brightest brand note, unchanged
  button: "#4F7419",      // dark-green buttons and active fills (white text on it: 5.6:1)
  buttonHover: "#3E5C12",  // hovered: a step darker, as in light
  focus: "#B7E355",
};

/* ---- status: same hues, lifted where they are text on a dark surface ------ */
export const STATUS = {
  positive: "#8FD06F", attention: "#F0A95E", significant: "#F08470", info: "#6CBBDA",
  violet: "#B99BE0", neutral: "#A3A89A",
  // chip backgrounds: the hue, deep
  tintPositive: "#1F3318", tintAttention: "#3A2915", tintSignificant: "#3D1F1A",
  tintInfo: "#16303B", tintViolet: "#2B2238", tintNeutral: "#262B22", tintLime: "#2A3517",
};

const N = NEUTRALS;
const S = STATUS;

/* ---- automatic mapping ----------------------------------------------------- */

const rgb = (value) => value;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const hexOf = (L, C, h) => formatColour([...fromOklch([L, C, h]), 1]);
const alpha = (hexValue, a) => {
  const h = hexValue.replace("#", "");
  return `rgba(${parseInt(h.slice(0, 2), 16)}, ${parseInt(h.slice(2, 4), 16)}, ${parseInt(h.slice(4, 6), 16)}, ${+a.toFixed(3)})`;
};

/** A saturated mid-light colour: Veye's lime, a status or mood colour. Kept. */
export function isAccent([r, g, b]) {
  const [L, C] = toOklch([r, g, b]);
  return C >= 0.085 && L >= 0.45 && L <= 0.9;
}

export function autoDark(rgba, role) {
  const [r, g, b, a = 1] = rgba;
  const [L, C, h] = toOklch([r, g, b]);
  const same = formatColour(rgba);
  const accent = isAccent(rgba);
  if (role === "bg") {
    if (a < 1) {
      if (L > 0.9 && C < 0.04) return alpha(N.surface, a);              // white glass → dark glass
      if (L < 0.55 && C < 0.1) return `rgba(214, 232, 190, ${+clamp(a * 1.3, 0, 1).toFixed(3)})`; // a darkening wash → a lightening one
      return same;                                                         // a coloured wash stays
    }
    if (accent) return same;
    if (L >= 0.955 && C < 0.035) return h > 60 && h < 100 && C > 0.008 ? N.page : N.surface;
    if (L >= 0.8) return hexOf(0.25 + ((1 - L) / 0.2) * 0.09, Math.min(C * 0.6, 0.045), h);
    if (L >= 0.45) return hexOf(clamp(1.02 - L, 0.33, 0.42), Math.min(C, 0.05), h);
    return same;                                                           // already dark
  }
  if (role === "fg") {
    if (a < 1) return L < 0.6 ? alpha(N.ink, a) : same;
    if (L >= 0.8) return same;                                             // light text on a colour
    if (accent && L >= 0.6) return same;
    if (L < 0.62) return hexOf(Math.min(0.955, 1.0 - L * 0.42), Math.min(C, 0.11), h);
    return hexOf(Math.max(L, 0.74), Math.min(C, 0.12), h);
  }
  if (role === "ln") {
    if (a < 1) {
      if (L > 0.9 && C < 0.04) return `rgba(255, 255, 255, ${+(a * 0.22).toFixed(3)})`;
      if (L < 0.55) return `rgba(214, 232, 190, ${+clamp(a * 1.4, 0, 1).toFixed(3)})`;
      return same;
    }
    if (accent) return same;
    if (L >= 0.75) return hexOf(clamp(0.33 + (1 - L) * 0.45, 0.33, 0.45), Math.min(C * 0.6, 0.04), h);
    if (L < 0.5) return hexOf(0.56, Math.min(C, 0.09), h);
    return same;
  }
  if (role === "sh") {
    if (L > 0.9 && C < 0.04) return `rgba(255, 255, 255, ${+(a * 0.06).toFixed(3)})`;
    if (L < 0.5) return `rgba(0, 0, 0, ${+clamp(a * 2.6, 0.12, 0.6).toFixed(3)})`;
    return alpha(formatColour([r, g, b, 1]), a * 0.8);
  }
  return same;
}

/* ---- surfaces ---------------------------------------------------------------- */

const COMMON_TOKENS = {
  "--dk-page": N.page, "--dk-surface": N.surface, "--dk-surface-2": N.surface2, "--dk-surface-3": N.surface3,
  "--dk-line": N.line, "--dk-line-strong": N.lineStrong, "--dk-ink": N.ink, "--dk-body": N.body, "--dk-muted": N.muted,
  "--dk-green": N.green, "--dk-button": N.button, "--dk-button-hover": N.buttonHover,
};

export const SURFACES = {
  /* The member application: the approved dashboard sheet and the application's
     own additions, in the order the member chrome loads them. */
  member: {
    sources: ["public/member-css/dashboard.css", "public/member-css/member.css"],
    output: "public/theme/member-dark.css",
    extra: "theme/member-extra.css",
    tokens: COMMON_TOKENS,
    vars: {
      "--olive-dark": N.ink, "--olive-medium": N.green, "--olive-heading": N.ink, "--olive-soft": N.green,
      "--sage": "#33452A", "--sage-light": "#2A3A24", "--gold": "#D9B978",
      "--cream-bg": N.page, "--cream-warm": N.page, "--cream-soft": N.surface2, "--card-white": N.surface,
      "--body-text": N.body, "--body-text-light": N.muted, "--muted": N.muted,
      "--border-soft": "rgba(214, 232, 190, 0.12)",
      "--shadow-sm": "0 1px 3px rgba(0,0,0,0.30), 0 2px 12px rgba(0,0,0,0.22)",
      "--shadow-md": "0 4px 14px rgba(0,0,0,0.34), 0 16px 40px rgba(0,0,0,0.30)",
      "--shadow-lg": "0 8px 24px rgba(0,0,0,0.40), 0 24px 60px rgba(0,0,0,0.36)",
      "--notify-red": "#F08470",
      "--brand-green-dark": N.green,
    },
    /* A token used in a role other than its usual one. */
    varRoles: {
      "bg:--olive-heading": N.button, "bg:--olive-medium": N.button, "bg:--brand-green-dark": N.button,
      "ln:--olive-heading": N.lineStrong, "ln:--olive-medium": "#7FA048", "ln:--brand-green-dark": "#7FA048",
    },
    literals: {
      "bg:ffffff": "var(--dk-surface)", "bg:fff7e9": "var(--dk-page)", "bg:fbf6e8": "var(--dk-page)",
      "bg:446514": "var(--dk-button)", "bg:384c0c": "var(--dk-button)", "bg:4d7a2e": "var(--dk-button)", "bg:2e4a1a": "#22301D",
      "fg:446514": "var(--dk-green)", "fg:4d7a2e": "var(--dk-green)", "fg:384c0c": "var(--dk-ink)", "fg:2e4a1a": "var(--dk-ink)",
      "fg:000000": "var(--dk-ink)", "fg:222222": "var(--dk-ink)", "fg:333333": "var(--dk-body)",
    },
  },

  /* The console: its approved token sheet first, then every hard-coded colour
     in the other sheets, in the order the console loads them. */
  admin: {
    sources: ["tokens", "base", "layout", "components", "screens", "client", "motion", "responsive", "admin-app"].map((name) => `public/admin-css/${name}.css`),
    output: "public/theme/admin-dark.css",
    extra: "theme/admin-extra.css",
    /* The sign-in photograph and its green wash stay exactly as they are. */
    keep: [/\.auth__media/],
    tokens: COMMON_TOKENS,
    vars: {
      "--ink-heading": N.ink, "--green-primary": N.green, "--green-deep": "#CFE89C", "--green-medium": "#A6CB6B",
      "--lime": N.lime, "--brand-accent": N.accent,
      "--surface-page": N.page, "--surface-rail": "#131B11", "--surface-card": N.surface, "--surface-soft": "#1B2519",
      "--surface-softer": N.surface2, "--cream-warm": "#262E1C", "--cream-warm-2": "#232B1B",
      "--sage": "#3B5030", "--sage-light": "#2E3F27", "--peach": "#4A3423",
      "--status-positive": S.positive, "--status-attention": S.attention, "--status-significant": S.significant,
      "--status-info": S.info, "--status-info-soft": "#5A9BBB", "--status-violet": S.violet, "--status-neutral": S.neutral,
      "--tint-positive": S.tintPositive, "--tint-attention": S.tintAttention, "--tint-significant": S.tintSignificant,
      "--tint-info": S.tintInfo, "--tint-violet": S.tintViolet, "--tint-neutral": S.tintNeutral, "--tint-lime": S.tintLime,
      "--text-strong": N.ink, "--text-body": N.body, "--text-muted": N.muted, "--text-on-dark": "#FFFDF9", "--text-link": N.green,
      "--line": N.line, "--line-strong": N.lineStrong, "--line-focus": N.focus,
      "--shadow-card": "0 1px 2px rgba(0, 0, 0, .35)",
      "--shadow-raised": "0 2px 8px rgba(0, 0, 0, .38)",
      "--shadow-lift": "0 12px 30px -14px rgba(0, 0, 0, .6), 0 2px 6px rgba(0, 0, 0, .3)",
      "--shadow-overlay": "0 12px 32px rgba(0, 0, 0, .5)",
      "--shadow-drawer": "-8px 0 32px rgba(0, 0, 0, .45)",
      "--highlight-top": "inset 0 1px 0 rgba(255, 255, 255, .05)",
      "--pool-lime": "radial-gradient(78% 120% at 8% -10%, rgba(183, 227, 85, .10) 0%, rgba(183, 227, 85, 0) 62%)",
      "--pool-sage": "radial-gradient(70% 130% at 100% 0%, rgba(191, 217, 168, .08) 0%, rgba(191, 217, 168, 0) 60%)",
      "--pool-peach": "radial-gradient(64% 120% at 100% 0%, rgba(254, 220, 185, .08) 0%, rgba(254, 220, 185, 0) 58%)",
    },
    /* The console's dark green is a text colour in dark, but a fill where it
       is a background: buttons, the active rail band, the toggle track. */
    varRoles: {
      "bg:--green-primary": N.button, "bg:--green-deep": N.buttonHover, "bg:--green-medium": N.button,
      "bg:--ink-heading": N.button, "bg:--text-strong": N.button,
      "ln:--green-primary": "#8DB35A", "ln:--green-deep": "#8DB35A",
      "fg:--text-on-dark": "#FFFDF9", "fg:--surface-card": N.ink, "fg:--surface-page": N.ink,
    },
    literals: {
      "bg:ffffff": "var(--dk-surface)", "bg:fefbf5": "var(--dk-page)", "bg:446514": "var(--dk-button)", "bg:2e4a1a": "var(--dk-button-hover)",
      "fg:446514": "var(--dk-green)", "fg:384c0c": "var(--dk-ink)", "fg:2e3d14": "var(--dk-ink)",
    },
  },

  /* Before sign-in: the assessment and every sign-in, sign-up, reset and
     invitation screen (one family of sheets: onboarding tokens + auth). */
  entry: {
    sources: ["public/onboarding-css/tokens.css", "public/onboarding-css/base.css", "public/onboarding-css/quiz.css",
      "public/onboarding-css/onboarding-app.css", "public/auth-css/auth.css", "public/auth-css/auth-app.css"],
    output: "public/theme/entry-dark.css",
    extra: "theme/entry-extra.css",
    keep: [/\.auth__media|\.auth__photo|\.auth__tagline|\.auth__logo/],
    tokens: COMMON_TOKENS,
    vars: {
      "--green-900": N.green, "--green-500": N.lime, "--green-400": "#CEF578", "--green-300": "#BDFF89",
      "--teal-400": "#26DBD8", "--cyan-400": "#00F5F1", "--teal-700": "#5FB8C9",
      "--peach-300": "#4A3826", "--peach-200": "#4D3825", "--peach-100": "#43342C",
      "--sage": "#2F3F26", "--pastel-green": "#24361D", "--sky": "#1E3440", "--aqua": "#173838", "--lavender": "#2A2933",
      "--cream": N.page, "--cream-soft": N.surface2, "--white": N.surface, "--ink": N.ink, "--charcoal": N.body,
      "--muted": N.muted, "--line": N.lineStrong,
    },
    varRoles: {
      "bg:--green-900": N.button, "ln:--green-900": "#8DB35A",
      "fg:--white": "#FFFFFF", "bg:--ink": N.ink, "fg:--cream": N.ink,
    },
    literals: {
      "bg:ffffff": "var(--dk-surface)", "bg:fff7e9": "var(--dk-page)", "bg:446514": "var(--dk-button)",
      "fg:446514": "var(--dk-green)", "fg:000000": "var(--dk-ink)", "fg:353535": "var(--dk-body)",
    },
  },
};

/* ---- contrast the test holds the palette to (WCAG 2.2 AA) ------------------
   [foreground, background, minimum, what]. 4.5 for text, 3 for large text and
   for the parts of a control a person needs to see. */
export const CONTRAST_PAIRS = [
  [N.ink, N.page, 4.5, "headings on the page"],
  [N.ink, N.surface, 4.5, "headings on a card"],
  [N.body, N.page, 4.5, "body text on the page"],
  [N.body, N.surface, 4.5, "body text on a card"],
  [N.body, N.surface3, 4.5, "body text on a tinted panel"],
  [N.muted, N.page, 4.5, "support text on the page"],
  [N.muted, N.surface, 4.5, "support text on a card"],
  [N.muted, N.surface2, 4.5, "support text on a pale panel"],
  [N.muted, N.surface3, 4.5, "support text on a tinted panel"],
  [N.green, N.surface, 4.5, "green text (links, active labels) on a card"],
  [N.green, N.page, 4.5, "green text on the page"],
  [N.green, S.tintLime, 4.5, "active label on the chosen tile"],
  ["#FFFFFF", N.button, 4.5, "white words on a dark-green button"],
  ["#FFFFFF", N.buttonHover, 4.5, "white words on a hovered button"],
  ["#2E3D14", N.lime, 4.5, "dark words on the lime"],
  [N.lineStrong, N.surface, 3, "field borders on a card"],
  [N.lineStrong, N.page, 3, "field borders on the page"],
  [N.lineStrong, N.surface2, 3, "field borders on a pale panel"],
  [N.focus, N.surface, 3, "the focus ring on a card"],
  [N.focus, N.page, 3, "the focus ring on the page"],
  [S.positive, N.surface, 4.5, "positive status words"],
  [S.attention, N.surface, 4.5, "attention status words"],
  [S.significant, N.surface, 4.5, "significant status words"],
  [S.info, N.surface, 4.5, "information status words"],
  [S.violet, N.surface, 4.5, "violet status words"],
  [S.neutral, N.surface, 4.5, "neutral status words"],
  [S.positive, S.tintPositive, 4.5, "positive chip"],
  [S.attention, S.tintAttention, 4.5, "attention chip"],
  [S.significant, S.tintSignificant, 4.5, "significant chip"],
  [S.info, S.tintInfo, 4.5, "information chip"],
  [S.violet, S.tintViolet, 4.5, "violet chip"],
  [N.body, S.tintNeutral, 4.5, "neutral chip"],
  // Chart lines and points (theme/member-extra.css) on a card: 3:1 for graphics.
  ["#7FB0EE", N.surface, 3, "Health Number line"], ["#B3A3F0", N.surface, 3, "Health Assessment line"],
  ["#F08470", N.surface, 3, "Blood Markers line"], ["#7BCB72", N.surface, 3, "Body Composition line"],
  ["#F0A95E", N.surface, 3, "Simple Quiz bars"], ["#A6CB6B", N.surface, 3, "body-fat trend line"],
  ["#A9B49B", N.surface, 4.5, "chart ticks"], ["#F08470", N.page, 4.5, "error words on the page"],
];

export { rgb };
