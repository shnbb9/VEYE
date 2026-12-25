"use client";

import { useEffect, useState, type FormEvent } from "react";
import { AdvancedPage, Counts, TraceTable } from "@/components/admin/advanced-page";
import { getRetrievalDiagnostics, runDiagnosticQuery, runSampleQuery, type DiagnosticHit, type RetrievalDiagnostics } from "@/lib/admin-api";

export default function RetrievalDiagnosticsPage() {
  const [data, setData] = useState<RetrievalDiagnostics | null>(null);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<DiagnosticHit[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getRetrievalDiagnostics().then(setData).catch((reason) => setError(reason instanceof Error ? reason.message : "Diagnostics could not be loaded."));
  }, []);

  async function run(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true); setError("");
    try { setHits(await runDiagnosticQuery(query.trim(), [])); } catch (reason) { setError(reason instanceof Error ? reason.message : "The query failed."); } finally { setBusy(false); }
  }

  async function sample(key: string, question: string) {
    setBusy(true); setError(""); setQuery(question);
    try { setHits(await runSampleQuery(key)); } catch (reason) { setHits(null); setError(reason instanceof Error ? reason.message : "The query failed."); } finally { setBusy(false); }
  }

  return (
    <AdvancedPage active="retrieval-diagnostics" title="Retrieval Diagnostics" desc="What the approved-knowledge index holds and how recent retrievals scored. Try a synthetic question against the index — administrator text only, never member data.">
      {error && <p className="errorbar">{error}</p>}
      {data && (
        <div className="stackgap">
          <div className="card">
            <div className="card__head"><div><h2 className="card__title">Index</h2><p className="t-support">PostgreSQL + pgvector · embeddings: {data.index.embedding_model}</p></div></div>
            <div className="card__body">
              <div className="metric-row metric-row--wrap">
                <div className="metric"><div className="metric__body"><span className="metric__label">Retrievable sources</span><span className="metric__value">{data.index.sources_retrievable} / {data.index.sources_total}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Ingested documents</span><span className="metric__value">{data.index.documents_ingested}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Passages</span><span className="metric__value">{data.index.chunks_total}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Average top match</span><span className="metric__value">{data.average_top_score != null ? `${Math.round(data.average_top_score * 100)}%` : "—"}</span></div></div>
                <div className="metric"><div className="metric__body"><span className="metric__label">Empty retrievals</span><span className="metric__value">{data.empty_retrievals}</span></div></div>
              </div>
              <dl className="kv" style={{ marginTop: "var(--s-5)" }}><dt>Sources by status</dt><dd><Counts counts={data.index.sources_by_status} /></dd>
                <dt>Nearest passage used</dt><dd>{data.index.relevance_floor != null
                  ? `A match of ${Math.round(data.index.relevance_floor * 100)}% or more, as measured for this search. A match is about wording, not about being right.`
                  : "No limit has been measured for this search yet, so the nearest passages are used however far away they are."}</dd>
                {data.index.not_searchable && data.index.not_searchable.length > 0 && <><dt>Not indexed</dt><dd>{data.index.not_searchable.join(", ")}. Open Knowledge Sources and choose Index.</dd></>}</dl>
            </div>
          </div>
          <form className="card" method="post" onSubmit={run}>
            <div className="card__head"><div><h2 className="card__title">Run a diagnostic query</h2><p className="t-support">Searches only Active, approved sources — the same path Sprout uses.</p></div></div>
            <div className="card__body row gap-3 wrap">
              <input className="input" style={{ flex: "1 1 320px" }} placeholder="e.g. what does a lower Health Number mean" value={query} onChange={(event) => setQuery(event.target.value)} aria-label="Diagnostic query" />
              <button className="btn btn--primary" type="submit" disabled={busy || !query.trim()}>{busy ? "Searching…" : "Search the index"}</button>
            </div>
            <div className="card__body row gap-2 wrap" style={{ paddingTop: 0 }}>
              <span className="t-support">Or one of Veye&rsquo;s own questions:</span>
              {data.samples.map((s) => <button key={s.key} className="btn btn--ghost btn--sm btn--wrap" type="button" disabled={busy} onClick={() => void sample(s.key, s.question)}>{s.question}</button>)}
            </div>
            {hits && (
              <div className="card__body card__body--flush">
                {hits.length === 0 ? <p className="empty-row">No approved passage matched.</p> : (
                  <div className="rows">
                    {hits.map((hit) => (
                      <div key={hit.chunk_id} className="rowitem" style={{ gridTemplateColumns: "minmax(0,1fr) auto" }}>
                        <div>
                          <div className="rowitem__title">{hit.title} <span className="t-support">v{hit.source_version}{hit.heading ? ` · ${hit.heading}` : ""}</span></div>
                          <div className="rowitem__meta">{hit.excerpt}{hit.excerpt.length >= 280 ? "…" : ""}</div>
                          <div className="rowitem__meta mono">source {hit.source_id} · chunk {hit.chunk_id}</div>
                        </div>
                        <div className="rowitem__side stack gap-2">
                          <span className="chip chip--lime">match {Math.round(hit.score * 100)}%</span>
                          <span className={`chip chip--${hit.used ? "live" : "draft"}`}>{hit.used ? "Sprout would use this" : hit.why_not}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </form>
          <div className="card">
            <div className="card__head"><div><h2 className="card__title">Recent retrievals</h2></div></div>
            <div className="card__body card__body--flush"><TraceTable rows={data.recent} caption="Recent retrieval-backed turns" /></div>
          </div>
        </div>
      )}
    </AdvancedPage>
  );
}
