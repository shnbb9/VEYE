"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { apiPath } from "@/lib/api-base";
import { monthDay, readSettings, seasonOn, viewFor, type SeasonalSettings } from "@/lib/seasonal/settings";
import { placeOf } from "@/lib/seasonal/pages";
import type { Choice, RunningSeason } from "@/lib/seasonal/engine";

/* The seasonal look on Veye's own pages. It asks the API once per visit which
   look is on, and while none is (the usual case) that is all it ever does: the
   drawing code and its stylesheet are not even downloaded. If the API cannot be
   asked, or anything here fails, the page is simply Veye as it always is.

   To take the feature out: remove this component from app/layout.tsx and its
   tab from Settings, then delete lib/seasonal, components/seasonal and
   public/seasonal. */

export const SEASONAL_EVENT = "veye:seasonal-look";
const REMEMBER = "veye.seasonal-look";
const SHEET = "/seasonal/season.css", SHEET_ID = "seasonal-look-rules";

let asked: Promise<SeasonalSettings | null> | null = null;
const askOnce = () => (asked ??= fetch(apiPath("/api/v1/settings/seasonal"), { credentials: "omit", signal: AbortSignal.timeout(8000) })
  .then((response) => (response.ok ? response.json() : null)).then(readSettings).catch(() => null));

function remembered(): Choice {
  try {
    const kept = JSON.parse(localStorage.getItem(REMEMBER) ?? "{}") as Partial<Choice>;
    return { paused: kept.paused === true, hidden: kept.hidden === true };
  } catch { return { paused: false, hidden: false }; }
}
function remember(choice: Choice) {
  try { localStorage.setItem(REMEMBER, JSON.stringify(choice)); } catch { /* private windows may refuse; it still holds for this page */ }
}

/* The rules are fetched and put on the page whole. A <link> would leave a
   stylesheet pending on a page people are already reading. */
let rules: Promise<string> | null = null;
export async function loadSheet(doc: Document): Promise<void> {
  if (doc.getElementById(SHEET_ID)) return;
  rules ??= fetch(SHEET, { credentials: "omit" }).then((response) => {
    if (!response.ok) throw new Error("The seasonal stylesheet did not load.");
    return response.text();
  });
  let text: string;
  try { text = await rules; } catch (reason) { rules = null; throw reason; }
  if (doc.getElementById(SHEET_ID)) return;
  const style = doc.createElement("style");
  style.id = SHEET_ID;
  style.textContent = text;
  doc.head.append(style);
}

export function SeasonalLayer() {
  const path = usePathname() ?? "/";
  const [settings, setSettings] = useState<SeasonalSettings | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);

  useEffect(() => {
    let here = true;
    void askOnce().then((answer) => { if (here && answer) { setChoice(remembered()); setSettings(answer); } });
    // Saving in the console shows at once, on the console itself.
    const saved = (event: Event) => {
      const next = readSettings((event as CustomEvent).detail);
      if (next) { asked = Promise.resolve(next); setChoice(remembered()); setSettings(next); }
    };
    window.addEventListener(SEASONAL_EVENT, saved);
    return () => { here = false; window.removeEventListener(SEASONAL_EVENT, saved); };
  }, []);

  useEffect(() => {
    const place = placeOf(path);
    if (!settings || !choice || !place) return;
    const view = viewFor(settings, place, seasonOn(settings, monthDay(new Date())));
    if (view.season === "off") return;
    let running: RunningSeason | null = null, left = false;
    void Promise.all([import("@/lib/seasonal/engine"), loadSheet(document)]).then(([{ runSeason }]) => {
      if (left) return;
      running = runSeason(window, path, view, { choice, onChoice: (next) => { remember(next); setChoice(next); } });
    }).catch(() => { /* decoration: a page without it is a whole page */ });
    return () => { left = true; running?.stop(); };
  }, [path, settings, choice]);

  return null;
}
