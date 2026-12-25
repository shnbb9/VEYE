"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ask } from "@/components/confirm-dialog";
import { Chip, Icon, fmtDate } from "@/components/admin/admin-chrome";
import { CompanionPage } from "@/components/admin/companion-page";
import { SourceCheck } from "@/components/admin/source-check";
import {
  attachKnowledgeDocument, createKnowledgeSource, getKnowledgeOptions, indexKnowledgeSource, listKnowledgeSources, listQaFixtures, qaFixtureUrl,
  transitionKnowledgeSource, updateKnowledgeSource, type KnowledgeSource, type KnowledgeSourceInput, type QaFixture,
} from "@/lib/admin-api";

/* Where each source has got to, in the words of the person who has to act on
   it. The server decides; `availability_note` says what to do next. */
const AVAILABILITY: Record<KnowledgeSource["availability"], { label: string; tone: string }> = {
  answering: { label: "Sprout uses this", tone: "live" },
  ready_to_activate: { label: "Ready to activate", tone: "info" },
  not_indexed: { label: "Needs indexing", tone: "attention" },
  no_document: { label: "No document", tone: "draft" },
  unreadable: { label: "Could not be read", tone: "error" },
  archived: { label: "Not in use", tone: "archived" },
};
const ACCEPT = ".docx,.pdf,.md,.markdown,.txt,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/pdf,text/markdown,text/plain";
const MOST_BYTES = 5 * 1024 * 1024;

type Options = { types: string[]; scopes: Record<string, string>; statuses: string[] };
const EMPTY: KnowledgeSourceInput = { title: "", type: "VEYE educational document", scope_key: "help", description: "", reference_label: "", effective_date: null };

