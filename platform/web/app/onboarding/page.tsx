"use client";

import { ask } from "@/components/confirm-dialog";
import { ScreenStyles } from "@/components/screen-styles";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Answers, HealthResult, NO_OTHER_PLANS, SCREENS, Screen, TOTAL_QUESTIONS, YesNo,
  initialAnswers, isAnswered, questionReached, sleepHoursValid, toApiAnswers,
} from "@/lib/health-number";
import { ApiError, postJson } from "@/lib/api";
import { ASSESSMENT_PROGRESS_KEY, PENDING_ANSWERS_KEY, PREFILL_EMAIL_KEY } from "@/lib/auth-keys";
import {
  SAVED_RESULT_TOKEN_KEY, captureAssessment, eraseSavedResult, formatSavedUntil, getSavingPolicy, newIdempotencyKey,
  type SavedStatus, type SavingPolicy,
} from "@/lib/prospects-api";
import { useSession } from "@/components/session";
import { useHumanCheck } from "@/components/use-human-check";
import { humanCheckRefused } from "@/lib/human-check";

/* The approved onboarding assessment (build/onboarding.html + js/quiz.js +
   styles/quiz.css, Figma Desk Onboard B–J): fixed-coordinate header with the
   twelve-segment progress pill, top-anchored question titles, white option
   cards with the square/round check, PREVIOUS / NEXT, and the ring result.
   The stylesheets are the prototype's own files served from /onboarding-css.
   Scoring is the API's — nothing is calculated in the browser. */

// Progress bar geometry from the Figma frames + "progress.png", rescaled so the
// twelve canonical Health Number questions fill the same 384px track.
const SEG_END = [32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384];
const SEG_COL = ["#B7E355", "#ADDC48", "#A5D538", "#9BCA30", "#90BE29", "#85B422",
                 "#7EAA1B", "#709815", "#59731F", "#364A08", "#8AA0A8", "#A5CBD9"];

/** `stored` = saved to a signed-in member's own record. `saved` = kept as a
 *  visitor's saved result under the retention policy (null when it was only
 *  previewed). `saveFailed` = the visitor asked to save and it did not happen. */
type ResultView = {
  result: Omit<HealthResult, "attempt_id" | "member_id" | "completed_at">;
  stored: boolean;
  saved: SavedStatus | null;
  offered: boolean;
  confirmation?: string;
  saveFailed?: string;
};

const QUIZ_FONTS = "https://fonts.googleapis.com/css2?family=Teachers:wght@400;500;600;700&display=swap";
const QUIZ_SHEETS = [...["tokens", "base", "quiz", "onboarding-app"].map((name) => `/onboarding-css/${name}.css`), "/theme/entry-dark.css?v=1"];

