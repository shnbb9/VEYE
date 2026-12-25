"use client";

import { useEffect, useState } from "react";
import { AdvancedPage } from "@/components/admin/advanced-page";
import { Chip, Icon, fmtDate } from "@/components/admin/admin-chrome";
import { getProviderStatus, testProviders, type ProviderStatus, type Readiness } from "@/lib/admin-api";

const STATE: Record<Readiness["state"], { label: string; tone: string }> = {
  simulated: { label: "Built-in stand-in", tone: "info" },
  not_set_up: { label: "Not set up", tone: "error" },
  untested: { label: "Set up, not tested", tone: "attention" },
  working: { label: "Working when last tested", tone: "live" },
  failing: { label: "Not working when last tested", tone: "error" },
};
const TONE = { passed: "live", failed: "error", skipped: "draft" } as const;
const WORD = { passed: "Passed", failed: "Failed", skipped: "Not run" } as const;

const SECTIONS: { key: keyof ProviderStatus; title: string; note: string }[] = [
  { key: "auth_provider", title: "Authentication", note: "Who someone is, and what they may do, are separate: Google Cloud Identity Platform is the selected production authentication, and every authorization decision — member profile, administrator access, portal isolation, session revocation — stays in the Veye API whichever provider is in use. The development provider holds password hashes here." },
  { key: "email", title: "Email", note: "Which transport is actually in use is below: mode reads development while messages go to the Mailpit mailbox, and production once a real relay is configured. Google Workspace SMTP is the selected production transport. No password is shown here." },
  { key: "llm", title: "Language model", note: "The Companion talks to the model only through the LLMProvider interface. Absence of a provider is reported, never worked around. Gemini is reached through the Developer API or through Vertex AI, whichever the setting says; one never stands in for the other." },
  { key: "embeddings", title: "Embeddings", note: "What approved knowledge is searched with. Each provider keeps an index of its own: after a change the approved sources are written into the new one first (reindex-knowledge), and until they are, a search is refused rather than answered from part of them. Changing back is changing the setting back." },
  { key: "object_store", title: "Object store", note: "The original source documents behind approved knowledge: local files in development, and a Google Cloud Storage bucket of its own in production. Which one is in use is below." },
  { key: "telemetry", title: "Telemetry", note: "All records are masked before export. The database exporter feeds these screens." },
  { key: "langfuse", title: "Langfuse", note: "Optional development observability. Keys are never displayed; only whether they are present." },
  { key: "database", title: "Database", note: "PostgreSQL with the pgvector extension." },
];

export default function ProviderStatusPage() {
  const [data, setData] = useState<ProviderStatus | null>(null);
  const [error, setError] = useState("");
  const [testing, setTesting] = useState(false);
  const [testError, setTestError] = useState("");

  useEffect(() => {
    getProviderStatus().then(setData).catch((reason) => setError(reason instanceof Error ? reason.message : "Provider status could not be loaded."));
  }, []);

  async function test() {
    if (testing) return;
    setTesting(true); setTestError("");
    try {
      const readiness = await testProviders();
      setData((now) => now && ({ ...now, readiness }));
    } catch (reason) { setTestError(reason instanceof Error ? reason.message : "The test did not run."); } finally { setTesting(false); }
  }

  return (
    <AdvancedPage active="provider-status" title="Provider Status" desc={data ? `Environment: ${data.environment}. Which replaceable services are connected, and which remain client decisions. No secrets are shown here.` : "Loading…"}>
      {error && <p className="errorbar">{error}</p>}
      {data && (
        <div className="stackgap">
        <section className="card" data-testid="ai-readiness">
          <div className="card__head">
            <div><h2 className="card__title">Is Sprout&rsquo;s AI working?</h2><p className="t-support">{data.readiness.says}
              {data.readiness.partly_simulated ? " Only one of the two AI services is a real one here: the language model and the search are set separately." : ""}</p></div>
            <Chip label={STATE[data.readiness.state].label} tone={STATE[data.readiness.state].tone} />
          </div>
          <div className="card__body stack gap-4">
            {testError && <p className="errorbar" role="alert">{testError}</p>}
            <div className="row gap-3 wrap">
              <button className="btn btn--primary" type="button" onClick={() => void test()} disabled={testing}>{testing ? "Testing…" : "Test the connection"}</button>
              <span className="t-support">Asks questions Veye wrote, never a member&rsquo;s. With a real provider it uses two short model calls.</span>
            </div>
            <div aria-live="polite">
              {data.readiness.last ? (
                <>
                  <p className="t-support">Last tested {fmtDate(data.readiness.last.at)} by {data.readiness.last.by}.{" "}
                    {data.readiness.last_success_at ? `Last time every check passed: ${fmtDate(data.readiness.last_success_at)}.` : "Every check has not passed yet with this set-up."}</p>
                  <div className="rows">
                    {data.readiness.last.checks.map((check) => (
                      <div key={check.key} className="rowitem" style={{ gridTemplateColumns: "minmax(0,1fr) auto" }}>
                        <div>
                          <div className="rowitem__title">{check.label}</div>
                          {check.explanation && <div className="rowitem__meta">{check.explanation}</div>}
                          {check.status === "skipped" && <div className="rowitem__meta">Not run, because a step before it did not pass.</div>}
                          {check.status === "passed" && <div className="rowitem__meta">{check.simulated ? "By the built-in stand-in. No AI provider was contacted." : check.latency_ms != null ? `${check.latency_ms} ms` : ""}</div>}
                        </div>
                        <span className="rowitem__side"><Chip label={WORD[check.status]} tone={check.status === "passed" && check.simulated ? "info" : TONE[check.status]} /></span>
                      </div>
                    ))}
                  </div>
                </>
              ) : <p className="t-support">Not tested yet with this set-up.</p>}
            </div>
          </div>
          <div className="card__foot"><span className="t-support"><Icon name="lock" size={14} /> Credentials are kept on the server and are never shown, entered or changed here.</span></div>
        </section>
        <div className="grid grid--2">
          {SECTIONS.map((section) => {
            const values = data[section.key] as Record<string, unknown>;
            return (
              <div key={section.key} className="card">
                <div className="card__head"><div><h2 className="card__title">{section.title}</h2><p className="t-support">{section.note}</p></div></div>
                <div className="card__body">
                  <dl className="kv">
                    {Object.entries(values).map(([key, value]) => (
                      <div key={key} style={{ display: "contents" }}>
                        <dt>{key.replace(/_/g, " ")}</dt>
                        <dd>{value === null || value === undefined ? "—" : typeof value === "boolean" ? (value ? "yes" : "no") : String(value)}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              </div>
            );
          })}
        </div>
        </div>
      )}
    </AdvancedPage>
  );
}
