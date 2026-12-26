"use client";

import { useEffect, useState } from "react";
import { useUnsavedChanges } from "@/lib/unsaved";
import { Icon, fmtDate } from "@/components/admin/admin-chrome";
import { SeasonPreview } from "@/components/seasonal/season-preview";
import { SEASONAL_EVENT } from "@/components/seasonal/seasonal-layer";
import styles from "@/components/seasonal/seasonal.module.css";
import { getSeasonalLook, saveSeasonalLook, type SeasonalLookSaved } from "@/lib/admin-console-api";
import { LOOKS, monthDay, seasonOn, within, type Period, type Season, type SeasonalSettings } from "@/lib/seasonal/settings";

/* Settings -> Seasonal look. One question first (off, winter, or winter with
   Christmas), then the look and the days for each, then a working preview. */

const MODES: { key: Season; name: string; line: string }[] = [
  { key: "off", name: "Off", line: "Veye as it always looks" },
  { key: "winter", name: "Winter", line: "Snow and evergreens, with no holiday symbols" },
  { key: "xmas", name: "Winter and Christmas", line: "The same winter, and a Christmas version for its own days" },
];
const PERIODS = {
  winter: { name: "Winter", line: "Safe to leave on for the whole season." },
  xmas: { name: "Christmas days", line: "Adds lights, a ribbon and a star. On these days it takes the place of the winter look." },
} as const;
type PeriodKey = keyof typeof PERIODS;
type SwitchKey = "site" | "portal" | "console" | "lights" | "play" | "lively";

const WHERE: { key: SwitchKey; name: string; line: string; icon: string }[] = [
  { key: "site", name: "Public website", line: "Every page except sign-in, sign-up and the assessment", icon: "eye" },
  { key: "portal", name: "Member portal", line: "Not on Mood, results, the Food Diary, sharing requests or Sprout's chat", icon: "users" },
  { key: "console", name: "Admin console", line: "A quieter version for the team, and never on a member's record", icon: "settings" },
];
const HOW: typeof WHERE = [
  { key: "lights", name: "Lights along the top", line: "Christmas days only. They tuck away as soon as somebody scrolls", icon: "sprout" },
  { key: "play", name: "Things to play with", line: "Brush the snow, build a snowman, shake a branch", icon: "heart" },
  { key: "lively", name: "More snow", line: "Off keeps it gentle. On roughly doubles it", icon: "activity" },
];

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const LENGTHS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const two = (n: number) => String(n).padStart(2, "0");
const spoken = (day: string) => `${Number(day.slice(3))} ${MONTHS[Number(day.slice(0, 2)) - 1]}`;

