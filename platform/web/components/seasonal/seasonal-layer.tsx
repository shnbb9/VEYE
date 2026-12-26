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
const SHEET = "/seasonal/season.css?v=2";

/* The last answer, kept in this browser: a return visit starts the look at
   once instead of drawing the page plain and then wintry (owner, 26 Dec 2026).
   The fresh answer still decides; it only changes anything if the setting did. */
const KEPT = "veye.seasonal-settings";
function keptSettings(): SeasonalSettings | null {
  try { return readSettings(JSON.parse(localStorage.getItem(KEPT) ?? "null")); } catch { return null; }
}
function keepSettings(raw: unknown) {
  try { if (raw && typeof raw === "object") localStorage.setItem(KEPT, JSON.stringify(raw)); } catch { /* private windows may refuse */ }
}

let asked: Promise<SeasonalSettings | null> | null = null;
const askOnce = () => (asked ??= fetch(apiPath("/api/v1/settings/seasonal"), { credentials: "omit", signal: AbortSignal.timeout(8000) })
  .then((response) => (response.ok ? response.json() : null))
  .then((raw) => { keepSettings(raw); return readSettings(raw); }).catch(() => null));

function remembered(): Choice {
  try {
    const kept = JSON.parse(localStorage.getItem(REMEMBER) ?? "{}") as Partial<Choice>;
    return { paused: kept.paused === true, hidden: kept.hidden === true };
  } catch { return { paused: false, hidden: false }; }
}
function remember(choice: Choice) {
  try { localStorage.setItem(REMEMBER, JSON.stringify(choice)); } catch { /* private windows may refuse; it still holds for this page */ }
}

export function loadSheet(doc: Document): Promise<void> {
  if (doc.querySelector(`link[href="${SHEET}"]`)) return Promise.resolve();
  return new Promise((done, failed) => {
    const link = doc.createElement("link");
    link.rel = "stylesheet";
    link.href = SHEET;
    link.onload = () => done();
    link.onerror = () => { link.remove(); failed(new Error("The seasonal stylesheet did not load.")); };
    doc.head.append(link);
  });
}

export function SeasonalLayer() {
  const path = usePathname() ?? "/";
  const [settings, setSettings] = useState<SeasonalSettings | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);

  useEffect(() => {
    let here = true;
    const kept = keptSettings();
    if (kept) { setChoice(remembered()); setSettings(kept); }
    void askOnce().then((answer) => {
      // The same answer again changes nothing: the look carries on, no restart.
      if (here && answer && JSON.stringify(answer) !== JSON.stringify(kept)) { setChoice(remembered()); setSettings(answer); }
    });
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
