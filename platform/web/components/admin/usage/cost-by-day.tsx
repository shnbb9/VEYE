"use client";

import { useState, type KeyboardEvent, type PointerEvent } from "react";
import { costWords, dayWords, plural, type DayUse } from "@/lib/ai-usage-api";

/* One column a day. The day that is pointed at, tapped or reached with the
   arrow keys is written out above, so no figure is only in a hover; the same
   figures are in the table below it. */
export function CostByDay({ days }: { days: DayUse[] }) {
  const last = days.length - 1;
  const [chosen, setChosen] = useState(last);
  const at = days[Math.min(chosen, last)];
  const most = Math.max(...days.map((day) => day.cost_usd));
  const dearest = days.find((day) => day.cost_usd === most);

  function point(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    setChosen(Math.max(0, Math.min(last, Math.floor(((event.clientX - box.left) / box.width) * days.length))));
  }
  function key(event: KeyboardEvent) {
    const next = { ArrowLeft: chosen - 1, ArrowDown: chosen - 1, ArrowRight: chosen + 1, ArrowUp: chosen + 1, Home: 0, End: last }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setChosen(Math.max(0, Math.min(last, next)));
  }

  return (
    <div className="card" data-testid="usage-by-day">
      <div className="card__head"><div><h2 className="card__title">Cost per day</h2><p className="t-support">The last 30 days. Point at a day, or use the arrow keys, to read it.</p></div></div>
      <div className="card__body">
        <div className="chart__readout" data-testid="usage-day">
          <span className="chart__readout-value">{costWords(at)}</span>
          <span className="chart__readout-label">{chosen === last ? "Today" : dayWords(at.day)} · {plural(at.answers, "answer")}</span>
        </div>
        <div className="cols" style={{ gap: 2, marginTop: "var(--s-4)", touchAction: "pan-y" }} role="slider" tabIndex={0} aria-label="Day" aria-valuemin={1} aria-valuemax={days.length}
             aria-valuenow={chosen + 1} aria-valuetext={`${dayWords(at.day)}: ${costWords(at)}, ${plural(at.answers, "answer")}`}
             onPointerMove={point} onPointerDown={point} onKeyDown={key} data-testid="usage-chart">
          {days.map((day, index) => (
            <span className="col" key={day.day} style={{ minWidth: 0 }}>
              <span className={`col__bar${index === chosen ? " col__bar--now" : ""}`} style={{ height: `${most > 0 ? (day.cost_usd / most) * 100 : 0}%` }} />
            </span>
          ))}
        </div>
        <div className="row" style={{ justifyContent: "space-between", marginTop: "var(--s-2)" }} aria-hidden="true">
          <span className="t-support">{dayWords(days[0].day)}</span><span className="t-support">Today</span>
        </div>
        <p className="chart__summary">{most > 0 && dearest ? `The most in one day was ${costWords(dearest)}, on ${dayWords(dearest.day)}.` : "Nothing with a known cost in these days."}</p>
        <details className="chart-alt">
          <summary>The same as a table</summary>
          <table className="table table--compact">
            <thead><tr><th scope="col">Day</th><th scope="col">Cost</th><th scope="col">Answers from Sprout</th></tr></thead>
            <tbody>{[...days].reverse().map((day) => <tr key={day.day}><th scope="row">{dayWords(day.day)}</th><td className="t-num">{costWords(day)}</td><td className="t-num">{day.answers.toLocaleString("en-US")}</td></tr>)}</tbody>
          </table>
        </details>
      </div>
    </div>
  );
}