function DayField({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (day: string) => void }) {
  const month = Number(value.slice(0, 2)), day = Number(value.slice(3));
  const set = (m: number, d: number) => onChange(`${two(m)}-${two(Math.min(d, LENGTHS[m - 1]))}`);
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>{label}</label>
      <div className={styles.day}>
        <select className="select" id={id} value={day} onChange={(event) => set(month, Number(event.target.value))}>
          {Array.from({ length: LENGTHS[month - 1] }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
        </select>
        <select className="select" aria-label={`${label}, month`} value={month} onChange={(event) => set(Number(event.target.value), day)}>
          {MONTHS.map((name, i) => <option key={name} value={i + 1}>{name}</option>)}
        </select>
      </div>
    </div>
  );
}

function PeriodForm({ kind, value, onChange }: { kind: PeriodKey; value: Period; onChange: (next: Period) => void }) {
  return (
    <div className={styles.period} role="radiogroup" aria-labelledby={`seasonal-${kind}-title`} data-testid={`seasonal-period-${kind}`}>
      <h3 className="rowitem__title" id={`seasonal-${kind}-title`}>{PERIODS[kind].name}</h3>
      <p className="t-support">{PERIODS[kind].line}</p>
      <div className={styles.looks}>
        {LOOKS.map((look) => (
          <label key={look.key} className={styles.look} data-picked={value.look === look.key}>
            <input type="radio" name={`seasonal-${kind}-look`} checked={value.look === look.key} onChange={() => onChange({ ...value, look: look.key })} data-testid={`seasonal-${kind}-${look.key}`} />
            <img src={`/seasonal/look-${look.key}-${kind === "xmas" ? "christmas" : "winter"}.jpg`} alt="" width={320} height={200} loading="lazy" />
            <span className={styles.lookName}>{look.name}</span>
            <span className="t-support">{look.line}</span>
          </label>
        ))}
      </div>
      <div className={styles.dates}>
        <DayField id={`seasonal-${kind}-from`} label="First day" value={value.from} onChange={(from) => onChange({ ...value, from })} />
        <DayField id={`seasonal-${kind}-to`} label="Last day" value={value.to} onChange={(to) => onChange({ ...value, to })} />
      </div>
    </div>
  );
}

function today(settings: SeasonalSettings): string {
  const day = monthDay(new Date()), season = seasonOn(settings, day);
  if (settings.mode === "off") return "Nobody sees a seasonal look.";
  if (season === "off") return `Today is ${spoken(day)}, outside the days you chose, so people see Veye as usual.`;
  const name = LOOKS.find((look) => look.key === settings[season].look)?.name;
  return `Today is ${spoken(day)}, so people see ${name}${season === "xmas" ? " with its Christmas touches" : ""}.`;
}

export function SeasonalLookCard() {
  const [saved, setSaved] = useState<SeasonalLookSaved | null>(null);
  const [draft, setDraft] = useState<SeasonalSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    getSeasonalLook().then((data) => { setSaved(data); setDraft(data.settings); })
      .catch((reason) => setError(reason instanceof Error ? reason.message : "The seasonal look could not be loaded."));
  }, []);

  // Before any early return: hooks run in the same order on every render.
  useUnsavedChanges(Boolean(draft && saved && JSON.stringify(draft) !== JSON.stringify(saved.settings)));

  if (!draft || !saved) return <div className="card"><div className="card__body">{error ? <p className="errorbar" role="alert">{error}</p> : <p className="loading-row">Loading&hellip;</p>}</div></div>;

  const change = (next: Partial<SeasonalSettings>) => { setNotice(""); setDraft({ ...draft, ...next }); };
  const changed = JSON.stringify(draft) !== JSON.stringify(saved.settings);
  const strayChristmas = draft.mode === "xmas" && !(within(draft.xmas.from, draft.winter) && within(draft.xmas.to, draft.winter));

  async function save() {
    if (!draft) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const data = await saveSeasonalLook(draft);
      setSaved(data);
      setDraft(data.settings);
      window.dispatchEvent(new CustomEvent(SEASONAL_EVENT, { detail: data.settings }));
      setNotice(data.settings.mode === "off" ? "Saved. The seasonal look is off everywhere." : "Saved. Everyone sees it from the next page they open.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The seasonal look could not be saved.");
    } finally { setBusy(false); }
  }

  const switches = (title: string, rows: typeof WHERE) => (
    <div className="card">
      <div className="card__head"><div><h2 className="card__title">{title}</h2></div></div>
      <div className="card__body card__body--flush"><div className="rows">
        {rows.map((row) => (
          <div className="rowitem" key={row.key}>
            <span className="rowitem__icon"><Icon name={row.icon} size={18} /></span>
            <div><div className="rowitem__title" id={`seasonal-${row.key}`}>{row.name}</div><div className="rowitem__meta">{row.line}</div></div>
            <div className="rowitem__side">
              <label className="switch">
                <input type="checkbox" checked={draft[row.key]} onChange={(event) => change({ [row.key]: event.target.checked })} aria-labelledby={`seasonal-${row.key}`} data-testid={`seasonal-switch-${row.key}`} />
                <span className="switch__track" /><span className={styles.word}>{draft[row.key] ? "On" : "Off"}</span>
              </label>
            </div>
          </div>
        ))}
        {rows === HOW && (
          <div className="rowitem">
            <span className="rowitem__icon"><Icon name="shield" size={18} /></span>
            <div><div className="rowitem__title">Everyone can turn it off for themselves</div><div className="rowitem__meta">The small snowflake button stops the movement or hides the look. A device set to less motion gets a still picture</div></div>
            <div className="rowitem__side"><span className="chip chip--lime">Always on</span></div>
          </div>
        )}
      </div></div>
    </div>
  );

  return (
    <div className={styles.page} data-testid="settings-seasonal">
      <div className="card">
        <div className="card__head"><div><h2 className="card__title">Seasonal look</h2><p className="t-support">Decoration only. It never changes wording, results or how anything works.</p></div></div>
        <div className="card__body stack gap-5">
          <div className={styles.modes} role="radiogroup" aria-label="Seasonal look">
            {MODES.map((mode) => (
              <label key={mode.key} className={styles.mode} data-picked={draft.mode === mode.key}>
                <input type="radio" name="seasonal-mode" checked={draft.mode === mode.key} onChange={() => change({ mode: mode.key })} data-testid={`seasonal-mode-${mode.key}`} />
                <span><strong>{mode.name}</strong><span className="t-support">{mode.line}</span></span>
              </label>
            ))}
          </div>
          {draft.mode !== "off" && <PeriodForm kind="winter" value={draft.winter} onChange={(winter) => change({ winter })} />}
          {draft.mode === "xmas" && <PeriodForm kind="xmas" value={draft.xmas} onChange={(xmas) => change({ xmas })} />}
          {strayChristmas && <p className="t-support" role="status">Some of the Christmas days fall outside winter. They still show the Christmas version.</p>}
          <p className={styles.today} role="status" data-testid="seasonal-today">{today(draft)}</p>
        </div>
      </div>

      <SeasonPreview settings={draft} />

      <div className={styles.pair}>
        {switches("Where it shows", WHERE)}
        {switches("How it behaves", HOW)}
      </div>

      <div className={styles.save} data-changed={changed}>
        <button className="btn btn--primary" type="button" disabled={busy || !changed} onClick={() => void save()} data-testid="seasonal-save">{busy ? "Saving…" : "Save seasonal look"}</button>
        {changed && <button className="btn btn--ghost" type="button" disabled={busy} onClick={() => { setDraft(saved.settings); setError(""); }}>Undo changes</button>}
        <span className="t-support" role="status" data-testid="seasonal-saved">
          {error ? <span className={styles.error}>{error}</span> : notice || (changed ? "These changes are not live yet." : saved.updated_at ? `Last saved ${fmtDate(saved.updated_at)}${saved.updated_by ? ` by ${saved.updated_by}` : ""}.` : "Not used yet.")}
        </span>
      </div>
    </div>
  );
}
