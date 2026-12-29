"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ask } from "@/components/confirm-dialog";
import { Chip, Icon, fmtDate } from "@/components/admin/admin-chrome";
import { RichTextEditor, type RichDoc } from "@/components/admin/rich-text-editor";
import { SharingTermsFacts, SproutTermsText, WordsText } from "@/components/member/permission-terms";
import type { SharingTerms, SproutTerms } from "@/lib/member-api";
import { useUnsavedChanges } from "@/lib/unsaved";
import {
  backToBuiltInWords, discardWordsDraft, getWords, listWords, previewWords, publishWords, saveWordsDraft,
  type PhoneNumber, type ReplyValue, type SharingValue, type SignupValue, type SproutValue, type WordsDetail, type WordsGroup, type WordsPreview,
  type WordsProblem, type WordsRow, type WordsValue,
} from "@/lib/words-api";
import styles from "./safety-words.module.css";

/* Settings -> Safety and permission words (owner, 28 Dec 2026): the words that
   used to be fixed in the code, in one place. Cara edits them, and she is not
   technical, so every text says in plain words when it is said and to whom,
   before it shows the text itself.

   The checks are the API's (api/app/words). This screen asks for them while
   somebody types and shows what is left to put right, in words, with the
   sentence it is about; the API refuses to publish either way. */

const HOME = "/admin/settings?section=words";
const message = (reason: unknown, other: string) => (reason instanceof Error ? reason.message : other);

export function SafetyWords({ open }: { open: string | null }) {
  return open ? <OneText key={open} id={open} /> : <EveryText />;
}

/* ---- the list ------------------------------------------------------------- */

