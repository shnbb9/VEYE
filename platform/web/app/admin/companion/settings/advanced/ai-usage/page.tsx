"use client";

import { useCallback, useEffect, useState } from "react";
import { AdvancedPage } from "@/components/admin/advanced-page";
import { Icon } from "@/components/admin/admin-chrome";
import { CostByDay } from "@/components/admin/usage/cost-by-day";
import { UsageLimitsCard } from "@/components/admin/usage/limits-card";
import { UsageByMember } from "@/components/admin/usage/by-member";
import { costWords, dayWords, getAiUsage, plural, type AiUsage, type ModelUse, type PeriodUse, type PurposeUse, type UsageAmount, type UsagePeriod } from "@/lib/ai-usage-api";

/* AI usage (owner, 28 Dec 2026): what Sprout and the other uses of a model
   cost, for what, and by whom. Read from daily totals the API keeps
   (app/usage); every figure is an estimate and says so. */

const PERIODS: { key: UsagePeriod; label: string }[] = [
  { key: "month", label: "This month so far" }, { key: "today", label: "Today" }, { key: "last_30_days", label: "Last 30 days" },
];

export default function AiUsagePage() {
  const [data, setData] = useState<AiUsage | null>(null);
  const [error, setError] = useState("");
  const [period, setPeriod] = useState<UsagePeriod>("month");

  const load = useCallback(() => {
    setError("");
    getAiUsage().then(setData).catch((reason) => setError(reason instanceof Error ? reason.message : "AI usage could not be loaded."));
  }, []);
  useEffect(load, [load]);

  return (
    <AdvancedPage active="ai-usage" title="AI usage" desc="What Sprout and the other AI parts of Veye cost, and who uses them. The dollars are estimated, at Google's published prices. Google's own bill is what counts.">
      {error && <p className="errorbar" role="alert" data-testid="usage-failed">{error} <button className="btn btn--ghost btn--sm" type="button" onClick={load}>Try again</button></p>}
      {!data && !error && <p className="loading-row" role="status">Loading…</p>}
      {data && (
        <div className="stackgap">
          <Notices data={data} />
          <div className="kpis" data-testid="usage-figures">
            {PERIODS.map(({ key, label }) => <Figure key={key} which={key} label={label} use={data.periods[key]} />)}
          </div>
          <CostByDay days={data.days} />
          <div className="modeswitch modeswitch--wrap" role="tablist" aria-label="Period for the lists below">
            {PERIODS.map(({ key, label }) => (
              <button key={key} className="modeswitch__btn" type="button" role="tab" aria-selected={period === key} onClick={() => setPeriod(key)}>{label}</button>
            ))}
          </div>
          <ByPurpose use={data.periods[period]} />
          <UsageByMember period={period} everyone={data.limits.messages_a_day} />
          <UsageLimitsCard limits={data.limits} onSaved={(limits) => setData({ ...data, limits })} />
          <p className="t-support" data-testid="usage-estimate-note">
            Estimated at Google&rsquo;s published prices, read {dayWords(data.prices_read, true)}. Google&rsquo;s bill is what counts: a free allowance or a discount is not in these figures.
            {" "}Days begin at midnight UTC.{data.counting_since ? ` Counted since ${dayWords(data.counting_since, true)}; nothing before that was measured.` : ""}
          </p>
        </div>
      )}
    </AdvancedPage>
  );
}

function Notices({ data }: { data: AiUsage }) {
  const said: { key: string; text: string }[] = [];
  if (data.answers_with === "stand_in") said.push({ key: "stand-in", text: "Sprout is using its built-in stand-in here, not an AI model. Its answers are counted, and they cost nothing." });
  if (data.answers_with === "not_set_up") said.push({ key: "not-set-up", text: "No AI model is set up here, so Sprout cannot answer and nothing new is being spent." });
  if (!data.counting_since) said.push({ key: "empty", text: "Nothing has been counted yet. The first answer Sprout gives will show here." });
  for (const change of data.price_changes) {
    const words = change.times === 2 ? "double" : `are ${change.times} times what they were`;
    said.push({
      key: change.model,
      text: change.on > data.today
        ? `Google's prices for ${change.model} ${words} on ${dayWords(change.on, true)}. The same use will cost more from that day.`
        : `Google's prices for ${change.model} changed on ${dayWords(change.on, true)}, to ${change.times} times what they were. Costs before and after that day are not alike.`,
    });
  }
  return <>{said.map(({ key, text }) => <div key={key} className="notice notice--quiet" data-testid={`usage-notice-${key}`}><Icon name="info" size={18} /><div>{text}</div></div>)}</>;
}

function Figure({ which, label, use }: { which: UsagePeriod; label: string; use: PeriodUse }) {
  return (
    <div className="kpi" data-testid={`usage-${which}`}>
      <span className="kpi__label">{label}</span>
      <span className="kpi__value" style={use.now.unpriced_calls > 0 ? { fontSize: 24 } : undefined}>{costWords(use.now)}</span>
      <span className="kpi__note">{plural(use.now.answers, "answer")} from Sprout</span>
      <span className="kpi__note">{compared(which, use)}</span>
    </div>
  );
}

