"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Drawer, Field } from "@/components/admin/drawer";
import { Icon } from "@/components/admin/admin-chrome";
import { getKnowledgePassages, testKnowledgeSource, type DiagnosticHit, type KnowledgePassages, type KnowledgeSource } from "@/lib/admin-api";

/* What was read out of a document, before anybody approves it, and what it
   would give Sprout for a question. Trying it answers no member. */
export function SourceCheck({ source, onClose, onActivate }: { source: KnowledgeSource; onClose: () => void; onActivate?: () => void }) {
  const [read, setRead] = useState<KnowledgePassages | null>(null);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<DiagnosticHit[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    getKnowledgePassages(source.id).then((data) => { if (!gone) setRead(data); })
      .catch((reason) => { if (!gone) setError(reason instanceof Error ? reason.message : "The passages could not be loaded."); });
    return () => { gone = true; };
  }, [source.id]);

  async function run(event: FormEvent) {
    event.preventDefault();
    if (!query.trim() || busy) return;
    setBusy(true); setError("");
    try { setHits(await testKnowledgeSource(source.id, query.trim())); }
    catch (reason) { setHits(null); setError(reason instanceof Error ? reason.message : "The question could not be tried."); } finally { setBusy(false); }
  }

  return (
    <Drawer eyebrow="Check a source" title={source.title} onClose={onClose}
            desc={`Version ${source.version}${source.current_document ? ` · ${source.current_document.filename}` : ""}. ${source.availability_note}`}
            foot={<>
              <button className="btn btn--secondary" type="button" onClick={onClose}>Close</button>
              {onActivate && <button className="btn btn--primary" type="button" onClick={onActivate}>Activate</button>}
            </>}>
      <div className="stack gap-5">
        {error && <p className="errorbar" role="alert">{error}</p>}
        {read?.note && <div className={`notice${source.current_document?.needs_checking ? "" : " notice--quiet"}`}><Icon name="info" size={18} /><div>{read.note}</div></div>}
        <form method="post" onSubmit={run} className="stack gap-3">
          <Field id="sc-query" label="Try a question" hint="See which passages of this document would be found. Nothing about a real person, please.">
            <input className="input" id="sc-query" value={query} maxLength={300} onChange={(event) => setQuery(event.target.value)} />
          </Field>
          <div><button className="btn btn--secondary btn--sm" type="submit" disabled={busy || !query.trim()}>{busy ? "Looking…" : "Try it"}</button></div>
          {hits && (
            <div aria-live="polite" className="stack gap-2">
              {hits.length === 0 ? <p className="t-support">Nothing was found.</p> : hits.map((hit) => (
                <div key={hit.chunk_id} className="rowitem__meta"><strong>{hit.used ? `Would be used (match ${Math.round(hit.score * 100)}%)` : `${hit.why_not} (match ${Math.round(hit.score * 100)}%)`}</strong>
                  {hit.heading ? ` · ${hit.heading}` : ""}<br />{hit.excerpt}</div>
              ))}
            </div>
          )}
        </form>
        <section className="stack gap-3" aria-label="Passages">
          <h3 style={{ fontSize: 16 }}>What was read{read ? `: ${read.total} passage${read.total === 1 ? "" : "s"}` : ""}</h3>
          {!read && !error && <p className="loading-row">Loading…</p>}
          {read && read.passages.length < read.total && <p className="t-support">The first {read.passages.length} are shown.</p>}
          {read?.passages.map((passage) => (
            <div key={passage.ordinal} className="card"><div className="card__body">
              {passage.heading && <div className="rowitem__title">{passage.heading}</div>}
              <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", margin: 0 }}>{passage.text}</p>
            </div></div>
          ))}
        </section>
      </div>
    </Drawer>
  );
}