export default function Onboarding() {
  const router = useRouter();
  const session = useSession();
  const [idx, setIdx] = useState(0);
  const [answers, setAnswers] = useState<Answers>(initialAnswers);
  const [phase, setPhase] = useState<"q" | "result">("q");
  const [result, setResult] = useState<ResultView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [gateOpen, setGateOpen] = useState(false);
  const [policy, setPolicy] = useState<SavingPolicy | null>(null);
  const [gateNote, setGateNote] = useState("");
  // One key per opening of the result gate: a double click or a retry saves once.
  const saveKey = useRef<string | null>(null);
  const human = useHumanCheck();

  // Whether saving is offered at all is the API's decision (retention policy
  // + an encryption key). Unknown or unreachable means "not offered": the gate
  // then works exactly as the approved prototype does.
  useEffect(() => {
    getSavingPolicy().then(setPolicy).catch(() => setPolicy(null));
  }, []);

  // The answers so far live in this tab's sessionStorage, so a refresh or a
  // phone that discarded the tab in the background resumes where the person
  // was instead of at question one. Never in the address; gone with the tab,
  // and cleared once the result is shown.
  const restored = useRef(false);
  useEffect(() => {
    if (restored.current) return;
    restored.current = true;
    try {
      const raw = sessionStorage.getItem(ASSESSMENT_PROGRESS_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw) as { idx?: unknown; answers?: Partial<Answers> };
      if (!saved || typeof saved.answers !== "object" || saved.answers === null) return;
      setAnswers({
        ...initialAnswers, ...saved.answers,
        sleep: { ...initialAnswers.sleep, ...saved.answers.sleep },
        diet: { ...initialAnswers.diet, ...saved.answers.diet },
        source: { ...initialAnswers.source, ...saved.answers.source },
      });
      if (typeof saved.idx === "number" && Number.isInteger(saved.idx)) setIdx(Math.max(0, Math.min(SCREENS.length - 1, saved.idx)));
    } catch { /* storage unavailable or unreadable: start at the beginning */ }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 'idx' and 'answers' are names in the type above, not values
  }, []);
  useEffect(() => {
    if (!restored.current) return;
    try {
      if (phase === "q") sessionStorage.setItem(ASSESSMENT_PROGRESS_KEY, JSON.stringify({ idx, answers }));
      else sessionStorage.removeItem(ASSESSMENT_PROGRESS_KEY);
    } catch { /* storage unavailable: the assessment still works, without resuming */ }
  }, [idx, answers, phase]);

  const screen = SCREENS[idx];
  const reached = questionReached(idx);
  const answered = isAnswered(screen, answers);

  function update(patch: Partial<Answers> | ((current: Answers) => Partial<Answers>)) {
    setAnswers((current) => ({ ...current, ...(typeof patch === "function" ? patch(current) : patch) }));
    setError("");
  }

  async function next() {
    if (phase === "result" || !answered) return;
    if (idx < SCREENS.length - 1) { setIdx(idx + 1); window.scrollTo(0, 0); return; }
    // Last question answered. A signed-in member's result is calculated and
    // stored by the API straight away; a visitor sees the approved email gate
    // first, and the number is calculated (not stored) by the same service -
    // it is attached to the account at sign-up.
    const signedInMember = session.status === "ready" && session.member !== null;
    // A fresh key every time the gate opens: a double click or a retry inside
    // this opening is the same submission, but answers changed after closing
    // the gate are a new one and must not be answered with the old result.
    if (!signedInMember) { saveKey.current = newIdempotencyKey(); setGateNote(""); setGateOpen(true); return; }
    await calculate(true);
  }

  async function calculate(store: boolean, extra?: Partial<ResultView>) {
    setBusy(true); setError("");
    try {
      // Through postJson: the CSRF token a signed-in member's stored result
      // needs, a 401 told to the session, and the request time limit.
      const scored = await postJson<ResultView["result"]>(
        store ? "/api/v1/health-number/calculate" : "/api/v1/health-number/preview", { answers: toApiAnswers(answers) });
      setResult({ result: scored, stored: store, saved: null, offered: Boolean(policy?.saving_enabled), ...extra });
      setPhase("result");
      window.scrollTo(0, 0);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Your Health Number could not be calculated right now. Please try again.");
    } finally { setBusy(false); }
  }

  async function gateDone(email: string, agreed: boolean) {
    try {
      sessionStorage.setItem(PREFILL_EMAIL_KEY, email);
      sessionStorage.setItem(PENDING_ANSWERS_KEY, JSON.stringify(answers));
    } catch { /* storage unavailable: sign-up still works, without the pre-fill */ }
    const notice = policy?.saving_enabled ? policy.notice : null;
    if (!agreed || !notice) {
      setGateOpen(false);
      void calculate(false);
      return;
    }
    setBusy(true); setGateNote("");
    try {
      const saved = await human.send((headers) =>
        captureAssessment({ email, answers, notice, idempotencyKey: saveKey.current ?? newIdempotencyKey() }, headers));
      try { sessionStorage.setItem(SAVED_RESULT_TOKEN_KEY, saved.claim_token); } catch { /* the emailed link still works */ }
      setGateOpen(false);
      setResult({ result: saved.result, stored: false, saved: saved.saved, offered: true, confirmation: saved.confirmation_email });
      setPhase("result");
      window.scrollTo(0, 0);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409 && /notice/i.test(reason.message)) {
        // The words changed under the visitor: show the current ones and let
        // them decide again rather than recording agreement to text they did
        // not read.
        const fresh = await getSavingPolicy().catch(() => null);
        setPolicy(fresh);
        setGateNote(reason.message);
        return;
      }
      // The "are you human" check: said in the gate, with the address and the
      // tick still there, so saving can be tried again.
      if (humanCheckRefused(reason)) { setGateNote(reason instanceof Error ? reason.message : ""); return; }
      // Nothing was saved. Say so, and still show the number.
      setGateOpen(false);
      void calculate(false, { saveFailed: reason instanceof Error ? reason.message : "Your result could not be saved." });
    } finally { setBusy(false); }
  }

  function prev() {
    if (phase === "result") return;          // the header back control is hidden on the result
    // A signed-in member came from the portal and goes back to it, not to the public site (human test, 26 Dec 2026).
    if (idx > 0) setIdx(idx - 1); else router.push(session.status === "ready" && session.member !== null ? "/app" : "/");
  }

  function signUp() {
    router.push("/signup");
  }

  return (
    <ScreenStyles sheets={QUIZ_SHEETS} fonts={QUIZ_FONTS}>

      <div className="quiz">
        <div className="quiz__topbar" />
        <img className="quiz__watermark" src="/assets/web/svg/quiz-hex.svg" alt="" />
        <div className="quiz__peach" />

        <div className="quiz__header">
          <Link className="quiz__logo" href="/" aria-label="Veye home"><img src="/assets/web/wp/veye-id.svg" alt="Veye" /></Link>
          <div className="quiz__progress" style={{ visibility: phase === "q" ? "visible" : "hidden" }}>
            <button className="quiz__back" type="button" aria-label="Back" onClick={prev}>
              <svg viewBox="0 0 15 14" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M14 7H1.6M6.6 1.8L1.4 7l5.2 5.2"/></svg>
            </button>
            <div className="quiz__track" role="progressbar" aria-valuemin={1} aria-valuemax={TOTAL_QUESTIONS} aria-valuenow={reached}>
              {phase === "q" && Array.from({ length: Math.min(reached, SEG_END.length) }, (_, i) => (
                // lightest/shortest on top, so every step keeps its own rounded band
                <span key={`s${i}`} className="pseg" style={{ width: SEG_END[i], background: SEG_COL[i], zIndex: 20 - i }} />
              ))}
              {phase === "q" && Array.from({ length: Math.min(reached, SEG_END.length) }, (_, i) => (
                <span key={`n${i}`} className="pnum" style={{ left: ((i ? SEG_END[i - 1] : 0) + SEG_END[i]) / 2, color: i < 4 ? "#446514" : "#F6FFE8" }}>{i + 1}</span>
              ))}
            </div>
            <span className="quiz__count">{phase === "q" ? `${reached}/${TOTAL_QUESTIONS}` : ""}</span>
          </div>
        </div>

        <main className={`quiz__main${phase === "q" && screen.type === "yesno" ? " quiz__main--yn" : ""}`}>
          {phase === "q" ? (
            <>
              <Question screen={screen} answers={answers} update={update} />
              {error && <p className="quiz__error" role="alert">{error}</p>}
              <div className="quiz__nav">
                <button className="quiz__btn quiz__btn--prev" type="button" onClick={prev} disabled={busy}>Previous</button>
                <button className="quiz__btn quiz__btn--next" type="button" onClick={next} disabled={!answered || busy}>{busy ? "Calculating" : "Next"}</button>
              </div>
            </>
          ) : result && <Result view={result} onSignUp={signUp} />}
        </main>
      </div>
      {gateOpen && <EmailGate onClose={() => { if (!busy) setGateOpen(false); }} onDone={(email, agreed) => void gateDone(email, agreed)}
                              policy={policy} busy={busy} note={gateNote} humanBox={human.box} />}
    </ScreenStyles>
  );
}

