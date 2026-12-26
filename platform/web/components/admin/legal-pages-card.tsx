"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ask } from "@/components/confirm-dialog";
import { Chip, fmtDate } from "@/components/admin/admin-chrome";
import { RichTextEditor, domToDoc, type RichDoc } from "@/components/admin/rich-text-editor";
import { apiJson, postJson } from "@/lib/api";
import { useUnsavedChanges } from "@/lib/unsaved";

/* Settings -> Privacy and Terms (owner, 26 Dec 2026). The Privacy Policy and
   the Terms are edited here with a preview beside the editor. Saving keeps a
   draft; publishing makes the next version, which the site shows at once.
   Until a page is published the site keeps the wording built into it, and
   the editor starts from that wording. The words travel as a document tree,
   never HTML: the server renders the page with every text node escaped. */

type Page = "privacy" | "terms";
type LegalValue = { title: string; doc: RichDoc };
type LegalState = {
  page: Page; label: string;
  current: { version: number; title: string; doc: RichDoc; html: string; published_at: string | null; published_by: string } | null;
  draft: { title: string; doc: RichDoc; saved_at: string | null; saved_by: string } | null;
  history: { version: number; published_at: string | null; published_by: string }[];
};

const PAGES: { key: Page; label: string; path: string }[] = [
  { key: "privacy", label: "Privacy Policy", path: "/privacy" },
  { key: "terms", label: "Terms and Conditions", path: "/terms" },
];
const BASE = "/api/v1/admin/legal";

/** The wording the site shows now, read from the page itself. */
async function siteWording(path: string): Promise<RichDoc | null> {
  try {
    const response = await fetch(path, { cache: "no-store" });
    if (!response.ok) return null;
    const html = new DOMParser().parseFromString(await response.text(), "text/html");
    const body = html.querySelector<HTMLElement>(".terms");
    return body ? domToDoc(body) : null;
  } catch { return null; }
}

