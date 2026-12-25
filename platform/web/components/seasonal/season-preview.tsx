"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Choice, RunningSeason } from "@/lib/seasonal/engine";
import { LOOKS, viewFor, type Look, type Place, type Season, type SeasonalSettings } from "@/lib/seasonal/settings";
import { loadSheet } from "@/components/seasonal/seasonal-layer";
import styles from "@/components/seasonal/seasonal.module.css";

/* The seasonal look, tried before it is saved. The frame holds a page of Veye
   and runs the very same drawing code the real pages run, so what works here
   works there. The website is the live home page with its scripts left out; the
   dashboard and the console home are samples with made-up people, because the
   real ones hold real members.

   The page is written into the frame (srcdoc) rather than opened by address:
   Veye refuses to be framed by address, and that rule stays as it is. */

const PAGES: Record<Place, { label: string; path: string; from: string }> = {
  site: { label: "Website", path: "/", from: "/" },
  portal: { label: "Member portal", path: "/app", from: "/seasonal/preview/portal.html" },
  console: { label: "Console", path: "/admin", from: "/seasonal/preview/console.html" },
};
const PLACES = Object.keys(PAGES) as Place[];
const DESKTOP = 1360, PHONE = 390;

const TRY: Record<Look, { always: string[]; christmas: string }> = {
  snow: {
    always: [
      "Move over the snow on a card to brush it off.",
      "Press on the snow to pick up a snowball. Let go over a card with room above it and it stays there.",
      "Put a second one on it, then a third, and you have a snowman. A fourth knocks him into a pile of snow.",
      "Let go while moving to throw one.",
    ],
    christmas: "Press a light to switch it off or on.",
  },
  garden: { always: ["Move over the branch to shake its snow off.", "Press the orange slice or the pine cone to swing it."], christmas: "Red berries, a ribbon and baubles join in." },
  day: {
    always: ["Press the snow to set down a snowball. Two more presses finish a snowman, and one after that knocks him down.", "Press a tree to shake it."],
    christmas: "Press a tree to switch its lights off or on.",
  },
};

async function pageFor(place: Place): Promise<string> {
  const response = await fetch(PAGES[place].from, { credentials: "omit" });
  if (!response.ok) throw new Error("The preview page did not load.");
  const page = new DOMParser().parseFromString(await response.text(), "text/html");
  for (const script of page.querySelectorAll("script, noscript, link[rel=preload], link[rel=modulepreload]")) script.remove();
  for (const picture of page.querySelectorAll("img[loading]")) picture.removeAttribute("loading");
  for (const video of page.querySelectorAll("video")) video.removeAttribute("autoplay");
  return `<!DOCTYPE html>${page.documentElement.outerHTML}`;
}

function Pick<T extends string>({ label, options, value, onPick }: { label: string; options: { key: T; name: string }[]; value: T; onPick: (key: T) => void }) {
  return (
    <div className={styles.pick} role="group" aria-label={label}>
      {options.map((option) => (
        <button key={option.key} type="button" aria-pressed={option.key === value} onClick={() => onPick(option.key)}>{option.name}</button>
      ))}
    </div>
  );
}