/* ---------- result-ready email gate (build/js/quiz.js openEmailGate) ---------- */

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[A-Za-z]{2,}$/;

function EmailGate({ onClose, onDone, policy, busy, note, humanBox }: {
  onClose: () => void; onDone: (email: string, agreed: boolean) => void;
  policy: SavingPolicy | null; busy: boolean; note: string; humanBox: (element: HTMLDivElement | null) => void;
}) {
  const [email, setEmail] = useState("");
  const [err, setErr] = useState("");
  // Unticked by default, and nothing else ticks it: saving is the visitor's
  // explicit choice, and leaving it unticked still shows the number.
  const [agreed, setAgreed] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const notice = policy?.saving_enabled ? policy.notice : null;

  useEffect(() => {
    inputRef.current?.focus();
    const onEsc = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    document.addEventListener("keydown", onEsc);
    return () => document.removeEventListener("keydown", onEsc);
  }, [onClose]);

  function go() {
    if (busy) return;
    const value = email.trim();
    if (!value) { setErr("Please enter your email address."); inputRef.current?.focus(); return; }
    if (!EMAIL_RE.test(value)) { setErr("Please enter a valid email address."); inputRef.current?.focus(); return; }
    onDone(value, Boolean(notice) && agreed);
  }

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Escape and the button do the same
    <div className="hn-modal" role="dialog" aria-modal="true" aria-labelledby="hnModalTitle" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="hn-modal__card">
        <button type="button" className="hn-modal__close" aria-label="Close" onClick={onClose}>&times;</button>
        <h2 className="hn-modal__title" id="hnModalTitle">Your Health Number is Ready</h2>
        <p className="hn-modal__copy">Enter your email address to view your Health Number.</p>
        <label className="hn-modal__label" htmlFor="hnEmail">Email Address</label>
        <input ref={inputRef} className={`hn-modal__input${err ? " is-invalid" : ""}`} id="hnEmail" type="email" inputMode="email" autoComplete="email"
               placeholder="you@example.com" value={email} onChange={(event) => { setEmail(event.target.value); setErr(""); }}
               onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); go(); } }} />
        <p className="hn-modal__err" id="hnErr" role="alert">{err || note}</p>
        {notice && (
          <>
            <p className="hn-modal__notice" id="hnNotice" data-testid="save-notice">
              {notice.text.replace(/See our Privacy Policy\.$/, "")}
              See our <Link href={notice.privacy_path} target="_blank" rel="noopener">Privacy Policy</Link>.
            </p>
            <label className="hn-modal__consent" htmlFor="hnConsent">
              <input id="hnConsent" type="checkbox" checked={agreed} onChange={(event) => setAgreed(event.target.checked)}
                     aria-describedby="hnNotice" data-testid="save-consent" />
              <span>{notice.consent_label}</span>
            </label>
            {/* Only saving is checked; seeing the number sends nothing anywhere. */}
            {agreed && <div ref={humanBox} className="human-check" hidden />}
          </>
        )}
        <button type="button" className="quiz__btn quiz__btn--next hn-modal__cta" onClick={go} disabled={busy} data-testid="gate-submit">
          {busy ? "Saving…" : "View My Health Number"}
        </button>
      </div>
    </div>
  );
}