export function LegalPagesCard() {
  const [page, setPage] = useState<Page>("privacy");
  const [state, setState] = useState<LegalState | null>(null);
  const [value, setValue] = useState<LegalValue | null>(null);
  const [opened, setOpened] = useState("");
  const [previewHtml, setPreviewHtml] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [editorKey, setEditorKey] = useState(0);
  const changed = value !== null && JSON.stringify(value) !== opened;
  useUnsavedChanges(changed);

  const start = useCallback(async (next: LegalState) => {
    const info = PAGES.find((p) => p.key === next.page)!;
    let initial: LegalValue | null = next.draft ? { title: next.draft.title, doc: next.draft.doc }
      : next.current ? { title: next.current.title, doc: next.current.doc } : null;
    if (!initial) {
      const doc = await siteWording(info.path);
      initial = { title: info.label, doc: doc ?? { blocks: [] } };
    }
    setState(next);
    setValue(initial);
    setOpened(JSON.stringify(initial));
    setPreviewHtml("");
    setEditorKey((k) => k + 1);
  }, []);

  useEffect(() => {
    let live = true;
    setState(null); setValue(null); setNote(null);
    apiJson<LegalState>(`${BASE}/${page}`)
      .then((next) => { if (live) void start(next); })
      .catch((reason) => { if (live) setNote({ tone: "error", text: reason instanceof Error ? reason.message : "The page could not be loaded." }); });
    return () => { live = false; };
  }, [page, start]);

  // The preview follows the editor, a moment after typing stops.
  const latest = useRef(0);
  useEffect(() => {
    if (!value) return;
    const ticket = ++latest.current;
    const timer = setTimeout(() => {
      postJson<{ title: string; html: string }>(`${BASE}/${page}/preview`, value)
        .then((result) => { if (ticket === latest.current) setPreviewHtml(result.html); })
        .catch(() => { if (ticket === latest.current) setPreviewHtml(""); });
    }, 400);
    return () => clearTimeout(timer);
  }, [value, page]);

  async function choose(next: Page) {
    if (next === page) return;
    if (changed && !(await ask({ title: "Leave without saving?", text: "Your changes to this page have not been saved.",
      confirm: "Leave without saving", cancel: "Keep editing", danger: true }))) return;
    setPage(next);
  }

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label); setNote(null);
    try { await action(); }
    catch (reason) { setNote({ tone: "error", text: reason instanceof Error ? reason.message : "That did not work. Try again." }); }
    finally { setBusy(null); }
  }

  const save = () => run("save", async () => {
    if (!value) return;
    const next = await postJson<LegalState>(`${BASE}/${page}/draft`, value, "PUT");
    setState(next); setOpened(JSON.stringify(value));
    setNote({ tone: "ok", text: "Draft saved. The site still shows the published wording." });
  });

  const publish = () => run("publish", async () => {
    if (!value || !state) return;
    if (!(await ask({ title: `Publish the ${state.label}?`, text: `The site shows these words at ${PAGES.find((p) => p.key === page)!.path} as soon as you publish. Earlier versions stay in the history.`,
      confirm: "Publish", cancel: "Not yet" }))) return;
    if (changed) await postJson<LegalState>(`${BASE}/${page}/draft`, value, "PUT");
    const next = await postJson<LegalState>(`${BASE}/${page}/publish`, {});
    await start(next);
    setNote({ tone: "ok", text: `Version ${next.current?.version} is live.` });
  });

  const discard = () => run("discard", async () => {
    if (!(await ask({ title: "Discard the draft?", text: "The saved draft is removed. The published wording does not change.",
      confirm: "Discard draft", cancel: "Keep it", danger: true }))) return;
    const next = await apiJson<LegalState>(`${BASE}/${page}/draft`, { method: "DELETE" });
    await start(next);
    setNote({ tone: "ok", text: "Draft discarded." });
  });

  const info = PAGES.find((p) => p.key === page)!;
  return (
    <div className="card" data-testid="legal-pages">
      <div className="card__head">
        <div>
          <h2 className="card__title">Privacy and Terms</h2>
          <p className="t-support">The words on the public Privacy Policy and Terms pages. Have counsel approve a change before you publish it.</p>
        </div>
      </div>
      <div className="card__body stack gap-4">
        <div className="modeswitch modeswitch--wrap" role="tablist" aria-label="Which page">
          {PAGES.map((p) => (
            <button key={p.key} className="modeswitch__btn" type="button" role="tab" aria-selected={page === p.key} onClick={() => void choose(p.key)} data-testid={`legal-tab-${p.key}`}>{p.label}</button>
          ))}
        </div>

        {!state || !value ? (note ? <p className="errorbar" role="alert">{note.text}</p> : <p className="loading-row">Loading&hellip;</p>) : (
          <>
            <div className="row gap-2 wrap" style={{ alignItems: "center" }}>
              {state.current
                ? <span className="t-support" data-testid="legal-live">Live: version {state.current.version}, published {fmtDate(state.current.published_at)} by {state.current.published_by}.</span>
                : <span className="t-support" data-testid="legal-live">Nothing published here yet: the site shows the wording built into it, which the editor starts from.</span>}
              {state.draft && <Chip label="Unpublished draft" tone="attention" />}
              {changed && <Chip label="Unsaved changes" tone="draft" />}
            </div>

            <div className="legal-edit" style={{ display: "grid", gap: 20, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 420px), 1fr))", alignItems: "start" }}>
              <div className="stack gap-3">
                <div className="field">
                  <label className="field__label" htmlFor="legalTitle">Title</label>
                  <input className="input" id="legalTitle" maxLength={120} value={value.title} onChange={(e) => setValue({ ...value, title: e.target.value })} data-testid="legal-title" />
                </div>
                <RichTextEditor key={editorKey} id="legalBody" label="Wording" value={value.doc} onChange={(doc) => setValue({ ...value, doc })} testId="legal-body" />
              </div>
              <section aria-label="Preview" className="stack gap-2">
                <h3 className="t-eyebrow">Preview</h3>
                <div className="legal-preview" data-testid="legal-preview" style={{ border: "1px solid var(--line, #e3e6dc)", borderRadius: 12, padding: "16px 20px", maxHeight: 640, overflow: "auto", background: "var(--surface, #fff)" }}>
                  <h1 style={{ fontSize: 24, margin: "0 0 12px" }}>{value.title || info.label}</h1>
                  {previewHtml ? <div className="richtext" dangerouslySetInnerHTML={{ __html: previewHtml }} /> : <p className="t-support">The preview appears here.</p>}
                </div>
              </section>
            </div>

            <div className="row gap-2 wrap" style={{ alignItems: "center" }}>
              <button className="btn btn--primary btn--sm" type="button" disabled={busy !== null || !value.title.trim()} onClick={() => void publish()} data-testid="legal-publish">{busy === "publish" ? "Publishing…" : "Publish"}</button>
              <button className="btn btn--secondary btn--sm" type="button" disabled={busy !== null || !changed} onClick={() => void save()} data-testid="legal-save">{busy === "save" ? "Saving…" : "Save draft"}</button>
              {state.draft && <button className="btn btn--ghost btn--sm" type="button" disabled={busy !== null} onClick={() => void discard()} data-testid="legal-discard">Discard draft</button>}
              <a className="btn btn--ghost btn--sm" href={info.path} target="_blank" rel="noopener">Open the live page</a>
              {note && <span className={note.tone === "error" ? "field__error" : "t-support"} role={note.tone === "error" ? "alert" : "status"} data-testid="legal-note">{note.text}</span>}
            </div>

            {state.history.length > 0 && (
              <details>
                <summary className="t-support">Published versions ({state.history.length})</summary>
                <ul className="stack gap-1" style={{ marginTop: 8 }}>
                  {state.history.map((h) => <li key={h.version} className="t-support">Version {h.version} — {fmtDate(h.published_at)}, {h.published_by}</li>)}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
    </div>
  );
}
