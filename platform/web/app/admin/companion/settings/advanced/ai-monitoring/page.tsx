"use client";

import { useEffect, useState } from "react";
import { AdvancedPage, Counts, TraceTable } from "@/components/admin/advanced-page";
import { Chip } from "@/components/admin/admin-chrome";
import {
  TRACE_RETENTION_DAYS, TRACE_RETENTION_LABELS, getAiMonitoring, getTraceRetention, setTraceRetention,
  type AiMonitoring, type TraceRetentionDays,
} from "@/lib/admin-api";

export default function AiMonitoringPage() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<AiMonitoring | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getAiMonitoring(days).then(setData).catch((reason) => setError(reason instanceof Error ? reason.message : "Monitoring could not be loaded."));
  }, [days]);

  return (
    <AdvancedPage active="ai-monitoring" title="AI Monitoring" desc="Every Sprout turn, as the masked telemetry record: pseudonymous member reference, provider and model, latency, tokens, policy decision, safety result, sources and feedback. Names, contact details and raw member text are never part of it.">
      <TraceRetention />
      {error && <p className="errorbar">{error}</p>}
      {data && (
        <div className="stackgap">
          <div className="card">
            <div className="card__head">
              <div><h2 className="card__title">Last {data.window_days} days</h2><p className="t-support">Environment {data.telemetry.environment} · exporters: {data.telemetry.exporters.join(", ")} · content capture {data.telemetry.capture_content ? "on (development)" : "off"} · Langfuse <Chip label={data.langfuse_status} tone={data.langfuse_status === "enabled" ? "live" : "archived"} /></p></div>
              {/* aria-selected is ignored on a plain button: it needs a tab
                  role, as Requests has, or the chosen window reaches the eye
                  only. */}
              <div className="modeswitch" role="tablist" aria-label="Reporting window">
                {[7, 30, 90].map((n) => <button key={n} className="modeswitch__btn" type="button" role="tab" aria-selected={days === n} onClick={() => setDays(n)}>{n} days</button>)}
              </div>
            </div>
            <div className="card__body">
              <div className="metric-row metric-row--wrap">
                <div className="metric"><div className="metric__body"><span className="metric__label">Sprout turns</span><span className="metric__value">{data.traces}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Model answers</span><span className="metric__value">{data.answered}</span></div></div>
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

/** The trace-record retention period. Unknown until the API answers: a load
 *  that failed leaves the choice disabled and says so, never a guessed period. */
function TraceRetention() {
  const [days, setDays] = useState<number | null>(null);
  const [failed, setFailed] = useState("");
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  function load() {
    setFailed("");
    getTraceRetention().then((answer) => setDays(answer.days))
      .catch((reason) => setFailed(reason instanceof Error ? reason.message : "The retention period could not be loaded."));
  }
  useEffect(() => { load(); }, []);

  async function choose(next: TraceRetentionDays) {
    setSaving(true); setNote(null);
    try {
      const saved = await setTraceRetention(next);
      setDays(saved.days);
      setNote({ tone: "ok", text: `Saved: trace records are kept for ${TRACE_RETENTION_LABELS[next]}.` });
    } catch (reason) {
      setNote({ tone: "error", text: reason instanceof Error ? reason.message : "The retention period could not be saved." });
    } finally { setSaving(false); }
  }

  const known = TRACE_RETENTION_DAYS.includes(days as TraceRetentionDays);
  return (
    <div className="card" data-testid="trace-retention">
      <div className="card__head">
        <div>
          <h2 className="card__title">Trace record retention</h2>
          <p className="t-support">Older trace records are deleted automatically.</p>
        </div>
        <div>
          <label className="sr-only" htmlFor="traceRetention">Keep trace records for</label>
          <select className="select" id="traceRetention" data-testid="trace-retention-select"
                  value={known ? String(days) : ""} disabled={days === null || saving}
                  onChange={(event) => void choose(Number(event.target.value) as TraceRetentionDays)}>
            {!known && <option value="" disabled>{days === null ? (failed ? "Not loaded" : "Loading…") : `${days} days`}</option>}
            {TRACE_RETENTION_DAYS.map((n) => <option key={n} value={n}>{TRACE_RETENTION_LABELS[n]}</option>)}
          </select>
        </div>
      </div>
      {(failed || note) && (
        <div className="card__body">
          {failed && (
            <p className="errorbar" role="alert" data-testid="trace-retention-failed">
              {failed} <button className="btn btn--ghost btn--sm" type="button" onClick={load}>Try again</button>
            </p>
          )}
          {note && <p className={note.tone === "error" ? "errorbar" : "t-support"} role={note.tone === "error" ? "alert" : "status"} data-testid="trace-retention-note">{note.text}</p>}
        </div>
      )}
    </div>
  );
}
