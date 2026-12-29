"use client";

import Link from "next/link";
import { Fold } from "@/components/motion";
import { ask } from "@/components/confirm-dialog";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useToast } from "@/components/member/member-chrome";
import { PlannedDay } from "@/components/member/planned-day";
import { ReplyText } from "@/components/reply-text";
import { useSession } from "@/components/session";
import { EMAIL_UNVERIFIED, getEarlierMessages, hasEarlier as answerHasEarlier, askSprout, clearConversation, getCompanionSession, savePlannedDay, sendFeedback, stopPlanning, type AskResponse, type CompanionSession, type DayPlan, type Message, type Source, type SuggestedAction } from "@/lib/companion-api";
import { resendVerification } from "@/lib/auth-api";
import {
  FIRST_TIME_FLOW, PROGRESS_GUIDE_FLOW, answerFlow, askInFlow, getFlowSession, getGuidedOverview, pauseFlow, restartFlow, routeForAction,
  skipFlow, startFlow, type FlowSummary, type GuidedOverview, type Step,
} from "@/lib/guided-flows-api";
import { prefersReducedMotion } from "@/lib/member-format";
import { plainReply } from "@/lib/reply-blocks";
import { soundsUrgent, URGENT_UNREACHABLE } from "@/lib/urgent";
import { ApiError, SubmissionKey } from "@/lib/api";
import { clearDraft, draftKey, readDraft, useDraft } from "@/lib/drafts";

/* The approved Veye Companion view (build/dashboard.html, #view-bot): hero
   with the status pill, the full-width chat panel, quick replies, and the
   input bar with the "+" shortcut menu. Free conversation goes through the API
   pipeline (policy gate → approved knowledge → filtered context → provider →
   safety). Guided experiences — Cara's decision trees — run on the server
   (GuidedFlowService); this page renders the current step as Sprout bubbles,
   offers the step's options as buttons, and performs only the structured UI
   actions the server names. */

type Row = Message & { pending?: boolean; typed?: boolean; guided?: boolean; withoutHealth?: boolean; safety?: boolean };

/** The API refused because the member's email address is not verified yet. */
const unverifiedRefusal = (reason: unknown) => reason instanceof ApiError && reason.status === 403 && reason.code === EMAIL_UNVERIFIED;

const OUTCOME_NOTE: Record<string, string> = {
  prohibited: "Sprout does not give amounts or medical answers — a coach confirms those.",
  escalated: "Sprout handed this conversation to a person from the Veye team.",
  // off_topic has no note: the reply itself already says it is outside what Sprout can help with.
  unavailable: "Sprout could not generate a reply just now.",
};

const FLOW_LABEL: Record<string, string> = { [FIRST_TIME_FLOW]: "Introduction to the Veye program", [PROGRESS_GUIDE_FLOW]: "Progress Tracker Guide" };

/** What "Plan with Veye Companion" says for them (Meal Planning opens this page with ?plan=1). */
const PLAN_A_DAY = "Help me plan a day of meals.";

/** A message the server has stored (local rows carry made-up ids). */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

let rowSeq = 0;
const localId = (prefix: string) => `${prefix}-${Date.now()}-${++rowSeq}`;
const sproutRow = (content: string, extra: Partial<Row> = {}): Row =>
  ({ id: localId("sprout"), role: "sprout", content, outcome: null, sources: [], feedback: null, created_at: new Date().toISOString(), typed: false, guided: true, ...extra });
const replyRow = (reply: AskResponse): Row => ({
  id: reply.reply_message_id, role: "sprout", content: reply.reply, outcome: reply.outcome, sources: reply.sources, feedback: null, actions: reply.actions, web_sources: reply.web_sources,
  created_at: new Date().toISOString(),
  // Words somebody may need now are not typed out a letter at a time.
  typed: reply.safety_level !== null && reply.safety_level !== "feelings",
  // Safety words stay fully legible, whatever state the page is in.
  safety: reply.safety_level !== null && reply.safety_level !== "feelings",
  withoutHealth: reply.health_context === "off",
});
/** What a failed send says. Somebody who may not be safe is not left with "try again". */
const sendProblem = (reason: unknown, text: string, fallback: string) => {
  const message = reason instanceof Error ? reason.message : fallback;
  return soundsUrgent(text) && !message.includes("emergency services") ? `${message} ${URGENT_UNREACHABLE}` : message;
};
const memberRow = (content: string): Row =>
  ({ id: localId("member"), role: "member", content, outcome: null, sources: [], feedback: null, created_at: new Date().toISOString(), typed: true, guided: true });

export default function CompanionPage() {
  return <Suspense fallback={null}><CompanionView /></Suspense>;
}