/* ---------- option cards ---------- */

function Opt({ label, selected, radio, onSelect }: { label: string; selected: boolean; radio?: boolean; onSelect: () => void }) {
  return (
    <button type="button" className={`opt${radio ? " opt--radio" : ""}${selected ? " selected" : ""}`} aria-pressed={selected} onClick={onSelect}>
      <span>{label}</span><span className="opt__check" />
    </button>
  );
}

function OtherOpt({ selected, radio, placeholder, value, onSelect, onText }: {
  selected: boolean; radio?: boolean; placeholder: string; value: string; onSelect: () => void; onText: (value: string) => void;
}) {
  // "Other" row — tan chip + separate white input (WordPress). The chip is the
  // prototype's first-child <span> (its stylesheet keys off that), made
  // keyboard-operable; typing also ticks Other, so its score applies once.
  const onKey = (event: React.KeyboardEvent) => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(); }
  };
  return (
    <div className={`opt${radio ? " opt--radio" : ""} opt--other${selected ? " selected" : ""}`}>
      <span role="button" tabIndex={0} aria-pressed={selected} onClick={onSelect} onKeyDown={onKey}>Other</span>
      <input aria-label={placeholder} placeholder={placeholder} value={value} maxLength={240} onChange={(event) => onText(event.target.value)} />
      <span className="opt__check" />
    </div>
  );
}

function YesNoRow({ value, onChange, sub }: { value: YesNo | ""; onChange: (value: YesNo) => void; sub?: string }) {
  return (
    <div className="quiz__options quiz__options--yn" data-sleep={sub}>
      <Opt label="Yes" radio selected={value === "yes"} onSelect={() => onChange("yes")} />
      <Opt label="No" radio selected={value === "no"} onSelect={() => onChange("no")} />
    </div>
  );
}

type Update = (patch: Partial<Answers> | ((current: Answers) => Partial<Answers>)) => void;

