"use client";

import { useEffect, useState } from "react";
import { AdvancedPage, Counts, TraceTable } from "@/components/admin/advanced-page";
import { Chip } from "@/components/admin/admin-chrome";
import {
  CONVERSATION_RETENTION, CONVERSATION_RETENTION_LABELS, TRACE_RETENTION_DAYS, TRACE_RETENTION_LABELS,
  getAiMonitoring, getConversationRetention, getTraceRetention, setConversationRetention, setTraceRetention,
  type AiMonitoring, type ConversationRetention, type TraceRetentionDays, type Whose,
} from "@/lib/admin-api";

export default function AiMonitoringPage() {
  const [days, setDays] = useState(30);
  const [whose, setWhose] = useState<Whose>("all");
  const [data, setData] = useState<AiMonitoring | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getAiMonitoring(days, whose).then(setData).catch((reason) => setError(reason instanceof Error ? reason.message : "Monitoring could not be loaded."));
  }, [days, whose]);

  return (
    <AdvancedPage active="ai-monitoring" title="AI Monitoring" desc="Every Sprout turn, as the masked telemetry record: pseudonymous member reference, provider and model, latency, tokens, policy decision, safety result, sources and feedback. Names, contact details and raw member text are never part of it.">
      <TraceRetention />
      <ConversationRetentionCard />
      {error && <p className="errorbar">{error}</p>}
      {data && (
        <div className="stackgap">
          <div className="card">
            <div className="card__head">
              <div><h2 className="card__title">Last {data.window_days} days</h2><p className="t-support">Environment {data.telemetry.environment} · exporters: {data.telemetry.exporters.join(", ")} · content capture {data.telemetry.capture_content ? "on (development)" : "off"} · Langfuse <Chip label={data.langfuse_status} tone={data.langfuse_status === "enabled" ? "live" : "archived"} /></p></div>
              {/* aria-selected is ignored on a plain button: it needs a tab
                  role, as Requests has, or the chosen window reaches the eye
                  only. */}
              <div className="modeswitch modeswitch--keep" role="tablist" aria-label="Reporting window">
                {[7, 30, 90].map((n) => <button key={n} className="modeswitch__btn" type="button" role="tab" aria-selected={days === n} onClick={() => setDays(n)}>{n} days</button>)}
              </div>
            </div>
            <div className="card__body">
              <div className="modeswitch modeswitch--wrap" role="tablist" aria-label="Whose turns" style={{ marginBottom: "var(--s-5)" }}>
                {([["all", "Everyone", data.counts.members + data.counts.test + data.counts.not_recorded], ["members", "Members", data.counts.members], ["test", "Demo and test accounts", data.counts.test]] as const)
                  .map(([key, label, n]) => <button key={key} className="modeswitch__btn" type="button" role="tab" aria-selected={whose === key} onClick={() => setWhose(key)}>{label} · {n}</button>)}
              </div>
              {data.simulated > 0 && <p className="t-support" style={{ marginBottom: "var(--s-4)" }}>{data.simulated} of these answers came from the built-in stand-in, not from an AI model. Their speed and token figures are not a provider&rsquo;s.</p>}
              {whose === "all" && data.counts.not_recorded > 0 && <p className="t-support" style={{ marginBottom: "var(--s-4)" }}>{data.counts.not_recorded} older turns were recorded before Veye noted whose they were, so they are only counted under Everyone.</p>}
              <div className="metric-row metric-row--wrap">
                <div className="metric"><div className="metric__body"><span className="metric__label">Sprout turns</span><span className="metric__value">{data.traces}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Model answers</span><span className="metric__value">{data.answered}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Failed</span><span className="metric__value">{data.failed}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Average latency</span><span className="metric__value">{data.average_latency_ms != null ? `${data.average_latency_ms} ms` : "—"}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">p95 latency</span><span className="metric__value">{data.p95_latency_ms != null ? `${data.p95_latency_ms} ms` : "—"}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Tokens in / out</span><span className="metric__value">{data.input_tokens} / {data.output_tokens}</span></div></div>
              </div>
              <dl className="kv" style={{ marginTop: "var(--s-5)" }}>
                <dt>By provider</dt><dd><Counts counts={data.by_provider} /></dd>
                <dt>By policy outcome</dt><dd><Counts counts={data.by_outcome} /></dd>
                <dt>Errors</dt><dd><Counts counts={data.by_error} empty="No errors" /></dd>
                <dt>Feedback</dt><dd><Counts counts={data.feedback} empty="No feedback yet" /></dd>
              </dl>
            </div>
          </div>
          <div className="card">
            <div className="card__head"><div><h2 className="card__title">Recent turns</h2><p className="t-support">Member ref is an HMAC pseudonym; it links turns by the same member without identifying them.</p></div></div>
            <div className="card__body card__body--flush"><TraceTable rows={data.recent} caption="Recent Sprout turns" /></div>
          </div>
        </div>
      )}
    </AdvancedPage>
  );
}