/** Beside the same number of days before. Today is not over, so it is only set beside yesterday. */
function compared(which: UsagePeriod, { now, before, before_start, before_end }: PeriodUse): string {
  if (!before) return "Nothing earlier to compare with yet";
  const when = before_start === before_end ? dayWords(before_start) : `${dayWords(before_start)} to ${dayWords(before_end)}`;
  const then = `${costWords(before)}, ${plural(before.answers, "answer")}`;
  if (which === "today") return `Yesterday, all day: ${then}`;
  if (before.cost_usd <= 0 || now.unpriced_calls > 0 || before.unpriced_calls > 0) return `${when}: ${then}`;
  const change = Math.round(((now.cost_usd - before.cost_usd) / before.cost_usd) * 100);
  return `${change === 0 ? "About the same as" : `${Math.abs(change).toLocaleString("en-US")}% ${change > 0 ? "more" : "less"} than`} ${when} (${then})`;
}

/** Why the cost is not the whole of it, or nothing. */
function missing(use: UsageAmount | PurposeUse): string {
  if (use.unpriced_calls === 0) return "";
  const parts = [];
  if (use.unreported_calls > 0) parts.push(`the size of ${plural(use.unreported_calls, "request")} was not reported`);
  const noPrice = use.unpriced_calls - use.unreported_calls;
  if (noPrice > 0) parts.push(`the price of ${plural(noPrice, "request")} is not known`);
  return `Not in the cost: ${parts.join(", and ")}.`;
}

function ByPurpose({ use }: { use: PeriodUse }) {
  const most = Math.max(0, ...use.purposes.map((purpose) => purpose.cost_usd));
  return (
    <div className="card" data-testid="usage-by-purpose">
      <div className="card__head"><div><h2 className="card__title">What it was for</h2><p className="t-support">{period(use)}, the most expensive first.</p></div></div>
      <div className="card__body">
        {use.purposes.length === 0 && <p className="t-support">Nothing was used in this time.</p>}
        <div className="bars bars--wide">
          {use.purposes.map((purpose) => (
            <div key={purpose.key} data-purpose={purpose.key}>
              <div className="bar">
                <span className="bar__label"><b>{purpose.label}</b></span>
                <span className="bar__track" aria-hidden="true"><span className="bar__fill bar__fill--deep" style={{ width: `${purpose.cost_usd > 0 ? Math.max(2, Math.round((purpose.cost_usd / most) * 100)) : 0}%` }} /></span>
                <span className="bar__n">{costWords(purpose)}</span>
              </div>
              <p className="t-support" style={{ marginTop: 4 }}>
                {purpose.describes}. {plural(purpose.calls, "request")}{purpose.failed_calls > 0 ? `, ${purpose.failed_calls.toLocaleString("en-US")} without an answer` : ""}. {missing(purpose)}
              </p>
            </div>
          ))}
        </div>
        {use.purposes.length > 0 && (
          <details className="chart-alt">
            <summary>Which models, and how much they read and wrote</summary>
            <div className="table-wrap"><table className="table table--compact table--stack">
              <thead><tr><th scope="col">For</th><th scope="col">Model</th><th scope="col">Requests</th><th scope="col">Tokens read</th><th scope="col">Tokens written</th><th scope="col">Cost</th></tr></thead>
              <tbody>
                {use.purposes.flatMap((purpose) => purpose.models.map((model) => (
                  <tr key={`${purpose.key}-${model.provider}-${model.model}`}>
                    <td data-label="For">{purpose.label}</td>
                    <td data-label="Model">{model.stand_in ? "Built-in stand-in" : model.model}</td>
                    <td className="t-num" data-label="Requests">{model.calls.toLocaleString("en-US")}</td>
                    <td className="t-num" data-label="Tokens read">{tokens(model, model.input_tokens)}</td>
                    <td className="t-num" data-label="Tokens written">{tokens(model, model.output_tokens)}</td>
                    <td className="t-num" data-label="Cost">{model.unpriced_calls > model.unreported_calls && model.cost_usd === 0 ? "Price not known" : costWords(model)}</td>
                  </tr>
                )))}
              </tbody>
            </table></div>
          </details>
        )}
      </div>
    </div>
  );
}

function tokens(model: ModelUse, count: number): string {
  if (model.stand_in) return "None";
  if (count === 0 && model.unreported_calls > 0) return "Not reported";
  return `${count.toLocaleString("en-US")}${model.unreported_calls > 0 ? " or more" : ""}`;
}

const period = ({ start, end }: PeriodUse) => (start === end ? dayWords(start) : `${dayWords(start)} to ${dayWords(end)}`);