function Question({ screen, answers, update }: { screen: Screen; answers: Answers; update: Update }) {
  if (screen.type === "checkbox") {
    const key = screen.id;
    const chosen = answers[key];
    const otherKey = key === "goals" ? "goalsOther" : "plansOther";
    const exclusive = screen.type === "checkbox" && "exclusive" in screen ? screen.exclusive : null;
    const toggle = (label: string) => update((current) => {
      const now = current[key];
      let next = now.includes(label) ? now.filter((item) => item !== label) : [...now, label];
      // "No other plans" is mutually exclusive with any named plan (XLSX R23).
      if (exclusive) {
        if (label === exclusive && next.includes(exclusive)) next = [exclusive];
        else if (label !== exclusive) next = next.filter((item) => item !== exclusive);
      }
      const patch: Record<string, unknown> = { [key]: next };
      // Un-ticking Other drops its write-in text too, so no orphaned metadata is saved.
      if (!next.includes("Other")) patch[otherKey] = "";
      return patch as Partial<Answers>;
    });
    const typeOther = (text: string) => update((current) => {
      const now = current[key];
      const next = now.includes("Other") ? now : [...now.filter((item) => item !== exclusive), "Other"];
      return { [key]: next, [otherKey]: text } as Partial<Answers>;
    });
    return (
      <>
        <h2 className="quiz__title">{screen.title}</h2>
        <div className="quiz__options">
          {screen.options.map((label) => <Opt key={label} label={label} selected={chosen.includes(label)} onSelect={() => toggle(label)} />)}
          <OtherOpt selected={chosen.includes("Other")} placeholder={screen.otherWriteIn} value={answers[otherKey]} onSelect={() => toggle("Other")} onText={typeOther} />
          {exclusive && <Opt label={exclusive} selected={chosen.includes(exclusive)} onSelect={() => toggle(exclusive)} />}
        </div>
      </>
    );
  }

  if (screen.type === "radio") {
    return (
      <>
        <h2 className="quiz__title">{screen.title}</h2>
        <div className="quiz__options">
          {screen.options.map((label) => <Opt key={label} label={label} radio selected={answers.activity === label} onSelect={() => update({ activity: label })} />)}
        </div>
      </>
    );
  }

  if (screen.type === "yesno") {
    return (
      <>
        <h2 className="quiz__title">{screen.title}</h2>
        <YesNoRow value={answers[screen.id]} onChange={(value) => update({ [screen.id]: value } as Partial<Answers>)} />
      </>
    );
  }

  if (screen.type === "sleep") {
    const sleep = answers.sleep;
    // Functional patches: the three sleep controls share one object and must
    // not overwrite each other when answered in quick succession.
    const setSleep = (field: "enough" | "well" | "hours", value: string) =>
      update((current) => ({ sleep: { ...current.sleep, [field]: value } }));
    return (
      <>
        <div className="sleep-q"><h3>Do you feel like you get enough sleep?</h3><YesNoRow sub="enough" value={sleep.enough} onChange={(value) => setSleep("enough", value)} /></div>
        <div className="sleep-q"><h3>Do you sleep well?</h3><YesNoRow sub="well" value={sleep.well} onChange={(value) => setSleep("well", value)} /></div>
        <div className="sleep-q"><h3>How many hours do you sleep per night?</h3>
          <div style={{ textAlign: "center" }}>
            <input className="num-input" aria-label="Hours of sleep per night" aria-describedby="sleepHoursHint" aria-invalid={sleep.hours.trim() !== "" && !sleepHoursValid(sleep.hours)} inputMode="decimal" placeholder="Enter sleep hours" value={sleep.hours} onChange={(event) => setSleep("hours", event.target.value)} />
            {/* Why Next stays off, said beside the box (human test, 26 Dec 2026). */}
            {sleep.hours.trim() !== "" && !sleepHoursValid(sleep.hours)
              ? <p id="sleepHoursHint" className="field-hint field-hint--error" role="status" style={{ marginTop: 8, color: "#9a3b26" }}>Enter hours as a number from 0 to 24, such as 7 or 7.5.</p>
              : <span id="sleepHoursHint" hidden />}
          </div>
        </div>
      </>
    );
  }

  // radioOther: diet / source
  const value = answers[screen.id];
  const setChoice = (choice: string) => update((current) => ({ [screen.id]: { ...current[screen.id], choice } } as Partial<Answers>));
  return (
    <>
      <h2 className="quiz__title">{screen.title}</h2>
      <div className="quiz__options">
        {screen.options.map((label) => <Opt key={label} label={label} radio selected={value.choice === label} onSelect={() => setChoice(label)} />)}
        <OtherOpt radio selected={value.choice === "Other"} placeholder={screen.otherPlaceholder} value={value.other}
          onSelect={() => setChoice("Other")}
          onText={(text) => update(() => ({ [screen.id]: { choice: "Other", other: text } } as Partial<Answers>))} />
      </div>
    </>
  );
}