/** A retention period chosen from a fixed list. Unknown until the API
 *  answers: a load that failed leaves the choice disabled and says so, never a
 *  guessed period. Choosing saves at once; nothing here deletes anything. */
function RetentionCard({ testId, selectId, title, note, label, options, load, save, savedText }: {
  testId: string; selectId: string; title: string; note: string; label: string;
  /** The confirmation, given the chosen option's label. */
  savedText: (chosen: string) => string;
  options: readonly { value: string; label: string }[];
  load: () => Promise<string>; save: (value: string) => Promise<string>;
}) {
  const [value, setValue] = useState<string | null>(null);
  const [failed, setFailed] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  function read() {
    setFailed("");
    load().then(setValue).catch((reason) => setFailed(reason instanceof Error ? reason.message : "The retention period could not be loaded."));
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { read(); }, []);

  async function choose(next: string) {
    setSaving(true); setSaved(null);
    try {
      const kept = await save(next);
      setValue(kept);
      const shown = options.find((option) => option.value === kept)?.label ?? kept;
      setSaved({ tone: "ok", text: savedText(shown) });
    } catch (reason) {
      setSaved({ tone: "error", text: reason instanceof Error ? reason.message : "The retention period could not be saved." });
    } finally { setSaving(false); }
  }

  const known = value !== null && options.some((option) => option.value === value);
  return (
    <div className="card" data-testid={testId}>
      <div className="card__head">
        <div>
          <h2 className="card__title">{title}</h2>
          <p className="t-support">{note}</p>
        </div>
        <div>
          <label className="sr-only" htmlFor={selectId}>{label}</label>
          <select className="select" id={selectId} data-testid={`${testId}-select`}
                  value={known ? value : ""} disabled={value === null || saving}
                  onChange={(event) => void choose(event.target.value)}>
            {!known && <option value="" disabled>{value === null ? (failed ? "Not loaded" : "Loading…") : value}</option>}
            {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </div>
      </div>
      {(failed || saved) && (
        <div className="card__body">
          {failed && (
            <p className="errorbar" role="alert" data-testid={`${testId}-failed`}>
              {failed} <button className="btn btn--ghost btn--sm" type="button" onClick={read}>Try again</button>
            </p>
          )}
          {saved && <p className={saved.tone === "error" ? "errorbar" : "t-support"} role={saved.tone === "error" ? "alert" : "status"} data-testid={`${testId}-note`}>{saved.text}</p>}
        </div>
      )}
    </div>
  );
}

const TRACE_OPTIONS = TRACE_RETENTION_DAYS.map((n) => ({ value: String(n), label: TRACE_RETENTION_LABELS[n] }));
const CONVERSATION_OPTIONS = CONVERSATION_RETENTION.map((r) => ({ value: String(r), label: CONVERSATION_RETENTION_LABELS[r] }));
const asConversationRetention = (value: string): ConversationRetention =>
  value === "until_account_deleted" ? value : (Number(value) as ConversationRetention);

/** How long Sprout's trace records are kept (owner, 24 Dec 2026). */
function TraceRetention() {
  return (
    <RetentionCard testId="trace-retention" selectId="traceRetention" title="Trace record retention"
                   note="Older trace records are deleted automatically." label="Keep trace records for" options={TRACE_OPTIONS}
                   savedText={(chosen) => `Saved: trace records are kept for ${chosen}.`}
                   load={async () => String((await getTraceRetention()).days)}
                   save={async (value) => String((await setTraceRetention(Number(value) as TraceRetentionDays)).days)} />
  );
}

/** How long Sprout conversations are kept (owner, 24 Dec 2026). The default
 *  keeps them until the member's account is deleted. */
function ConversationRetentionCard() {
  return (
    <RetentionCard testId="conversation-retention" selectId="conversationRetention" title="Sprout conversation retention"
                   note="Conversations older than this are deleted automatically. Conversations linked to a safety hand-over are always kept."
                   label="Keep Sprout conversations" options={CONVERSATION_OPTIONS}
                   savedText={(chosen) => chosen === CONVERSATION_RETENTION_LABELS.until_account_deleted
                     ? "Saved: Sprout conversations are kept until the member's account is deleted."
                     : `Saved: Sprout conversations are kept for ${chosen}.`}
                   load={async () => String((await getConversationRetention()).retention)}
                   save={async (value) => String((await setConversationRetention(asConversationRetention(value))).retention)} />
  );
}