function CompanionView() {
  const router = useRouter();
  const params = useSearchParams();
  const toast = useToast();
  const member = useSession().member;
  const initial = (member?.first_name?.[0] ?? "").toUpperCase();
  const [session, setSession] = useState<CompanionSession | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [input, setInput] = useState("");
  const [thinking, setThinking] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [guided, setGuided] = useState<GuidedOverview | null>(null);
  const [step, setStep] = useState<Step | null>(null);
  const [flowBusy, setFlowBusy] = useState(false);
  const [plan, setPlan] = useState<DayPlan | null>(null);
  const [planBusy, setPlanBusy] = useState(false);
  const threadRef = useRef<HTMLDivElement>(null);
  // Sprout opens on the latest 50 messages; older ones load on request, above,
  // without moving what the member is reading.
  const [earlier, setEarlier] = useState<{ more: boolean; busy: boolean; error: string }>({ more: false, busy: false, error: "" });
  const keepFromBottom = useRef<number | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const pendingNav = useRef<number | null>(null);
  // One key per message: sent again after no answer arrived, the same words
  // carry the same key and Sprout answers once (companion/schemas.py).
  const sproutKey = useRef(new SubmissionKey("sprout"));
  // The words on their way, kept with the draft until Sprout has them, so a
  // session that expires mid-send does not take them along.
  const [sending, setSending] = useState("");
  // Sprout is for members whose email address is verified (owner, 24 Dec
  // 2026). Known from the session's `email_verified`, or from a 403 with the
  // code `email_unverified`; anything else is treated as verified.
  const [refusedUnverified, setRefusedUnverified] = useState(false);
  // The opening load, so a message sent before it lands waits for it instead
  // of being told Sprout is not ready (found by the browser suite, 25 Dec 2026).
  const sessionLoad = useRef<Promise<CompanionSession | null> | null>(null);
  const loadRefusedUnverified = useRef(false);
  const [resend, setResend] = useState<{ state: "idle" | "sending" | "sent" | "failed"; message?: string }>({ state: "idle" });
  useDraft(draftKey("sprout", member?.id), input || sending, (text) => !text.trim(),
           (saved) => { if (saved) setInput((typed) => typed || saved); });

  const refreshGuided = useCallback(() => getGuidedOverview().then(setGuided).catch(() => setGuided(null)), []);

  useEffect(() => {
    let cancelled = false;
    const load = getCompanionSession();
    sessionLoad.current = load.catch((reason) => {
      if (unverifiedRefusal(reason)) loadRefusedUnverified.current = true;
      return null;
    });
    load.then((data) => {
      if (cancelled) return;
      setSession(data);
      setPlan(data.conversation.plan ?? null);
      // A guide's messages live only in this tab (they are not conversation
      // messages), so a reload put them away mid-guide (human test F4, 26 Dec
      // 2026). The thread kept here comes back only while it still holds every
      // message the server has, so it can never show a conversation that moved on.
      const kept = readDraft<Row[]>(draftKey("sprout-thread", member?.id, data.conversation.id));
      const serverRows = data.conversation.messages.map((m) => ({ ...m, typed: true }));
      const keptIds = new Set((kept ?? []).map((row) => row.id));
      setRows(kept && kept.some((row) => row.guided) && serverRows.every((row) => keptIds.has(row.id))
        ? kept.map((row) => ({ ...row, typed: true, pending: false }))
        : serverRows);
      setEarlier({ more: answerHasEarlier(data), busy: false, error: "" });
    }).catch((reason) => {
      if (cancelled) return;
      if (unverifiedRefusal(reason)) { setRefusedUnverified(true); return; }
      const message = reason instanceof Error ? reason.message : "Sprout is not available right now.";
      setError(`${message} If you need urgent help, please contact your local emergency services.`);
    });
    void refreshGuided();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the page opens: the member cannot change while it is open
  }, [refreshGuided]);

  // Arriving with ?flow=<key> (from the dashboard offer, My Progress, or a START_FLOW action) starts or resumes that flow.
  const requestedFlow = params.get("flow");
  useEffect(() => {
    if (!requestedFlow || !guided) return;
    if (guided.flows.some((f) => f.key === requestedFlow)) void openFlow(requestedFlow, "start");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestedFlow, guided !== null]);

  // New rows at the bottom follow the conversation down; rows added above
  // (earlier messages) keep the member exactly where they were reading.
  useLayoutEffect(() => {
    const thread = threadRef.current;
    if (!thread) return;
    if (keepFromBottom.current !== null) {
      thread.scrollTop = thread.scrollHeight - keepFromBottom.current;
      keepFromBottom.current = null;
      return;
    }
    thread.scrollTop = thread.scrollHeight;
  }, [rows, thinking, plan, speaking]);     // the planned day appears once Sprout has finished typing

  async function showEarlier() {
    const oldest = rows.find((row) => !row.pending && UUID.test(row.id));
    if (!oldest || earlier.busy || !session?.conversation?.id) return;
    setEarlier((current) => ({ ...current, busy: true, error: "" }));
    try {
      const page = await getEarlierMessages(session.conversation.id, oldest.id);
      const thread = threadRef.current;
      keepFromBottom.current = thread ? thread.scrollHeight - thread.scrollTop : null;
      setRows((current) => {
        const seen = new Set(current.map((row) => row.id));
        return [...page.messages.filter((m) => !seen.has(m.id)).map((m) => ({ ...m, typed: true })), ...current];
      });
      setEarlier({ more: page.has_earlier && page.messages.length > 0, busy: false, error: "" });
    } catch (reason) {
      setEarlier((current) => ({ ...current, busy: false, error: reason instanceof Error ? reason.message : "Earlier messages could not be loaded." }));
    }
  }

  useEffect(() => {
    if (!menuOpen) return;
    const close = (event: MouseEvent) => { if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", escape); };
  }, [menuOpen]);

  useEffect(() => () => { if (pendingNav.current) window.clearTimeout(pendingNav.current); }, []);

  // Keep the thread in this tab while a guide's messages are in it; cleared at
  // sign-out with every draft (lib/drafts.ts), and when nothing guided is left.
  const threadId = session?.conversation.id;
  useEffect(() => {
    if (!threadId) return;
    const key = draftKey("sprout-thread", member?.id, threadId);
    if (!key) return;
    if (!rows.some((row) => row.guided)) { clearDraft(key); return; }
    try { sessionStorage.setItem(key, JSON.stringify(rows.filter((row) => !row.pending).slice(-120))); } catch { /* the thread still works, without the safety net */ }
  }, [rows, threadId, member?.id]);

  /* ---------------- guided experiences ---------------- */
  function applyStep(next: Step, echo?: string) {
    const additions: Row[] = [];
    if (next.reply) setPlan(next.reply.plan ?? null);
    if (next.reply) {  // it was not an answer to the step: Sprout answers, and the step waits
      setRows((current) => [...current, { ...memberRow(echo ?? ""), id: next.reply!.member_message_id, guided: false }, replyRow(next.reply!)]);
      setStep(next);
      return;
    }
    if (echo) additions.push(memberRow(echo));
    next.messages.forEach((text) => additions.push(sproutRow(text)));
    if (next.clarification) additions.push(sproutRow(next.clarification));
    if (next.node && !next.clarification) additions.push(sproutRow(next.node.text));
    if (next.status === "paused" && !next.node) additions.push(sproutRow("I have saved where we are — start the guide again whenever you are ready and we will pick up from here."));
    setRows((current) => [...current, ...additions]);
    setStep(next);
    void refreshGuided();
    // Structured UI actions only: the server names an application area, this page owns the route.
    for (const action of next.actions) {
      if (action.type === "START_FLOW" && action.target) {
        const target = action.target;
        pendingNav.current = window.setTimeout(() => { void openFlow(target, "start"); }, 900);
      } else {
        const route = routeForAction(action);
        if (route) pendingNav.current = window.setTimeout(() => router.push(route), 1400);
      }
    }
  }

  async function openFlow(key: string, mode: "start" | "restart" | "resume") {
    if (flowBusy) return;
    setFlowBusy(true); setError("");
    try {
      if (mode === "resume") {
        const current = await getFlowSession(key);
        if (current && (current.status === "in_progress" || current.status === "paused")) { applyStep(await startFlow(key)); return; }
      }
      applyStep(mode === "restart" ? await restartFlow(key) : await startFlow(key));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The guided experience could not start.");
    } finally { setFlowBusy(false); }
  }

  /** A button under a reply. The guide opens here; everything else is a page of the app. */
  function act(action: SuggestedAction) {
    if (action.type === "START_FLOW") { if (action.target) void openFlow(action.target, "start"); return; }
    const route = routeForAction(action);
    if (route) router.push(route);
  }

  async function choose(key: string, label: string) {
    if (!step || flowBusy) return;
    setFlowBusy(true); setError("");
    try { applyStep(await answerFlow(step.flow_key, { choice: key, steps_taken: step.steps_taken }), label); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Sprout could not record that choice."); }
    finally { setFlowBusy(false); }
  }

  async function pause() {
    if (!step) return;
    try { const paused = await pauseFlow(step.flow_key); setStep(paused); setRows((c) => [...c, sproutRow("Paused. Start the guide again whenever you like and we will continue from this step.")]); void refreshGuided(); }
    catch { toast.flash("Could not pause the guide"); }
  }

  async function explore() {
    try {
      const skipped = await skipFlow(FIRST_TIME_FLOW);
      setStep(null);
      setRows((c) => [...c, memberRow("I would like to explore on my own."), ...skipped.messages.map((m) => sproutRow(m))]);
      void refreshGuided();
    } catch { toast.flash("Could not save that choice"); }
  }

  const awaiting = step && step.status === "in_progress" && step.node && step.node.type !== "COMPLETE" ? step.node : null;
  const unverified = session?.email_verified === false || refusedUnverified;

  /* ---------------- free conversation ---------------- */
  async function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || thinking) return;
    if (unverified) { setInput((typed) => typed || trimmed); return; }
    let current = session;
    if (!current && sessionLoad.current) {  // still on its way: wait for it, holding the words
      setSending(trimmed);
      try { current = await sessionLoad.current; } finally { setSending(""); }
      if (current?.email_verified === false || loadRefusedUnverified.current) { setInput((typed) => typed || trimmed); return; }
    }
    if (!current) {  // it could not be reached: nothing typed is lost, and nobody is left with silence
      setError(sendProblem(null, trimmed, "Sprout is not ready yet. Please try again in a moment."));
      setInput((typed) => typed || trimmed);
      return;
    }
    setError("");
    setSending(trimmed);
    try { await deliver(trimmed, current); } finally { setSending(""); }
  }

  async function deliver(trimmed: string, session: CompanionSession) {
    // A step is waiting: a question (ends with ?) goes to Sprout and the step stays; anything else answers the step.
    if (awaiting && step) {
      const isQuestion = /\?\s*$/.test(trimmed);
      if (!isQuestion) {
        setFlowBusy(true);
        try { applyStep(await answerFlow(step.flow_key, { text: trimmed, steps_taken: step.steps_taken }), trimmed); }
        catch (reason) {
          if (unverifiedRefusal(reason)) setRefusedUnverified(true);
          else setError(sendProblem(reason, trimmed, "Sprout could not read that reply."));
          setInput((typed) => typed || trimmed);
        }
        finally { setFlowBusy(false); }
        return;
      }
      const optimistic: Row = { ...memberRow(trimmed), guided: false, pending: true };
      setRows((current) => [...current, optimistic]);
      setThinking(true);
      try {
        const { reply, step: same } = await askInFlow(step.flow_key, trimmed);
        setPlan(reply.plan ?? null);
        setRows((current) => [
          ...current.filter((row) => row.id !== optimistic.id),
          { ...optimistic, id: reply.member_message_id, pending: false },
          replyRow(reply),
          ...(reply.safety_level && reply.safety_level !== "feelings" ? [] : [sproutRow(`Back to where we were: ${same.node?.text ?? ""}`)]),
        ]);
        setStep(same);
      } catch (reason) {
        setRows((current) => current.filter((row) => row.id !== optimistic.id));
        if (unverifiedRefusal(reason)) setRefusedUnverified(true);
        else setError(sendProblem(reason, trimmed, "Sprout could not answer just now."));
        setInput((typed) => typed || trimmed);
      } finally { setThinking(false); }
      return;
    }
    const optimistic: Row = { id: localId("pending"), role: "member", content: trimmed, outcome: null, sources: [], feedback: null, created_at: new Date().toISOString(), pending: true, typed: true };
    setRows((current) => [...current, optimistic]);
    setThinking(true);
    try {
      const reply = await askSprout(trimmed, session.conversation.id, sproutKey.current.for(trimmed));
      sproutKey.current.settle();
      setPlan(reply.plan ?? null);
      setRows((current) => [
        ...current.filter((row) => row.id !== optimistic.id),
        { ...optimistic, id: reply.member_message_id, pending: false },
        replyRow(reply),
      ]);
      setSession((current) => current ? { ...current, conversation: { ...current.conversation, id: reply.conversation_id, message_count: current.conversation.message_count + 2 } } : current);
    } catch (reason) {
      sproutKey.current.settle(reason);
      setRows((current) => current.filter((row) => row.id !== optimistic.id));
      if (unverifiedRefusal(reason)) setRefusedUnverified(true);
      else setError(sendProblem(reason, trimmed, "Sprout could not answer just now."));
      setInput((typed) => typed || trimmed);  // what they wrote is not lost with it
    } finally { setThinking(false); }
  }

  // "Plan with Veye Companion" in Meal Planning: asked once, when Sprout is ready to answer.
  const askedToPlan = params.get("plan") !== null;
  const planAsked = useRef(false);
  useEffect(() => {
    if (!askedToPlan || !session || planAsked.current) return;
    planAsked.current = true;
    router.replace("/app/companion");
    if (!plan) void send(PLAN_A_DAY);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the conversation has loaded
  }, [askedToPlan, session !== null]);

  async function savePlan() {
    if (!session || planBusy) return;
    setPlanBusy(true); setError("");
    try {
      await savePlannedDay(session.conversation.id);
      setPlan(null);
      setRows((current) => [...current, sproutRow("Saved. It is in Meal Planning now, where you can rename it, change it or put it on a date.",
        { actions: [{ type: "OPEN_MEAL_PLANNING", target: null, label: "Open Meal Planning" }] })]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The day could not be saved. Please try again.");
    } finally { setPlanBusy(false); }
  }

  async function stopPlan() {
    if (!session || planBusy) return;
    if (plan?.can_save && !(await ask({ title: "Stop planning this day?", text: "The day you have put together so far is not kept.", confirm: "Stop planning", cancel: "Keep going" }))) return;
    setPlanBusy(true);
    try { await stopPlanning(session.conversation.id); setPlan(null); }
    catch { toast.flash("Could not stop planning"); }
    finally { setPlanBusy(false); }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = input;
    setInput("");
    void send(text);
    inputRef.current?.focus();
  }

  async function clear() {
    // A whole conversation goes from view at one press: ask first (human test, 26 Dec 2026).
    if (rows.length && !(await ask({
      title: "Start a new conversation?",
      text: "This conversation is put away and Sprout starts fresh. You will not see these messages here again.",
      confirm: "Start a new conversation", cancel: "Keep this one" }))) return;
    try {
      const conversation = await clearConversation();
      setRows([]);
      setPlan(null);
      setEarlier({ more: false, busy: false, error: "" });
      setSession((current) => current ? { ...current, conversation, welcome: current.welcome } : current);
    } catch { toast.flash("Could not clear the conversation"); }
  }

  async function rate(message: Row, rating: "helpful" | "not_helpful", reason?: string) {
    try {
      const feedback = await sendFeedback(message.id, rating, reason);
      setRows((current) => current.map((row) => (row.id === message.id ? { ...row, feedback } : row)));
      toast.flash(rating === "helpful" ? "Marked as helpful" : "Thank you — feedback noted");
    } catch { toast.flash("Feedback could not be saved"); }
  }

  function copy(text: string) {
    navigator.clipboard?.writeText(plainReply(text)).then(() => toast.flash("Message copied")).catch(() => toast.flash("Copy is not available"));
  }

  async function sendLinkAgain() {
    setResend({ state: "sending" });
    try {
      const delivery = await resendVerification();
      setResend(delivery.status === "sent"
        ? { state: "sent" }
        : { state: "failed", message: "The link could not be sent just now. Please try again in a little while." });
    } catch (reason) {
      setResend({ state: "failed", message: reason instanceof Error ? reason.message : "The link could not be sent just now." });
    }
  }

  const status = thinking ? "thinking" : speaking ? "speaking" : "online";
  const label = thinking ? "Thinking" : speaking ? "Speaking" : session && !session.enabled ? "Offline" : "Online";
  const showQuick = session !== null && rows.length === 0 && !awaiting;
  const name = session?.name ?? "Sprout";
  const flowsAvailable = guided?.flows ?? [];

  // Said once, not under every answer in a run of them: a Sprout reply shows
  // the "without your health information" note only when the Sprout reply
  // before it did not. One pass over the conversation, instead of re-scanning
  // everything before each row on every keystroke in the message box.
  const healthNoteAt = useMemo(() => {
    let previousWithout = false;
    return rows.map((row) => {
      if (row.role !== "sprout") return false;
      const show = row.withoutHealth === true && !previousWithout;
      previousWithout = row.withoutHealth === true;
      return show;
    });
  }, [rows]);

  return (
    <>
      <header className="bot-hero fade-in">
        <div className="bot-hero-text">
          <span className="mood-eyebrow">Veye Companion</span>
          <h1>Meet <span className="bot-name-highlight">{name}</span>, your Veye companion</h1>
          <p>Ask me anything &mdash; meal ideas, stress tips, supplement timing, progress check-ins. I&rsquo;m here whenever you need a nudge.</p>
        </div>
        <div className="bot-status" data-state={status}>
          <span className="status-dot" />
          <span className="status-label">{label}</span>
        </div>
      </header>

      <div className="bot-layout fade-in d1">
        <section className={`chat-panel${unverified ? " is-locked" : ""}`} data-testid="chat-panel">
          <header className="chat-panel-head">
            <div className="chat-panel-title"><span className="status-mini-dot" />Conversation</div>
            <button className="chat-clear" type="button" aria-label="Clear chat" onClick={() => void clear()}>
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><path d="M3 5h10M6 5V3h4v2M5 5v9a1 1 0 0 0 1 1h4a1 1 0 0 0 1-1V5" /></svg>
              Clear
            </button>
          </header>

          {unverified && (
            <div className="sprout-verify" role="status" data-testid="sprout-verify">
              <p>Please verify your email address to talk with Sprout. We sent you a link when you signed up.</p>
              {resend.state === "sent"
                ? <p className="sprout-verify__done" data-testid="sprout-verify-sent">Sent — check your inbox.</p>
                : <button type="button" disabled={resend.state === "sending"} onClick={() => void sendLinkAgain()} data-testid="sprout-verify-resend">
                    {resend.state === "sending" ? "Sending…" : "Send the link again"}
                  </button>}
              {resend.state === "failed" && <p className="sprout-verify__error" role="alert">{resend.message}</p>}
            </div>
          )}

          {step && step.status !== "skipped" && (
            <div className="guided-bar" role="status" aria-live="polite">
              <span className="guided-bar__label">
                <span className="guided-bar__dot" aria-hidden="true" />
                {FLOW_LABEL[step.flow_key] ?? step.flow_title}{step.section_title ? <> &middot; {step.section_title}</> : null}
                {step.status === "paused" && <> &middot; paused</>}
                {step.status === "completed" && <> &middot; complete</>}
              </span>
              <span className="guided-bar__actions">
                {step.status === "in_progress" && <button type="button" className="guided-bar__btn" onClick={() => void pause()}>Pause</button>}
                {step.status === "paused" && <button type="button" className="guided-bar__btn" onClick={() => void openFlow(step.flow_key, "start")}>Resume</button>}
                {step.status === "completed" && <button type="button" className="guided-bar__btn" onClick={() => void openFlow(step.flow_key, "restart")}>Start again</button>}
                <button type="button" className="guided-bar__btn guided-bar__btn--quiet" onClick={() => setStep(null)} aria-label="Hide the guide bar">Close</button>
              </span>
            </div>
          )}

          <div className="chat-thread" ref={threadRef} aria-live="polite">
            {earlier.more && (
              <div className="chat-earlier">
                <button type="button" className="chat-earlier__btn" disabled={earlier.busy} onClick={() => void showEarlier()} data-testid="sprout-earlier">
                  {earlier.busy ? "Loading earlier messages…" : "Show earlier messages"}
                </button>
                {earlier.error && <p className="chat-error" role="alert">{earlier.error}</p>}
              </div>
            )}
            {session && rows.length === 0 && !thinking && (
              <BotRow content={session.welcome} typed={false} onTypingChange={setSpeaking} />
            )}
            {rows.map((row, index) => row.role === "member"
              ? <UserRow key={row.id} row={row} initial={initial} onCopy={copy} />
              : <BotRow key={row.id} row={row} content={row.content} typed={row.typed !== false} safety={row.safety === true} onTypingChange={setSpeaking}
                        // Said once, not under every answer in a run of them.
                        withoutHealth={healthNoteAt[index]}
                        actions={offered(row, guided)} busy={flowBusy} onAct={act}
                        onRate={row.guided ? undefined : (rating, reason) => void rate(row, rating, reason)} onCopy={copy} />)}
            {plan && plan.meals.length > 0 && !thinking && !speaking && <PlannedDay plan={plan} busy={planBusy} onSave={() => void savePlan()} onStop={() => void stopPlan()} />}
            {thinking && (
              <div className="msg-row bot msg-typing" id="typingIndicator">
                <div className="msg-avatar">🌿</div>
                <div className="msg-bubble"><span className="dot" /><span className="dot" /><span className="dot" /></div>
              </div>
            )}
            {error && <p className="chat-error" role="alert">{error}</p>}
            {session && !session.enabled && <p className="chat-error" role="status">Sprout is switched off at the moment. If you need urgent help, please contact your local emergency services.</p>}
          </div>

          {/* Step options: Cara's decision trees are yes/no by design, so the branches are explicit buttons. */}
          {awaiting && (
            <div className="quick-replies guided-choices" id="guidedChoices">
              <span className="qr-label">{awaiting.type === "QUESTION" ? "When you're ready:" : "Choose:"}</span>
              {awaiting.type === "QUESTION"
                ? <button className="qr-btn qr-btn--guided" type="button" disabled={flowBusy || unverified} onClick={() => void choose("", awaiting.answer_label ?? "Continue")}>{awaiting.answer_label ?? "Continue"}</button>
                : awaiting.choices.map((choice) => (
                  <button key={choice.key} className="qr-btn qr-btn--guided" type="button" disabled={flowBusy || unverified} onClick={() => void choose(choice.key, choice.label)}>{choice.label}</button>
                ))}
            </div>
          )}

          {/* Guided experiences available when nothing is waiting */}
          {!awaiting && guided && flowsAvailable.length > 0 && (
            <div className="quick-replies guided-offer" id="guidedOffer">
              {/* The approved label in both states (build/dashboard.html #guidedOffer). */}
              <span className="qr-label">Sprout can guide you:</span>
              {guided.first_arrival_offer ? (
                <>
                  <button className="qr-btn qr-btn--guided" type="button" disabled={flowBusy || unverified} onClick={() => void openFlow(FIRST_TIME_FLOW, "start")}>Guide me</button>
                  <button className="qr-btn" type="button" disabled={flowBusy || unverified} onClick={() => void explore()}>Explore on my own</button>
                </>
              ) : flowsAvailable.map((flow) => <FlowChip key={flow.key} flow={flow} busy={flowBusy || unverified} onOpen={openFlow} />)}
            </div>
          )}

          {/* Hidden means out of reach too: Tab skipped past nothing visible (human test, 26 Dec 2026). */}
          <div className={`quick-replies${showQuick ? "" : " hidden"}`} id="quickReplies" inert={!showQuick || undefined} aria-hidden={!showQuick || undefined}>
            <span className="qr-label">Try asking:</span>
            {(session?.quick_prompts ?? []).map((prompt) => (
              <button key={prompt.id} className="qr-btn" type="button" disabled={unverified} onClick={() => void send(prompt.prompt)}>{prompt.label}</button>
            ))}
          </div>

          <form className="chat-input" id="chatForm" method="post" onSubmit={submit}>
            <div ref={menuRef} style={{ display: "contents" }}>
              <button type="button" className="chat-attach" aria-label="Open quick actions" aria-haspopup="menu" aria-expanded={menuOpen} disabled={unverified} onClick={() => setMenuOpen((open) => !open)}>
                <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><line x1="10" y1="4" x2="10" y2="16" /><line x1="4" y1="10" x2="16" y2="10" /></svg>
              </button>
              <div className="chat-add-menu" role="menu" hidden={!menuOpen}>
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); void openFlow(PROGRESS_GUIDE_FLOW, "start"); }}>Progress Tracker Guide</button>
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); void openFlow(FIRST_TIME_FLOW, "start"); }}>{FLOW_LABEL[FIRST_TIME_FLOW]}</button>
                <button type="button" role="menuitem" disabled={thinking} onClick={() => { setMenuOpen(false); void send(PLAN_A_DAY); }}>Plan a day of meals</button>
                <button type="button" role="menuitem" onClick={() => router.push("/app/food-diary")}>Add a food diary entry</button>
                <button type="button" role="menuitem" onClick={() => router.push("/app/mood")}>Log today&rsquo;s mood</button>
                <button type="button" role="menuitem" onClick={() => router.push("/app/progress")}>View My Progress</button>
              </div>
            </div>
            <input ref={inputRef} id="chatInput" type="text" autoComplete="off" maxLength={500}
                   placeholder={awaiting ? "Type an answer, or ask a question ending with ?" : `Ask ${name} anything…`}
                   value={input} onChange={(event) => setInput(event.target.value)} disabled={unverified || (session ? !session.enabled : false)} />
            <button type="submit" className="chat-send" aria-label="Send message" disabled={unverified || thinking || flowBusy || !input.trim()}>
              <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M2 10 L18 2 L14 18 L10 12 L2 10 Z" /><line x1="10" y1="12" x2="18" y2="2" /></svg>
            </button>
          </form>
        </section>
      </div>
    </>
  );
}

