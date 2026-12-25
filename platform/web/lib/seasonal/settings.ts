/* The seasonal look: what the console chooses, and what that means today.
   No browser code here, so the console, the pages and the tests all read the
   same rules. Dates are month-day ("12-18"), so one choice serves every year. */

export type Look = "snow" | "garden" | "day";
export type Season = "off" | "winter" | "xmas";
export type Place = "site" | "portal" | "console";
export type Period = { look: Look; from: string; to: string };

export type SeasonalSettings = {
  /** Off, winter for its days, or winter with Christmas taking over for its own days. */
  mode: Season;
  winter: Period;
  xmas: Period;
  /** The string of lights along the top. */
  lights: boolean;
  /** Snow that can be brushed and thrown, branches that can be shaken. */
  play: boolean;
  lively: boolean;
  site: boolean;
  portal: boolean;
  console: boolean;
};

/** What one page is asked to draw. */
export type SeasonView = {
  season: Season;
  look: Look;
  place: Place;
  lights: boolean;
  play: boolean;
  lively: boolean;
  /** A still picture: the reader asked for less motion. */
  still: boolean;
};

export const DEFAULT_SETTINGS: SeasonalSettings = {
  mode: "off",
  winter: { look: "snow", from: "12-01", to: "02-28" },
  xmas: { look: "snow", from: "12-18", to: "01-02" },
  lights: true, play: true, lively: false,
  site: true, portal: true, console: true,
};

export const LOOKS: { key: Look; name: string; line: string }[] = [
  { key: "snow", name: "First snow", line: "Snow settles on the cards" },
  { key: "garden", name: "Winter garden", line: "Evergreen, orange and berries" },
  { key: "day", name: "Snow day", line: "A small snowy scene" },
];

/** Both ends count, and a period may run over New Year. A period that ends on
 *  28 February keeps its look on the 29th. */
export function within(day: string, period: Pick<Period, "from" | "to">): boolean {
  const date = day === "02-29" ? "02-28" : day;
  return period.from <= period.to ? date >= period.from && date <= period.to : date >= period.from || date <= period.to;
}

export function seasonOn(settings: SeasonalSettings, day: string): Season {
  if (settings.mode === "off") return "off";
  if (settings.mode === "xmas" && within(day, settings.xmas)) return "xmas";
  return within(day, settings.winter) ? "winter" : "off";
}

export function viewFor(settings: SeasonalSettings, place: Place, season: Season, still = false): SeasonView {
  const shown = settings[place] ? season : "off";
  return {
    season: shown, place, still,
    look: shown === "xmas" ? settings.xmas.look : settings.winter.look,
    lights: settings.lights, play: settings.play, lively: settings.lively,
  };
}

export function monthDay(date: Date): string {
  return `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

/* What arrives from the server is checked before anything is drawn from it:
   a value nobody here knows means no look, never a broken page. */
const isLook = (value: unknown): value is Look => value === "snow" || value === "garden" || value === "day";
const isDay = (value: unknown): value is string => typeof value === "string" && /^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(value);

export function readSettings(value: unknown): SeasonalSettings | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  const period = (key: "winter" | "xmas"): Period | null => {
    const p = raw[key] as Partial<Period> | undefined;
    return p && isLook(p.look) && isDay(p.from) && isDay(p.to) ? { look: p.look, from: p.from, to: p.to } : null;
  };
  const winter = period("winter"), xmas = period("xmas");
  if (!winter || !xmas || (raw.mode !== "off" && raw.mode !== "winter" && raw.mode !== "xmas")) return null;
  return {
    mode: raw.mode, winter, xmas,
    lights: raw.lights === true, play: raw.play === true, lively: raw.lively === true,
    site: raw.site === true, portal: raw.portal === true, console: raw.console === true,
  };
}