export default function KnowledgeSourcesPage() {
  const [sources, setSources] = useState<KnowledgeSource[] | null>(null);
  const [options, setOptions] = useState<Options | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; input: KnowledgeSourceInput } | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [checking, setChecking] = useState<KnowledgeSource | null>(null);
  const [fixtures, setFixtures] = useState<QaFixture[]>([]);

  const load = useCallback(() => {
    listKnowledgeSources().then(setSources).catch((reason) => setError(reason instanceof Error ? reason.message : "Sources could not be loaded."));
  }, []);

  useEffect(() => { load(); getKnowledgeOptions().then(setOptions).catch(() => setOptions(null)); void listQaFixtures().then(setFixtures); }, [load]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!editing) return;
    setBusy("save"); setError("");
    try {
      const input = { ...editing.input, reference_label: editing.input.reference_label || null, effective_date: editing.input.effective_date || null };
      if (editing.id) await updateKnowledgeSource(editing.id, input); else await createKnowledgeSource(input);
      setNotice(editing.id ? "Source saved." : "Source added as Draft. Attach a document, then activate it.");
      setEditing(null);
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The source could not be saved.");
    } finally { setBusy(null); }
  }

  async function transition(source: KnowledgeSource, action: "activate" | "deactivate" | "archive" | "restore") {
    if (action === "archive" && !(await ask({ title: `Archive "${source.title}"?`, text: "It is retained as an archived record and is never permanently deleted.", confirm: "Archive" }))) return;
    setBusy(source.id); setError("");
    try {
      const updated = await transitionKnowledgeSource(source.id, action);
      setNotice(`${updated.title}: ${updated.status}${action === "activate" ? ` — approved by ${updated.approved_by}` : ""}.`);
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The change could not be saved.");
    } finally { setBusy(null); }
  }

  async function attach(source: KnowledgeSource, file: File | undefined) {
    if (!file) return;
    if (file.size > MOST_BYTES) { setError(`${file.name} is larger than 5 MB. Divide it, or save it without its pictures.`); return; }
    if (source.status === "Active" && !(await ask({
      title: `Replace the document of "${source.title}"?`,
      text: "Sprout stops using this source until you have looked at the new version and activated it. The version it uses now is kept in the history. If the new file cannot be read, nothing changes.",
      confirm: "Replace",
    }))) return;
    setBusy(source.id); setError(""); setNotice("");
    try {
      const updated = await attachKnowledgeDocument(source.id, file);
      const doc = updated.current_document;
      if (updated.failed_upload) setError(`${file.name} could not be read: ${updated.failed_upload.ingestion_error ?? "unknown reason"} ${updated.retrievable ? "Sprout goes on using the version it had." : ""}`.trim());
      else if (doc?.ingestion_status === "ingested") {
        setNotice(`${file.name} was read into ${doc.chunk_count} passage${doc.chunk_count === 1 ? "" : "s"} (version ${updated.version}). Check them, then activate the source.`);
        setChecking(updated);
      } else setError(`${file.name} could not be read: ${doc?.ingestion_error ?? "unknown reason"}`);
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The document could not be attached.");
    } finally { setBusy(null); }
  }

  async function index(source: KnowledgeSource) {
    setBusy(source.id); setError(""); setNotice("");
    try {
      const updated = await indexKnowledgeSource(source.id);
      setNotice(`${updated.title} is indexed. ${updated.availability_note}`);
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The source could not be indexed.");
    } finally { setBusy(null); }
  }

  const storage = sources?.[0]?.storage ?? "local-file";

  return (
    <CompanionPage active="knowledge" actions={<button className="btn btn--primary" type="button" onClick={() => setEditing({ id: null, input: EMPTY })}><Icon name="plus" size={18} /> Add source</button>}>
      {error && <p className="errorbar" role="alert">{error}</p>}
      {notice && <div className="notice notice--quiet" role="status" style={{ marginBottom: "var(--s-4)" }}><Icon name="info" size={18} /><div>{notice}</div></div>}

      {editing && options && (
        <form className="card" style={{ marginBottom: "var(--s-5)" }} method="post" onSubmit={save}>
          <div className="card__head"><div><h2 className="card__title">{editing.id ? "View / edit source" : "Add source"}</h2>
            <p className="t-support">A source holds one document at a time and keeps the earlier versions. It starts as a Draft: Sprout does not use it until you attach a document and activate it.</p></div></div>
          <div className="card__body inline-form">
            <div className="field"><label htmlFor="ks-title">Source title</label><input className="input" id="ks-title" required value={editing.input.title} onChange={(e) => setEditing({ ...editing, input: { ...editing.input, title: e.target.value } })} /></div>
            <div className="field"><label htmlFor="ks-type">Source type</label>
              <select className="select" id="ks-type" value={editing.input.type} onChange={(e) => setEditing({ ...editing, input: { ...editing.input, type: e.target.value } })}>
                {options.types.map((type) => <option key={type} value={type}>{type}</option>)}
              </select></div>
            <div className="field"><label htmlFor="ks-scope">Scope</label>
              <select className="select" id="ks-scope" value={editing.input.scope_key} onChange={(e) => setEditing({ ...editing, input: { ...editing.input, scope_key: e.target.value } })}>
                {Object.entries(options.scopes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select></div>
            <div className="field"><label htmlFor="ks-ref">Filename or URL label (optional)</label><input className="input" id="ks-ref" value={editing.input.reference_label ?? ""} onChange={(e) => setEditing({ ...editing, input: { ...editing.input, reference_label: e.target.value } })} /></div>
            <div className="field"><label htmlFor="ks-date">Effective date (optional)</label><input className="input" id="ks-date" type="date" value={editing.input.effective_date ?? ""} onChange={(e) => setEditing({ ...editing, input: { ...editing.input, effective_date: e.target.value || null } })} /></div>
            <div className="field field--wide"><label htmlFor="ks-desc">Short description</label><textarea className="textarea" id="ks-desc" rows={3} value={editing.input.description} onChange={(e) => setEditing({ ...editing, input: { ...editing.input, description: e.target.value } })} /></div>
          </div>
          <div className="card__foot">
            <button className="btn btn--secondary" type="button" onClick={() => setEditing(null)}>Cancel</button>
            <button className="btn btn--primary" type="submit" disabled={busy === "save"}>{editing.id ? "Save source" : "Add source"}</button>
          </div>
        </form>
      )}

      <section className="card">
        <div className="card__head">
          <div><h2 className="card__title">Knowledge Sources</h2>
            <p className="t-support">What Sprout may answer from. Attach a document, check what was read from it, then activate the source. Sprout uses Active sources only.</p></div>
        </div>
        <div className="card__body card__body--flush">
          <div className="rows">
            {/* `&& !error`: the list stays null when the request fails, so
                without this the screen showed the error bar AND went on saying
                it was loading, for ever. */}
            {sources === null && !error && <p className="loading-row">Loading…</p>}
            {sources?.map((source) => {
              const doc = source.current_document;
              const where = AVAILABILITY[source.availability];
              const working = busy === source.id;
              return (
                <div key={source.id} className="rowitem" style={{ gridTemplateColumns: "44px minmax(0,1fr) auto" }}>
                  <span className={`rowitem__icon${source.retrievable ? "" : " rowitem__icon--off"}`}><Icon name="file-text" size={18} /></span>
                  <div>
                    <div className="rowitem__title">{source.title} <span className="t-support">v{source.version}</span></div>
                    <div className="rowitem__meta">{source.type} · {source.scope_label}{source.reference_label ? ` · ${source.reference_label}` : ""}</div>
                    <div className="rowitem__meta">
                      {doc ? <>Document: {doc.filename}
                        {doc.ingestion_status === "ingested" ? ` · ${doc.chunk_count} passage${doc.chunk_count === 1 ? "" : "s"}` : doc.ingestion_error ? ` · ${doc.ingestion_error}` : ""}
                        {/* What the reader left behind — images, pages with no text layer. */}
                        {doc.ingestion_status === "ingested" && doc.extraction_note && !doc.needs_checking ? ` · ${doc.extraction_note}` : ""}</> : "No document attached"}
                      {" · "}Updated {fmtDate(source.updated_at)}
                      {source.approved_at && <> · Approved by {source.approved_by} on {fmtDate(source.approved_at)}</>}
                    </div>
                    <div className="rowitem__meta" data-testid="source-availability"><Chip label={where.label} tone={where.tone} /> {source.availability_note}</div>
                    {doc?.needs_checking && doc.extraction_note && <div className="notice" style={{ marginTop: 6 }}><Icon name="info" size={16} /><div>{doc.extraction_note}</div></div>}
                    {source.failed_upload && <div className="notice" style={{ marginTop: 6 }}><Icon name="info" size={16} /><div>The last upload, {source.failed_upload.filename}, could not be read and replaced nothing. {source.failed_upload.ingestion_error}</div></div>}
                    {source.status !== "Archived" && (
                      <label className="filelabel t-support" style={{ marginTop: 6 }}>
                        {working ? "Working…" : `${doc ? "Attach a new version" : "Attach document"} (.docx, .pdf, .md or .txt, up to 5 MB)`}
                        <input type="file"
                          accept={ACCEPT}
                          disabled={working}
                               onChange={(event) => { void attach(source, event.target.files?.[0]); event.target.value = ""; }} />
                      </label>
                    )}
                  </div>
                  <div className="rowitem__side row gap-2 wrap">
                    <Chip label={source.status} />
                    {doc?.ingestion_status === "ingested" && <button className="btn btn--secondary btn--sm" type="button" onClick={() => setChecking(source)}>Check</button>}
                    {source.availability === "not_indexed" && <button className="btn btn--primary btn--sm" type="button" disabled={working} onClick={() => void index(source)}>{working ? "Indexing…" : "Index"}</button>}
                    {source.status !== "Archived" && <button className="btn btn--secondary btn--sm" type="button" onClick={() => setEditing({ id: source.id, input: { title: source.title, type: source.type, scope_key: source.scope_key, description: source.description, reference_label: source.reference_label ?? "", effective_date: source.effective_date } })}>View / edit</button>}
                    {source.status === "Archived"
                      ? <button className="btn btn--ghost btn--sm" type="button" disabled={busy === source.id} onClick={() => void transition(source, "restore")}>Restore</button>
                      : <>
                          <button className="btn btn--ghost btn--sm" type="button" disabled={busy === source.id || (source.status !== "Active" && doc?.ingestion_status !== "ingested")}
                                  title={source.status !== "Active" && doc?.ingestion_status !== "ingested" ? "Attach an ingested document first" : undefined}
                                  onClick={() => void transition(source, source.status === "Active" ? "deactivate" : "activate")}>
                            {source.status === "Active" ? "Deactivate" : "Activate"}
                          </button>
                          <button className="btn btn--ghost btn--sm" type="button" disabled={busy === source.id} onClick={() => void transition(source, "archive")}>Archive</button>
                        </>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
        <div className="card__foot"><span className="t-support">Archiving keeps the source record, its documents and its history. Nothing is permanently deleted from this screen. Documents are kept in: {storage === "local-file" ? "this environment's own disk" : storage}.</span></div>
      </section>

      {fixtures.length > 0 && (
        <section className="card" style={{ marginTop: "var(--s-5)" }} data-testid="qa-fixtures">
          <div className="card__head"><div><h2 className="card__title">Test documents</h2>
            <p className="t-support">Shown on a local test stack only. Each holds a fact found nowhere else. Download one, add a source with the title given, and attach it: it is then known to be made up, and may be used with a developer key.</p></div></div>
          <div className="card__body card__body--flush"><div className="rows">
            {fixtures.map((fixture) => (
              <div key={fixture.name} className="rowitem" style={{ gridTemplateColumns: "minmax(0,1fr) auto" }}>
                <div><div className="rowitem__title">{fixture.filename}</div>
                  <div className="rowitem__meta">Title: {fixture.suggested_title} · Ask: {fixture.question} · The answer holds: {fixture.expects}</div></div>
                <a className="rowitem__side btn btn--ghost btn--sm" href={qaFixtureUrl(fixture.name)} download={fixture.filename}>Download</a>
              </div>
            ))}
          </div></div>
        </section>
      )}

      {checking && <SourceCheck source={checking} onClose={() => setChecking(null)}
                                onActivate={checking.availability === "ready_to_activate" ? () => { const source = checking; setChecking(null); void transition(source, "activate"); } : undefined} />}
    </CompanionPage>
  );
}