/* ---------- result ---------- */

function Result({ view, onSignUp }: { view: ResultView; onSignUp: () => void }) {
  const [declined, setDeclined] = useState(false);
  const [saved, setSaved] = useState<SavedStatus | null>(view.saved);
  const [erasing, setErasing] = useState(false);
  const [erased, setErased] = useState("");
  const { result, stored } = view;
  const number = Number(result.displayed_score).toFixed(1);
  const pct = Math.round(result.displayed_score / 10 * 100);

  async function eraseSaved() {
    let token: string | null = null;
    try { token = sessionStorage.getItem(SAVED_RESULT_TOKEN_KEY); } catch { /* storage unavailable */ }
    if (!token || !(await ask({ title: "Delete your saved result?", text: "Your saved result and the email address you gave are deleted. This cannot be undone.", confirm: "Delete", cancel: "Keep it", danger: true }))) return;
    setErasing(true);
    try {
      const done = await eraseSavedResult(token);
      try { sessionStorage.removeItem(SAVED_RESULT_TOKEN_KEY); sessionStorage.removeItem(PENDING_ANSWERS_KEY); } catch { /* ignore */ }
      setSaved(null);
      setErased(done.message);
    } catch (reason) {
      setErased(reason instanceof Error ? reason.message : "Your saved result could not be deleted right now.");
    } finally { setErasing(false); }
  }

  return (
    <div className="result">
      <h2 className="result__title">Your Health Number</h2>
      <div className="result__ring" style={{ "--pct": `${pct}%` } as React.CSSProperties}><b>{number}</b></div>
      <p className="result__scale">On a scale of 1 to 10, where 1 is very healthy and 10 is very unhealthy, your health number is <strong>{number}</strong>.</p>
      <p className="result__blurb">{result.interpretation}</p>
      {stored ? (
        <div className="result__actions">
          <Link className="quiz__btn quiz__btn--next" href="/app">Go to dashboard</Link>
        </div>
      ) : (
        // Seeing the number does not sign anyone in: Sign Up is offered, and
        // declining keeps the result on screen (build/js/quiz.js renderResult).
        // After "Not now" both buttons stay and the note appears beneath them —
        // what the approved prototype shows (its script hides the buttons, but
        // its CSS keeps them visible; owner decision 14 Nov 2026: keep what
        // Cara saw).
        <>
          <div className="result__actions">
            <button className="quiz__btn quiz__btn--next" type="button" onClick={onSignUp}>Sign Up</button>
            <button className="quiz__btn quiz__btn--prev" type="button" onClick={() => setDeclined(true)}>Not now</button>
          </div>
          {declined && <p className="result__note">Your Health Number stays on this screen &mdash; you can create an account whenever you are ready. <Link href="/">Back to Veye</Link></p>}
        </>
      )}
      {!stored && saved && (
        <div className="result__saved" role="status" data-testid="saved-status">
          <strong>Saved {formatSavedUntil(saved)}.</strong>{" "}
          {view.confirmation === "sent"
            ? `We emailed ${saved.email_masked} a link to confirm the address is yours.`
            : `We could not send the confirmation email to ${saved.email_masked} just now; the result is saved all the same.`}{" "}
          Already a member? <Link href="/login?next=/app/saved-result">Sign in to add it to your account</Link>.{" "}
          <button className="result__link" type="button" onClick={() => void eraseSaved()} disabled={erasing} data-testid="saved-erase">
            {erasing ? "Deleting…" : "Delete my saved result"}
          </button>
        </div>
      )}
      {!stored && !saved && (view.saveFailed || erased) && (
        <p className="result__saved result__saved--warn" role="status" data-testid="saved-status">
          {erased || `Not saved — ${view.saveFailed}`}
        </p>
      )}
      {!stored && !saved && !view.saveFailed && !erased && view.offered && (
        <p className="result__note" data-testid="saved-status">Not saved. Your answers stay in this browser tab only.</p>
      )}
      {/* No "Calculation version" line: the approved result screen
          (build/js/quiz.js renderResult) has none. The version is stored
          with every result and shown wherever results are reviewed. */}
    </div>
  );
}