export function SeasonPreview({ settings }: { settings: SeasonalSettings }) {
  const [place, setPlace] = useState<Place>("site");
  const [device, setDevice] = useState<"desktop" | "phone">("desktop");
  const [motion, setMotion] = useState<"full" | "less">("full");
  const [days, setDays] = useState<"winter" | "xmas">("xmas");
  const [page, setPage] = useState<{ place: Place; html: string } | null>(null);
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState<Document | null>(null);
  const [choice, setChoice] = useState<Choice>({ paused: false, hidden: false });
  const [room, setRoom] = useState(0);
  const frame = useRef<HTMLIFrameElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const pages = useRef(new Map<Place, string>());

  const season: Season = settings.mode === "xmas" ? days : settings.mode;
  // Only what is drawn: typing a new date must not start the snow again.
  const look = season === "xmas" ? settings.xmas.look : settings.winter.look;
  const { lights, play, lively } = settings, here = settings[place];
  const view = useMemo(
    () => viewFor({ mode: season, winter: { look, from: "", to: "" }, xmas: { look, from: "", to: "" }, lights, play, lively, site: here, portal: here, console: here }, place, season, motion === "less"),
    [season, look, lights, play, lively, here, place, motion],
  );

  useEffect(() => {
    let current = true;
    const known = pages.current.get(place);
    const show = (html: string) => { if (current) { setFailed(false); setPage({ place, html }); } };
    if (known) show(known);
    else pageFor(place).then((html) => { pages.current.set(place, html); show(html); }).catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [place]);

  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const sizes = new ResizeObserver(() => setRoom(el.clientWidth));
    sizes.observe(el);
    return () => sizes.disconnect();
  }, []);

  useEffect(() => {
    const win = frame.current?.contentWindow as (Window & typeof globalThis) | null | undefined;
    // Only once this very page has finished opening: a new frame starts out empty.
    if (!win || !loaded || loaded !== win.document || view.season === "off") return;
    let running: RunningSeason | null = null, left = false;
    void Promise.all([import("@/lib/seasonal/engine"), loadSheet(win.document)]).then(([{ runSeason }]) => {
      if (!left) running = runSeason(win, PAGES[place].path, view, { choice, onChoice: setChoice });
    }).catch(() => setFailed(true));
    return () => { left = true; running?.stop(); };
  }, [loaded, place, view, choice, device]);

  function opened() {
    const doc = frame.current?.contentDocument;
    if (!doc) return;
    // Links and forms are for show here. The look's own buttons still work.
    doc.addEventListener("click", (event) => { if ((event.target as Element | null)?.closest?.("a, form button")) event.preventDefault(); });
    doc.addEventListener("submit", (event) => event.preventDefault());
    setLoaded(doc);
  }

  const phone = device === "phone", width = phone ? PHONE : Math.max(DESKTOP, room);
  const scale = room ? Math.min(1, room / width) : 1, tall = phone ? 720 : Math.max(400, Math.min(680, 860 * scale));
  const note = settings.mode === "off" ? "Switched off. This is Veye as it looks today."
    : !settings[place] ? `The look is switched off for this screen under Where it shows.`
      : choice.hidden ? "You have hidden the look with the snowflake button, as a member can. The same button brings it back."
        : motion === "less" ? "What people see when their device asks for less motion: a still picture." : "";
  const tips = view.season !== "off" && settings.play && motion === "full" && !choice.hidden ? [...TRY[view.look].always, ...(view.season === "xmas" ? [TRY[view.look].christmas] : [])] : [];

  return (
    <div className="card" data-testid="seasonal-preview">
      <div className="card__head"><div><h2 className="card__title">Try it before anyone sees it</h2><p className="t-support">This is a working copy with sample people. It follows the choices above straight away, and nothing here is live until you save.</p></div></div>
      <div className="card__body stack gap-5">
        <div className={styles.bar}>
          <Pick label="Screen" options={PLACES.map((key) => ({ key, name: PAGES[key].label }))} value={place} onPick={setPlace} />
          <Pick label="Device" options={[{ key: "desktop", name: "Desktop" }, { key: "phone", name: "Phone" }]} value={device} onPick={setDevice} />
          <Pick label="Movement" options={[{ key: "full", name: "Motion" }, { key: "less", name: "Less motion" }]} value={motion} onPick={setMotion} />
          {settings.mode === "xmas" && <Pick label="Days" options={[{ key: "winter", name: "Winter days" }, { key: "xmas", name: "Christmas days" }]} value={days} onPick={setDays} />}
        </div>
        {failed && <p className="errorbar" role="alert">The preview could not be opened. The settings above still work.</p>}
        <div ref={stage} className={styles.stage}>
          <div className={styles.frame} style={{ width: phone ? PHONE * scale : "100%", height: tall }}>
            {page && <iframe key={page.place} ref={frame} title={`Preview: ${PAGES[place].label}`} srcDoc={page.html} onLoad={opened} data-testid="seasonal-preview-frame"
                             style={{ width, height: tall / scale, transform: `scale(${scale})` }} />}
          </div>
        </div>
        <p className="t-support" role="status">{note || `${LOOKS.find((one) => one.key === view.look)?.name}, ${season === "xmas" ? "on its Christmas days" : "on its winter days"}.`}</p>
        {tips.length > 0 && <ul className={styles.tips}>{tips.map((tip) => <li key={tip}>{tip}</li>)}</ul>}
      </div>
    </div>
  );
}