function FlowChip({ flow, busy, onOpen }: { flow: FlowSummary; busy: boolean; onOpen: (key: string, mode: "start" | "restart" | "resume") => Promise<void> }) {
  const session = flow.session;
  const label = FLOW_LABEL[flow.key] ?? flow.title;
  if (session?.status === "in_progress" || session?.status === "paused") {
    return <button className="qr-btn qr-btn--guided" type="button" disabled={busy} onClick={() => void onOpen(flow.key, "start")}>{session.status === "paused" ? "Resume" : "Continue"}: {label}</button>;
  }
  if (session?.status === "completed") {
    return <button className="qr-btn" type="button" disabled={busy} onClick={() => void onOpen(flow.key, "restart")}>{label} again</button>;
  }
  return <button className="qr-btn qr-btn--guided" type="button" disabled={busy} onClick={() => void onOpen(flow.key, "start")}>{label}</button>;
}

function timeOf(iso: string) {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

function UserRow({ row, initial, onCopy }: { row: Row; initial: string; onCopy: (text: string) => void }) {
  return (
    <div className="msg-row user" style={row.pending ? { opacity: 0.7 } : undefined}>
      <div className="msg-avatar">{initial || "•"}</div>
      <div className="msg-content">
        <div className="msg-bubble">{row.content}</div>
        <div className="msg-meta">
          <span className="msg-time">{timeOf(row.created_at)}</span>
          <span className="msg-actions"><button type="button" className="msg-action" onClick={() => onCopy(row.content)}>Copy</button></span>
        </div>
      </div>
    </div>
  );
}

/** What a reply's buttons can still do: a page this build knows, or a guide that is offered. */
function offered(row: Row, guided: GuidedOverview | null): SuggestedAction[] {
  return (row.actions ?? []).filter((action) => action.type === "START_FLOW"
    ? guided?.flows.some((flow) => flow.key === action.target) ?? false
    : routeForAction(action) !== null);
}

function BotRow({ row, content, typed, safety = false, withoutHealth = false, actions = [], busy = false, onAct, onTypingChange, onRate, onCopy }: {
  row?: Row; content: string; typed: boolean; safety?: boolean; withoutHealth?: boolean;
  actions?: SuggestedAction[]; busy?: boolean; onAct?: (action: SuggestedAction) => void; onTypingChange: (typing: boolean) => void;
  onRate?: (rating: "helpful" | "not_helpful", reason?: string) => void; onCopy?: (text: string) => void;
}) {
  const [shown, setShown] = useState(typed ? content : "");
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [sourcesOpen, setSourcesOpen] = useState(false);

  useEffect(() => {
    if (typed) { setShown(content); return; }
    if (prefersReducedMotion()) { setShown(content); return; }
    let index = 0;
    let frame = 0;
    onTypingChange(true);
    const tick = () => {
      index = Math.min(content.length, index + 2);
      setShown(content.slice(0, index));
      if (index < content.length) frame = window.setTimeout(tick, 16);
      else onTypingChange(false);
    };
    tick();
    return () => { window.clearTimeout(frame); onTypingChange(false); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [content, typed]);

  const helpful = row?.feedback?.rating === "helpful";
  const note = row?.outcome ? OUTCOME_NOTE[row.outcome] : undefined;
  const sources: Source[] = row?.sources ?? [];

  return (
    <div className={`msg-row bot${safety ? " is-safety" : ""}`}>
      <div className="msg-avatar">🌿</div>
      <div className="msg-content">
        <div className="msg-bubble"><div className="msg-typewriter"><ReplyText text={shown} partial={shown.length < content.length} /></div></div>
        {note && <p className="msg-note">{note}</p>}
        {withoutHealth && (
          <p className="msg-note" data-testid="without-health">
            Answered without your health information. <Link href="/app/settings?section=privacy">Turn on personalization</Link> if you want Sprout to use it.
          </p>
        )}
        {actions.length > 0 && (
          <div className="msg-suggested" role="group" aria-label="Open in Veye" data-testid="suggested-actions">
            {actions.map((action) => (
              <button key={`${action.type}-${action.target ?? ""}`} type="button" className="qr-btn" disabled={busy} onClick={() => onAct?.(action)}>{action.label}</button>
            ))}
          </div>
        )}
        {(row?.web_sources?.length ?? 0) > 0 && (
          <p className="msg-note" data-testid="web-sources">
            From the web:{" "}
            {row?.web_sources?.map((site, at) => (
              <span key={site.url}>{at > 0 && ", "}<a href={site.url} target="_blank" rel="noopener noreferrer nofollow">{site.title}</a></span>
            ))}
          </p>
        )}
        {sources.length > 0 && (
          <div className="msg-sources">
            <button type="button" className="msg-action msg-sources__toggle" aria-expanded={sourcesOpen} onClick={() => setSourcesOpen((open) => !open)}>
              Sources · {sources.length}
            </button>
            <Fold open={sourcesOpen}>
              <ul className="msg-sources__list">
                {sources.map((source) => (
                  // The version and the retrieval score are the console's business; the member reads the title.
                  <li key={source.chunk_id}>{source.title}</li>
                ))}
              </ul>
            </Fold>
          </div>
        )}
        {row && (
          <>
            <div className="msg-meta">
              <span className="msg-time">{timeOf(row.created_at)}</span>
              <span className="msg-actions">
                <button type="button" className="msg-action" onClick={() => onCopy?.(content)}>Copy</button>
                {onRate && <button type="button" className="msg-action" aria-pressed={helpful} onClick={() => onRate("helpful")}>Helpful</button>}
                {onRate && <button type="button" className="msg-action" aria-expanded={feedbackOpen} onClick={() => setFeedbackOpen((open) => !open)}>Feedback</button>}
              </span>
            </div>
            {onRate && (
              <Fold className="msg-feedback" open={feedbackOpen}>
                {["Not relevant", "Incorrect", "Other"].map((reason) => (
                  <button key={reason} type="button" onClick={() => { setFeedbackOpen(false); onRate("not_helpful", reason); }}>{reason}</button>
                ))}
              </Fold>
            )}
            {row.feedback && row.feedback.rating === "not_helpful" && <p className="msg-note">Feedback noted{row.feedback.reason ? `: ${row.feedback.reason}` : ""}.</p>}
          </>
        )}
      </div>
    </div>
  );
}
