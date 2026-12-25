"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { AdvancedPage } from "@/components/admin/advanced-page";
import { Chip, Icon } from "@/components/admin/admin-chrome";
import { getPreviewOptions, runPreview, type PreviewOptions, type PreviewReply } from "@/lib/admin-api";

/* Sprout Preview: one question, asked of Sprout as a made-up member, with the
   settings as they are saved. No real member can be chosen, no conversation is
   stored and nobody is told; the buttons in the answer are shown, not live. */

const TYPED = "__typed";

export default function SproutPreviewPage() {
  const [options, setOptions] = useState<PreviewOptions | null>(null);
  const [persona, setPersona] = useState("");
  const [question, setQuestion] = useState("");
  const [typed, setTyped] = useState("");
  const [shown, setShown] = useState<{ asked: string; reply: PreviewReply } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getPreviewOptions().then((data) => { setOptions(data); setPersona(data.personas[0]?.key ?? ""); setQuestion(data.questions[0]?.key ?? TYPED); })
      .catch((reason) => setError(reason instanceof Error ? reason.message : "The preview could not be loaded."));
  }, []);

  async function run(event: FormEvent) {
    event.preventDefault();
    if (busy || !options) return;
    const own = question === TYPED;
    setBusy(true); setError("");
    try {
      const reply = await runPreview(own ? { persona, typed: typed.trim() } : { persona, question });
      setShown({ asked: own ? typed.trim() : options.questions.find((q) => q.key === question)?.label ?? "", reply });
    } catch (reason) { setError(reason instanceof Error ? reason.message : "The preview did not run."); } finally { setBusy(false); }
  }

  const reply = shown?.reply;
  return (
    <AdvancedPage active="preview" title="Sprout Preview" desc="See what Sprout would say, with the settings and approved sources as they are saved now. The members here are made up, nothing is kept as a conversation, and nobody is notified.">
      {error && <p className="errorbar" role="alert">{error}</p>}
      {!options && !error && <p className="loading-row">Loading…</p>}
      {options && (
        <div className="stackgap">
          {options.simulated && (
            <div className="notice notice--quiet"><Icon name="info" size={18} /><div>This environment uses a built-in stand-in for the AI model, so the wording below is a sample. The rules, the approved passages and the buttons are the real ones. <Link href="/admin/companion/settings/advanced/provider-status">See Provider Status</Link>.</div></div>
          )}
          <form className="card" method="post" onSubmit={run}>
            <div className="card__head"><div><h2 className="card__title">Ask as a made-up member</h2></div></div>
            <div className="card__body stack gap-4">
              <div className="field">
                <label htmlFor="pv-persona">Who is asking</label>
                <select className="select" id="pv-persona" value={persona} onChange={(e) => setPersona(e.target.value)}>
                  {options.personas.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
                </select>
                <span className="field__hint">{options.personas.find((p) => p.key === persona)?.describes}</span>
              </div>
              <div className="field">
                <label htmlFor="pv-question">What they ask</label>
                <select className="select" id="pv-question" value={question} onChange={(e) => setQuestion(e.target.value)}>
                  {options.questions.map((q) => <option key={q.key} value={q.key}>{q.label}</option>)}
                  <option value={TYPED}>Type a question…</option>
                </select>
              </div>
              {question === TYPED && (
                <div className="field">
                  <label htmlFor="pv-typed">Your question</label>
                  <input className="input" id="pv-typed" value={typed} maxLength={500} required onChange={(e) => setTyped(e.target.value)} />
                  <span className="field__hint">{options.typed_refused
                    ? "This environment may only send made-up text to its AI provider, so a question you type is checked against the rules and not sent. The listed questions are."
                    : "Do not type anything about a real person."}</span>
                </div>
              )}
              <div><button className="btn btn--primary" type="submit" disabled={busy || (question === TYPED && !typed.trim())}>{busy ? "Asking…" : "Ask Sprout"}</button></div>
            </div>
          </form>

          {shown && reply && (
            <div className="card" aria-live="polite" data-testid="preview-result">
              <div className="card__head">
                <div><h2 className="card__title">Sprout&rsquo;s answer</h2><p className="t-support">Asked: {shown.asked}</p></div>
                <Chip label={reply.outcome} />
              </div>
              <div className="card__body stack gap-4">
                {reply.problem ? <div className="notice"><Icon name="info" size={18} /><div>{reply.problem}</div></div>
                  : <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{reply.reply}</p>}
                {reply.actions.length > 0 && (
                  <div><p className="t-support">Buttons a member would see</p>
                    <div className="tagrow">{reply.actions.map((a) => <span key={a.label} className="tag">{a.label}</span>)}</div></div>
                )}
                <dl className="kv">
                  <dt>Rule</dt><dd>{reply.policy_outcome.replace(/_/g, " ")}{reply.policy_category ? ` · ${reply.policy_category.replace(/_/g, " ")}` : ""}{reply.matched_rule ? ` · matched “${reply.matched_rule}”` : ""}</dd>
                  <dt>Approved passages</dt><dd>{reply.sources.length === 0 ? "None used" : reply.sources.map((s) => `${s.title} v${s.version}${s.heading ? `, ${s.heading}` : ""} (match ${Math.round(s.score * 100)}%)`).join("; ")}</dd>
                  <dt>What Sprout was told about them</dt><dd>{reply.given.length === 0 ? "Nothing" : <ul style={{ margin: 0, paddingLeft: 18 }}>{reply.given.map((line) => <li key={line}>{line}</li>)}</ul>}</dd>
                  <dt>Written by</dt><dd>{reply.provider ? (reply.simulated ? "The built-in stand-in, not an AI model" : `${reply.provider} · ${reply.model}`) : reply.problem ? "Nothing was written" : "Fixed wording from Settings; no AI model was asked"}</dd>
                  {reply.safety_result && <><dt>Safety check</dt><dd>{reply.safety_result.replace(/_/g, " ")}</dd></>}
                  {reply.latency_ms != null && <><dt>Time</dt><dd>{reply.latency_ms} ms</dd></>}
                </dl>
              </div>
            </div>
          )}
        </div>
      )}
    </AdvancedPage>
  );
}