function EveryText() {
  const [groups, setGroups] = useState<WordsGroup[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    listWords().then((found) => { if (live) setGroups(found.groups); })
      .catch((reason) => { if (live) setError(message(reason, "The words could not be loaded.")); });
    return () => { live = false; };
  }, []);

  return (
    <div className="stack gap-6" data-testid="safety-words">
      <div className={styles.lead}>
        <h2 className={styles.leadTitle}>Safety and permission words</h2>
        <p>These are the words people rely on: what Sprout says when somebody may be in danger, and what members read before they give a permission.
          Choose a text to change it. Nothing a member sees changes until you press Publish, and you can always go back.</p>
      </div>
      {error && <p className="errorbar" role="alert">{error}</p>}
      {!groups && !error && <p className="loading-row">Loading&hellip;</p>}
      {groups?.map((group) => (
        <section className="card" key={group.key} data-testid={`words-group-${group.key}`} aria-labelledby={`words-${group.key}`}>
          <div className="card__head"><div><h3 className="card__title" id={`words-${group.key}`}>{group.title}</h3><p className="t-support">{group.about}</p></div></div>
          <div className="card__body stack gap-5">
            {sectionsOf(group.entries).map(([section, entries]) => (
              <div key={section || group.key}>
                {section && <h4 className={styles.section}>{section}</h4>}
                <ul className={styles.list}>{entries.map((entry) => <Row key={entry.key} entry={entry} />)}</ul>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function sectionsOf(entries: WordsRow[]): [string, WordsRow[]][] {
  const found = new Map<string, WordsRow[]>();
  for (const entry of entries) found.set(entry.section, [...(found.get(entry.section) ?? []), entry]);
  return [...found];
}

const whose = (entry: { source: string; changed_at: string | null; changed_by: string | null }) =>
  entry.changed_at === null ? "The words Veye was built with. Nobody has changed them."
    : entry.source === "built_in" ? `Back to the words Veye was built with, by ${entry.changed_by}, ${fmtDate(entry.changed_at)}.`
      : `Changed by ${entry.changed_by}, ${fmtDate(entry.changed_at)}.`;

function Row({ entry }: { entry: WordsRow }) {
  return (
    <li>
      <Link className={styles.row} href={`${HOME}&text=${entry.key}`} data-testid={`words-row-${entry.key}`}>
        <span className={styles.rowHead}>
          <span className={styles.rowTitle}>{entry.title}</span>
          {entry.source === "published" && <Chip label="Your words" tone="live" />}
          {entry.has_draft && <Chip label="Draft waiting" tone="attention" />}
          {entry.broken && <Chip label="Not in use" tone="error" />}
        </span>
        <span className={styles.when}>{entry.when}</span>
        <span className={styles.excerpt}>{entry.text}</span>
        <span className={styles.who}>{whose(entry)}</span>
      </Link>
    </li>
  );
}

/* ---- one text ---------------------------------------------------------------- */

type Note = { tone: "ok" | "error"; text: string } | null;

function OneText({ id }: { id: string }) {
  const [state, setState] = useState<WordsDetail | null>(null);
  const [value, setValue] = useState<WordsValue | null>(null);
  const [opened, setOpened] = useState("");
  const [preview, setPreview] = useState<WordsPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<Note>(null);
  const [editorKey, setEditorKey] = useState(0);
  const changed = value !== null && JSON.stringify(value) !== opened;
  useUnsavedChanges(changed);

  const load = useCallback((next: WordsDetail, start?: WordsValue) => {
    const initial = start ?? next.draft?.value ?? next.value;
    setState(next);
    setValue(initial);
    if (!start) setOpened(JSON.stringify(initial));
    setPreview(null);
    setEditorKey((k) => k + 1);
  }, []);

  useEffect(() => {
    let live = true;
    getWords(id).then((next) => { if (live) load(next); })
      .catch((reason) => { if (live) setNote({ tone: "error", text: message(reason, "This text could not be loaded.") }); });
    return () => { live = false; };
  }, [id, load]);

  // The preview and the checks follow the editor, a moment after typing stops.
  // Until they have answered for these words, nothing says they are ready.
  const latest = useRef(0);
  useEffect(() => {
    if (!value) return;
    const ticket = ++latest.current;
    const timer = setTimeout(() => {
      previewWords(id, value).then((found) => { if (ticket === latest.current) setPreview(found); })
        .catch((reason) => {
          if (ticket !== latest.current) return;
          setPreview(null);
          setNote({ tone: "error", text: `The words could not be checked, so they cannot be published yet. ${message(reason, "Please try again.")}` });
        });
    }, 400);
    return () => clearTimeout(timer);
  }, [value, id]);

  const edit = (next: WordsValue) => { latest.current += 1; setValue(next); setNote(null); };

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label); setNote(null);
    try { await action(); } catch (reason) { setNote({ tone: "error", text: message(reason, "That did not work. Please try again.") }); } finally { setBusy(null); }
  }

  const save = () => run("save", async () => {
    if (!value) return;
    const next = await saveWordsDraft(id, value);
    setState(next); setOpened(JSON.stringify(value));
    setNote({ tone: "ok", text: "Draft saved. Members still see the words in use." });
  });

  const publish = () => run("publish", async () => {
    if (!value || !state) return;
    // Asked again now, so that what is confirmed is what is published.
    const checked = await previewWords(id, value);
    setPreview(checked);
    if (checked.problems.length) { setNote({ tone: "error", text: "Not published yet. See what is left to put right." }); return; }
    if (!(await ask({ title: `Publish “${state.title}”?`, text: consequence(state), confirm: "Publish", cancel: "Not yet" }))) return;
    if (changed || !state.draft) await saveWordsDraft(id, value);
    const next = await publishWords(id);
    load(next);
    setNote({ tone: "ok", text: "Published. These are the words in use now." });
  });

  const goBack = () => run("back", async () => {
    if (!state || !(await ask({ title: "Go back to Veye’s own words?", text: `The words Veye was built with are used again at once. Yours stay in the history. ${state.asked_again ? consequence(state, true) : ""}`.trim(),
      confirm: "Go back", cancel: "Keep mine" }))) return;
    if (state.draft) await discardWordsDraft(id);
    const next = await backToBuiltInWords(id);
    load(next);
    setNote({ tone: "ok", text: "Done. The words Veye was built with are in use." });
  });

  const discard = () => run("discard", async () => {
    if (!(await ask({ title: "Discard the draft?", text: "The draft is removed. The words in use do not change.", confirm: "Discard draft", cancel: "Keep it", danger: true }))) return;
    load(await discardWordsDraft(id));
    setNote({ tone: "ok", text: "Draft discarded." });
  });

  if (!state || !value) {
    return (
      <div className="stack gap-4">
        <BackLink />
        {note ? <p className="errorbar" role="alert">{note.text}</p> : <p className="loading-row">Loading&hellip;</p>}
      </div>
    );
  }

  const problems = preview?.problems ?? [];
  const same = JSON.stringify(value) === JSON.stringify(state.value);
  return (
    <div className="stack gap-4" data-testid="words-editor">
      <BackLink />
      <div className="card">
        <div className={`card__head ${styles.head}`}>
          <div>
            <h2 className="card__title">{state.title}</h2>
            <dl className={styles.facts}>
              <div><dt>When</dt><dd data-testid="words-when">{state.when}</dd></div>
              <div><dt>Who reads it</dt><dd>{state.who}</dd></div>
              <div><dt>In use now</dt><dd data-testid="words-in-use">{whose(state)}</dd></div>
            </dl>
          </div>
          <div className={styles.chips}>
            {state.draft && <Chip label="Draft waiting" tone="attention" />}
            {changed && <Chip label="Unsaved changes" tone="draft" />}
          </div>
        </div>
        <div className="card__body stack gap-5">
          {state.broken && (
            <p className="errorbar" role="alert" data-testid="words-broken">The words published here cannot be used, so the words Veye was built with are said instead. Edit them below and publish again.</p>
          )}
          {state.asked_again && state.members_asked !== null && (
            <div className="notice" data-testid="words-members-asked">
              <Icon name="users" size={18} />
              <div>
                <strong>{state.members_asked === 0 ? "No member has said yes to this yet, so nobody would be asked again."
                  : `Publishing new words asks ${count(state.members_asked)} to read them again.`}</strong> {state.members_asked > 0 && state.asked_again}
              </div>
            </div>
          )}

          <div className={styles.columns}>
            <div className="stack gap-4" key={editorKey}>
              <Fields detail={state} value={value} onChange={edit} problems={problems} />
            </div>
            <section className={styles.seen} aria-label="As the member sees it">
              <h3 className="t-eyebrow">As {state.kind === "signup" ? "people see" : "the member sees"} it</h3>
              <Seen detail={state} preview={preview} />
            </section>
          </div>

          <Checks problems={problems} checked={preview !== null} same={same} rules={state.rules} />

          <div className={styles.actions}>
            <button className="btn btn--primary" type="button" disabled={busy !== null || same || preview === null || problems.length > 0} onClick={() => void publish()} data-testid="words-publish"
                    title={same ? "Nothing to publish: these are the words in use" : problems.length ? "See what is left to put right first" : undefined}>{busy === "publish" ? "Publishing…" : "Publish"}</button>
            <button className="btn btn--secondary" type="button" disabled={busy !== null || !changed} onClick={() => void save()} data-testid="words-save">{busy === "save" ? "Saving…" : "Save draft"}</button>
            {state.draft && <button className="btn btn--ghost" type="button" disabled={busy !== null} onClick={() => void discard()} data-testid="words-discard">Discard draft</button>}
            {(state.source === "published" || state.broken) && (
              <button className="btn btn--ghost" type="button" disabled={busy !== null} onClick={() => void goBack()} data-testid="words-back">{busy === "back" ? "Going back…" : "Go back to Veye’s own words"}</button>
            )}
          </div>
          {note && <p className={note.tone === "error" ? "errorbar" : styles.done} role={note.tone === "error" ? "alert" : "status"} data-testid="words-note">{note.text}</p>}

          <Earlier detail={state} onUse={(old) => {
            load(state, old);
            setNote({ tone: "ok", text: "Those words are in the editor. Nothing changes until you publish them." });
          }} />
        </div>
      </div>
    </div>
  );
}

const count = (n: number) => (n === 1 ? "1 member" : `${n} members`);

function consequence(state: WordsDetail, back = false): string {
  if (state.members_asked === null) {
    return state.kind === "signup" ? "The sign-up page shows these words as soon as you publish." : "Sprout says these words from the next message on.";
  }
  if (state.members_asked === 0) return back ? "" : "Members read these words from now on. Nobody has said yes to the earlier ones, so nobody is asked again.";
  return back ? "Members who agreed to other words are asked to read these."
    : `${count(state.members_asked)} said yes to the words in use. ${state.asked_again ?? ""}`;
}

function BackLink() {
  return <div><Link className="btn btn--ghost btn--sm" href={HOME} data-testid="words-all"><span aria-hidden="true">&larr;</span> All texts</Link></div>;
}

/* ---- what is left to put right --------------------------------------------------- */

function Checks({ problems, checked, same, rules }: { problems: WordsProblem[]; checked: boolean; same: boolean; rules: string[] }) {
  return (
    <section className={styles.checks} aria-live="polite" data-testid="words-checks">
      {!checked ? <p className="t-support">Checking the words&hellip;</p>
        : problems.length ? (
          <>
            <h3 className={styles.checksTitle}><Icon name="info" size={18} /> Before you can publish</h3>
            <ul className={styles.problems}>
              {problems.map((problem, index) => (
                <li key={`${problem.field}-${index}`} data-testid="words-problem">
                  {problem.sentence && <q className={styles.sentence}>{problem.sentence}</q>}
                  <span>{problem.why}</span>
                </li>
              ))}
            </ul>
          </>
        ) : <p className={styles.ready} data-testid="words-ready"><Icon name="check-circle" size={18} /> {same ? "These are the words in use." : "These words can be published."}</p>}
      <details className={styles.rules}>
        <summary>What this text has to hold to</summary>
        <ul>{rules.map((rule) => <li key={rule}>{rule}</li>)}</ul>
      </details>
    </section>
  );
}

/* ---- the editors ---------------------------------------------------------------------- */

type Named = { key: string; name: string };

function Fields({ detail, value, onChange, problems }: { detail: WordsDetail; value: WordsValue; onChange: (value: WordsValue) => void; problems: WordsProblem[] }) {
  switch (detail.kind) {
    case "reply": return <ReplyFields value={value as ReplyValue} onChange={onChange} />;
    case "sprout": return <SproutFields value={value as SproutValue} onChange={onChange} lines={detail.lines} problems={problems} />;
    case "sharing": return <SharingFields value={value as SharingValue} onChange={onChange} lines={detail.lines} problems={problems} />;
    default: return <RichTextEditor id="words-doc" label="The words" value={(value as SignupValue).doc} onChange={(doc) => onChange({ doc })} testId="words-doc" />;
  }
}

function ReplyFields({ value, onChange }: { value: ReplyValue; onChange: (value: ReplyValue) => void }) {
  const set = (index: number, patch: Partial<PhoneNumber>) =>
    onChange({ ...value, numbers: value.numbers.map((entry, at) => (at === index ? { ...entry, ...patch } : entry)) });
  return (
    <>
      <RichTextEditor id="words-doc" label="The words" plain value={value.doc} onChange={(doc) => onChange({ ...value, doc })} testId="words-doc"
                      hint="Plain words, as they look in the chat. Press Enter for a new paragraph." />
      <fieldset className={styles.numbers}>
        <legend className="field__label">Telephone numbers in this text</legend>
        <p className="field__hint">Only if the text has one. Members in every country read the same words, so also say in the text which country a number is for.</p>
        {value.numbers.map((entry, index) => (
          <div className={styles.number} key={index} data-testid="words-number">
            <div className="field"><label className="field__label" htmlFor={`country-${index}`}>Country</label>
              <input className="input" id={`country-${index}`} maxLength={60} value={entry.country} onChange={(e) => set(index, { country: e.target.value })} /></div>
            <div className="field"><label className="field__label" htmlFor={`number-${index}`}>Number</label>
              <input className="input" id={`number-${index}`} inputMode="tel" maxLength={30} value={entry.number} onChange={(e) => set(index, { number: e.target.value })} /></div>
            <div className="field"><label className="field__label" htmlFor={`checked-${index}`}>Checked on</label>
              <input className="input" id={`checked-${index}`} type="date" value={entry.checked_on} onChange={(e) => set(index, { checked_on: e.target.value })} /></div>
            <button className="btn btn--ghost btn--sm" type="button" onClick={() => onChange({ ...value, numbers: value.numbers.filter((_, at) => at !== index) })}>Remove</button>
          </div>
        ))}
        <div><button className="btn btn--secondary btn--sm" type="button" data-testid="words-add-number"
                     onClick={() => onChange({ ...value, numbers: [...value.numbers, { country: "", number: "", checked_on: "" }] })}>Add a number</button></div>
      </fieldset>
    </>
  );
}

function Line({ id, label, value, max, onChange, wrong }: { id: string; label: string; value: string; max: number; onChange: (value: string) => void; wrong?: boolean }) {
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>{label}</label>
      <textarea className="textarea textarea--rows" id={id} rows={value.length > 60 ? 3 : 2} maxLength={max} value={value} aria-invalid={wrong || undefined}
                onChange={(e) => onChange(e.target.value.replace(/\n/g, " "))} data-testid={id} />
    </div>
  );
}

/** One line for each thing the code really uses: reworded, never removed. */
function Lines({ title, hint, lines, values, onChange }: { title: string; hint: string; lines: Named[]; values: Record<string, string>; onChange: (values: Record<string, string>) => void }) {
  return (
    <fieldset className={styles.lines} data-testid="words-lines">
      <legend className="field__label">{title}</legend>
      <p className="field__hint"><Icon name="lock" size={14} /> {hint}</p>
      {lines.map((line) => (
        <Line key={line.key} id={`words-line-${line.key}`} label={line.name} max={200} value={values[line.key] ?? ""} onChange={(text) => onChange({ ...values, [line.key]: text })} />
      ))}
    </fieldset>
  );
}

const wrongIn = (problems: WordsProblem[], field: string) => problems.some((problem) => problem.field === field);

function SproutFields({ value, onChange, lines, problems }: { value: SproutValue; onChange: (value: SproutValue) => void; lines: Named[]; problems: WordsProblem[] }) {
  const set = (patch: Partial<SproutValue>) => onChange({ ...value, ...patch });
  const rich = (name: "never" | "separate" | "outside_ai" | "withdrawal" | "without", label: string, hint?: string) => (
    <RichTextEditor id={`words-${name}`} label={label} hint={hint} value={value[name]} onChange={(doc) => set({ [name]: doc })} testId={`words-${name}`} />
  );
  return (
    <>
      <Line id="words-title" label="Title" max={120} value={value.title} onChange={(title) => set({ title })} wrong={wrongIn(problems, "title")} />
      {rich("separate", "A separate choice")}
      <Line id="words-purpose" label="Why" max={300} value={value.purpose} onChange={(purpose) => set({ purpose })} wrong={wrongIn(problems, "purpose")} />
      <Line id="words-recipient" label="Who gets it" max={160} value={value.recipient} onChange={(recipient) => set({ recipient })} wrong={wrongIn(problems, "recipient")} />
      <Lines title="What Sprout uses" lines={lines} values={value.information} onChange={(information) => set({ information })}
             hint="This list is what Veye really does. You can reword a line, but not remove one or add another." />
      {rich("never", "What Sprout never gets")}
      {rich("outside_ai", "Who processes it", "Sprout runs on Google Cloud, which works for Veye. Members have to read that, and no words here can add another company or promise what Google does with it.")}
      <Line id="words-expiry_rule" label="For how long" max={120} value={value.expiry_rule} onChange={(expiry_rule) => set({ expiry_rule })} wrong={wrongIn(problems, "expiry_rule")} />
      {rich("withdrawal", "Changing your mind")}
      {rich("without", "When it is off")}
    </>
  );
}

function SharingFields({ value, onChange, lines, problems }: { value: SharingValue; onChange: (value: SharingValue) => void; lines: Named[]; problems: WordsProblem[] }) {
  const set = (patch: Partial<SharingValue>) => onChange({ ...value, ...patch });
  const fix = (patch: Partial<SharingValue["fixed"]>) => set({ fixed: { ...value.fixed, ...patch } });
  const rich = (name: string, label: string, doc: RichDoc, onDoc: (doc: RichDoc) => void, hint?: string) => (
    <RichTextEditor id={`words-${name}`} label={label} hint={hint} value={doc} onChange={onDoc} testId={`words-${name}`} />
  );
  return (
    <>
      {rich("summary", "First words", value.summary, (summary) => set({ summary }))}
      <Lines title="What is shared" lines={lines} values={value.fixed.categories} onChange={(categories) => fix({ categories })}
             hint="This list is what the team really sees. You can reword a line, but not remove one or add another." />
      {rich("companion_use", "About Sprout", value.fixed.companion_use, (companion_use) => fix({ companion_use }))}
      <Line id="words-recipient" label="Who receives it" max={160} value={value.recipient} onChange={(recipient) => set({ recipient })} wrong={wrongIn(problems, "recipient")} />
      <Line id="words-purpose" label="Why" max={300} value={value.purpose} onChange={(purpose) => set({ purpose })} wrong={wrongIn(problems, "purpose")} />
      <Line id="words-expiry_rule" label="For how long" max={120} value={value.fixed.expiry_rule} onChange={(expiry_rule) => fix({ expiry_rule })} wrong={wrongIn(problems, "expiry_rule")} />
      {rich("withdrawal", "Changing your mind", value.fixed.withdrawal, (withdrawal) => fix({ withdrawal }))}
      {rich("not_covered", "What is not covered", value.fixed.not_covered, (not_covered) => fix({ not_covered }), "The team can see these whatever a member chooses, so each of them stays in the text.")}
      {rich("decline_effect", "Saying no", value.fixed.decline_effect, (decline_effect) => fix({ decline_effect }))}
      {rich("details", "Full terms", value.details, (details) => set({ details }), "Behind “Read the full terms”.")}
    </>
  );
}

/* ---- as the member sees it --------------------------------------------------------------- */

function Seen({ detail, preview }: { detail: WordsDetail; preview: WordsPreview | null }) {
  const shown = preview?.shown;
  if (!shown) return <div className={styles.frame} data-testid="words-preview"><p className="t-support">{preview ? "The preview appears when the words can be read." : "One moment…"}</p></div>;
  if (shown.reply) {
    return (
      <>
        <div className={styles.frame} data-testid="words-preview">
          <div className={styles.chat}>
            <img className={styles.avatar} src="/mascot-icon.png" alt="Sprout" width={36} height={36} />
            <p className={styles.bubble}>{shown.reply.before}<mark className={styles.mine}>{shown.reply.mine}</mark>{shown.reply.after}</p>
          </div>
        </div>
        {(shown.reply.before || shown.reply.after) && <p className="t-support">The marked words are this text. Veye adds the rest, and each part has a text of its own.</p>}
      </>
    );
  }
  if (shown.html !== undefined) {
    return (
      <div className={styles.frame} data-testid="words-preview">
        <div className={styles.signup}>
          <span className={styles.signupField} /><span className={styles.signupField} />
          <span className={styles.signupButton}>Sign Up</span>
          <div className={`${styles.small} ${styles.rich}`} dangerouslySetInnerHTML={{ __html: shown.html }} />
        </div>
      </div>
    );
  }
  if (detail.kind === "sprout") {
    const terms = shown.terms as SproutTerms;
    return (
      <div className={`${styles.frame} ${styles.rich}`} data-testid="words-preview">
        <h3>{terms.title}</h3>
        <WordsText html={terms.html?.separate} text={terms.separate} />
        <SproutTermsText terms={terms} on={false} />
        <div className={styles.choices} aria-hidden="true"><span>Turn on personalization</span><span>Keep it off</span></div>
      </div>
    );
  }
  const terms = shown.terms as SharingTerms;
  return (
    <div className={`${styles.frame} ${styles.rich}`} data-testid="words-preview">
      <h3>Your choice about sharing with the Veye team</h3>
      <div dangerouslySetInnerHTML={{ __html: terms.summary_html }} />
      <SharingTermsFacts terms={terms} />
      <h4>Full terms</h4>
      <div dangerouslySetInnerHTML={{ __html: terms.details_html }} />
      <div className={styles.choices} aria-hidden="true"><span>Allow sharing with the Veye team</span><span>Don&rsquo;t allow sharing</span></div>
    </div>
  );
}

/* ---- earlier versions ----------------------------------------------------------------------- */

function Earlier({ detail, onUse }: { detail: WordsDetail; onUse: (value: WordsValue) => void }) {
  return (
    <details className={styles.earlier} data-testid="words-history">
      <summary>Earlier versions ({detail.history.length + 1})</summary>
      <p className="t-support">Nothing here is ever changed or deleted, so it can always be said which words somebody was given.</p>
      <ul className={styles.versions}>
        {detail.history.map((version) => (
          <li key={version.number}>
            <div>
              <strong>Version {version.number}</strong>{version.built_in ? ", back to Veye’s own words" : ""}
              <span className="t-support"> {fmtDate(version.at)}, {version.by}</span>
              {version.mark && <span className={styles.mark}>Kept with each reply as {version.mark}</span>}
            </div>
            {version.value && !version.built_in && <button className="btn btn--ghost btn--sm" type="button" onClick={() => onUse(version.value!)}>Put in the editor</button>}
          </li>
        ))}
        <li>
          <div><strong>The words Veye was built with</strong></div>
          <button className="btn btn--ghost btn--sm" type="button" onClick={() => onUse(detail.built_in)} data-testid="words-use-built-in">Put in the editor</button>
        </li>
      </ul>
    </details>
  );
}
