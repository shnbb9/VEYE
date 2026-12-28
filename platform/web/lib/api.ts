import type { HealthResult } from "@/lib/health-number";
import { apiPath } from "@/lib/api-base";

/** The only member reference the browser may use: the signed-in member. */
export const ME = "me";

export type HealthNumberHistoryItem = Pick<HealthResult,
  "attempt_id" | "displayed_score" | "status" | "bucket" | "category" | "interpretation" | "calculation_version" | "completed_at"
>;

export type HealthNumberHistory = {
  member_id: string;
  latest: HealthNumberHistoryItem | null;
  history: HealthNumberHistoryItem[];
};

export type BodyCompositionInput = {
  sex: "Woman" | "Man";
  weight: number;
  height: number;
  abdomen?: number;
  hips?: number;
  waist?: number;
  wrist?: number;
};

export type BodyCompositionHistoryItem = {
  attempt_id: string;
  sex: BodyCompositionInput["sex"];
  measurements: Partial<Omit<BodyCompositionInput, "sex">> & { sex?: string };
  bmi: number | null;
  body_fat_percent: number | null;
  fat_mass_lb: number | null;
  lean_mass_lb: number | null;
  body_fat_available: boolean;
  unavailable_reason: string | null;
  calculation_version: string;
  completed_at: string;
};

export type BodyCompositionResult = BodyCompositionHistoryItem & { member_id: string };

export type BodyCompositionHistory = {
  member_id: string;
  latest: BodyCompositionHistoryItem | null;
  history: BodyCompositionHistoryItem[];
};

/* ---- Blood Test Markers -------------------------------------------------- */

export type BloodMarkerKey = "tg" | "hdl" | "insulin" | "glucose" | "aa" | "epa" | "hba1c";
export type BloodCalculationKey = "tg_hdl" | "homa_ir" | "aa_epa" | "hba1c";
export type MarkerStatus = "optimal" | "moderate" | "high" | "undefined";

/** Lab values as reported; `aa_epa` is accepted only as a lab-reported ratio
 *  when AA and EPA are not both supplied. Ratios are never client-computed. */
export type BloodMarkersInput = Partial<Record<BloodMarkerKey, number>> & { aa_epa?: number };

export type BloodMarkersRecommendation = {
  state: "none" | "ok" | "review";
  epa_dha_dose: string | null;
  lead: string | null;
};

export type BloodMarkersHistoryItem = {
  attempt_id: string;
  markers: Record<BloodMarkerKey, number | null>;
  tg_hdl: number | null;
  homa_ir: number | null;
  aa_epa: number | null;
  aa_epa_source: "calculated" | "entered" | null;
  in_range: Record<BloodCalculationKey, boolean | null>;
  classification: Record<BloodCalculationKey, MarkerStatus | null>;
  recommendation: BloodMarkersRecommendation;
  calculation_version: string;
  completed_at: string;
};

export type BloodMarkersResult = BloodMarkersHistoryItem & { member_id: string };

export type BloodMarkersHistory = {
  member_id: string;
  latest: BloodMarkersHistoryItem | null;
  history: BloodMarkersHistoryItem[];
};

export class ApiError extends Error {
  status: number;
  /** A machine-readable reason the API added beside `detail`, e.g.
   *  "email_unverified"; null when it gave none. */
  code: string | null;
  constructor(status: number, message: string, code: string | null = null) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** Every request carries the HttpOnly session cookie (same-site in local
 *  development, same-origin behind Nginx in production). */
/** The CSRF token the API set for this browser. Readable on purpose: a page
 *  on another origin can make the browser send the cookie but cannot read it,
 *  so echoing it back in a header is what proves the request came from here. */
export function csrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)veye_csrf=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : null;
}

/** The header a hand-rolled fetch must add; empty when there is no token. */
export function csrfHeaders(): Record<string, string> {
  const token = csrfToken();
  return token ? { "X-Veye-Csrf": token } : {};
}

export const UNREACHABLE = "Veye cannot be reached right now. Please check your connection and try again.";
export const TOO_SLOW = "Veye took too long to answer. Please try again.";
export const TROUBLE = "Veye is having trouble right now. Please try again shortly.";

/** How long an ordinary request may take before the page stops waiting. */
export const DEFAULT_TIMEOUT_MS = 20_000;
/** A file going up, or an answer a model writes (Sprout, a drafted tip). */
export const SLOW_TIMEOUT_MS = 120_000;

/** No answer arrived at all: dropped connection or the page gave up waiting.
 *  The request may or may not have reached the server, so a retry of the
 *  same submission should carry the same idempotency key. */
export class NoAnswerError extends Error {
  readonly timedOut: boolean;
  constructor(message: string, timedOut: boolean) {
    super(message);
    this.timedOut = timedOut;
  }
}

export type VeyeInit = RequestInit & { timeoutMs?: number };

/** fetch, with the browser's own "Failed to fetch" / "Load failed" put into
 *  words, and a time limit: a server that never answers used to leave the
 *  page spinning for as long as the browser cared to wait. A request the page
 *  itself cancelled stays a cancelled request.
 *
 *  An AbortController and a timer rather than AbortSignal.timeout/any: `any`
 *  arrived in Safari 17.4, and an iPhone a version behind would otherwise fail
 *  every request. The timer is left running so it also bounds reading the
 *  body; aborting after the body has been read does nothing. */
export async function veyeFetch(input: string, init?: VeyeInit): Promise<Response> {
  const { timeoutMs, signal: outer, ...rest } = init ?? {};
  const limit = timeoutMs ?? (rest.body instanceof FormData ? SLOW_TIMEOUT_MS : DEFAULT_TIMEOUT_MS);
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, limit);
  if (outer) {
    if (outer.aborted) controller.abort(outer.reason);
    else outer.addEventListener("abort", () => controller.abort(outer.reason), { once: true });
  }
  try {
    return await fetch(input, { ...rest, signal: controller.signal });
  } catch (reason) {
    clearTimeout(timer);
    if (timedOut) throw new NoAnswerError(TOO_SLOW, true);
    if (reason instanceof DOMException && reason.name === "AbortError") throw reason;
    throw new NoAnswerError(UNREACHABLE, false);
  }
}

/** The body of an answer, read under the same time limit as the request. */
async function readJson<T>(response: Response): Promise<T> {
  try {
    return await response.json() as T;
  } catch (reason) {
    if (reason instanceof DOMException && reason.name === "AbortError") throw new NoAnswerError(TOO_SLOW, true);
    throw reason;
  }
}

/** Words for a refusal the API did not explain itself. */
export function fallbackMessage(status: number, retryAfter: string | null): string {
  if (status === 429) {
    const seconds = retryAfter !== null && /^\d+$/.test(retryAfter.trim()) ? Number(retryAfter.trim()) : null;
    if (seconds === null) return "Too many attempts just now. Please wait a moment and try again.";
    if (seconds < 60) return `Too many attempts just now. Please try again in ${Math.max(1, seconds)} second${seconds === 1 ? "" : "s"}.`;
    const minutes = Math.ceil(seconds / 60);
    return `Too many attempts just now. Please try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`;
  }
  if (status >= 500) return TROUBLE;
  return "This Veye result is not available right now.";
}

/** The event the session provider listens for when the API answers 401. */
export const UNAUTHORIZED_EVENT = "veye:unauthorized";

export function announceUnauthorized(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
}

export async function apiJson<T>(path: string, options?: VeyeInit): Promise<T> {
  const method = (options?.method ?? "GET").toUpperCase();
  const token = method === "GET" || method === "HEAD" ? null : csrfToken();
  const headers = token ? { ...(options?.headers ?? {}), "X-Veye-Csrf": token } : options?.headers;
  const response = await veyeFetch(apiPath(path), { credentials: "include", ...options, headers });
  if (!response.ok) {
    // The session this page was built on is gone (expired, signed out
    // elsewhere, deactivated). Said once to the session provider, which asks
    // the API who is signed in and lets the route guard take the person to
    // sign-in, instead of every card showing the refusal in place.
    if (response.status === 401) announceUnauthorized();
    const detail = await response.json().catch(() => null) as { detail?: unknown; code?: unknown } | null;
    // A gateway's 502/504 page is not the API's sentence; the API's own words win.
    throw new ApiError(response.status, describeDetail(detail?.detail) ?? fallbackMessage(response.status, response.headers.get("Retry-After")),
                       typeof detail?.code === "string" ? detail.code : null);
  }
  if (response.status === 204) return undefined as T;
  return readJson<T>(response);
}

export function postJson<T>(path: string, body: unknown, method = "POST", timeoutMs?: number, headers?: Record<string, string>): Promise<T> {
  return apiJson<T>(path, { method, headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body), timeoutMs });
}

/* ---- one submission, one key ------------------------------------------------ */

/** A key the API accepts (`^[A-Za-z0-9._:-]{8,128}$`). */
export function newIdempotencyKey(prefix = "k"): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return `${prefix}-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

/** Whether the server may still have done (or still be doing) what was asked.
 *  True for no answer at all, a 409 "already being processed", and a gateway
 *  that gave up waiting (502/504): a retry must then carry the same key, so the
 *  server hands back the first result instead of doing the work twice. Any
 *  other answer is the server's own verdict, and a later try is a new attempt
 *  — the API keeps a claimed key whose work failed, so reusing it after a
 *  definite failure would be refused as "in progress" for as long as it is kept. */
export function outcomeUnknown(reason: unknown): boolean {
  if (reason instanceof NoAnswerError) return true;
  return reason instanceof ApiError && (reason.status === 409 || reason.status === 502 || reason.status === 504);
}

/** Holds one idempotency key per submission: the same words sent again after
 *  an unknown outcome reuse it; a success, a definite refusal or different
 *  words start a new one. */
export class SubmissionKey {
  private key: string | null = null;
  private text: string | null = null;
  constructor(private readonly prefix: string) {}

  /** The key for sending `text` now. */
  for(text: string): string {
    if (this.key === null || this.text !== text) {
      this.key = newIdempotencyKey(this.prefix);
      this.text = text;
    }
    return this.key;
  }

  /** After an attempt: keep the key only while the outcome is unknown. */
  settle(reason?: unknown): void {
    if (reason !== undefined && outcomeUnknown(reason)) return;
    this.key = null;
    this.text = null;
  }
}

/** A field name as a person reads it: "hba1c" -> "HbA1c", "fasting_glucose" -> "Fasting glucose". */
function fieldWords(name: string): string {
  const known: Record<string, string> = { hba1c: "HbA1c", hdl: "HDL", ldl: "LDL", tg: "Triglycerides", aa: "AA", epa: "EPA", aa_epa: "AA/EPA" };
  if (known[name.toLowerCase()]) return known[name.toLowerCase()];
  const words = name.replace(/_/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : "";
}

/** FastAPI returns a string for domain errors and a list for validation errors.
 *  A list item names its field: say which, in words, and say each thing once
 *  (human test, 26 Dec 2026: "Input should be greater than 0" twice, no field). */
export function describeDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== "object" || !("msg" in item)) return null;
        const msg = String((item as { msg: unknown }).msg);
        // Our own checks already write a whole sentence ("Weight must be between 50 and 1,000 lb.").
        if (msg.startsWith("Value error, ")) return msg.slice("Value error, ".length);
        const loc = (item as { loc?: unknown }).loc;
        const last = Array.isArray(loc) ? loc.filter((part) => typeof part === "string" && part !== "body").pop() : undefined;
        const field = typeof last === "string" ? fieldWords(last) : "";
        const said = msg.replace(/^Input should be /, "must be ");
        return field ? `${field}: ${said}.` : msg;
      })
      .filter((item): item is string => Boolean(item));
    if (messages.length) return [...new Set(messages)].join(" ");
  }
  return null;
}

/* The scales, bands and goals the trackers draw, from where they are scored. */
export type Scale = { low: number; high: number; step: number; bands: { upto: number; bucket: string; label: string }[] };
export type ProgressScales = { health_number: Scale; health_assessment: Scale; blood_markers: { key: BloodCalculationKey; ideal: string; low: number | null; high: number }[] };
export const getProgressScales = () => apiJson<ProgressScales>("/api/v1/progress-scales");

export async function getHealthNumberHistory(): Promise<HealthNumberHistory> {
  return apiJson<HealthNumberHistory>(`/api/v1/members/${ME}/health-number`);
}

/** A signed-in member's retake, scored and stored by the API (nothing is
 *  calculated in the browser). */
export async function calculateHealthNumber(answers: Record<string, unknown>): Promise<HealthResult> {
  return postJson<HealthResult>("/api/v1/health-number/calculate", { answers });
}

export async function getBodyCompositionHistory(): Promise<BodyCompositionHistory> {
  return apiJson<BodyCompositionHistory>(`/api/v1/members/${ME}/body-composition`);
}

export async function calculateBodyComposition(input: BodyCompositionInput): Promise<BodyCompositionResult> {
  return apiJson<BodyCompositionResult>("/api/v1/body-composition/calculate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ input }),
  });
}

export async function getBloodMarkersHistory(): Promise<BloodMarkersHistory> {
  return apiJson<BloodMarkersHistory>(`/api/v1/members/${ME}/blood-markers`);
}

export type BloodMarkersPreview = Pick<BloodMarkersHistoryItem, "tg_hdl" | "homa_ir" | "aa_epa" | "aa_epa_source" | "in_range" | "calculation_version">;

/** The same server calculation without saving — backs the live "Calculated"
 *  fields while the member types. */
export async function previewBloodMarkers(input: BloodMarkersInput): Promise<BloodMarkersPreview> {
  return apiJson<BloodMarkersPreview>("/api/v1/blood-markers/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ input }),
  });
}

export async function calculateBloodMarkers(input: BloodMarkersInput): Promise<BloodMarkersResult> {
  return apiJson<BloodMarkersResult>("/api/v1/blood-markers/calculate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ input }),
  });
}

/* ---- Health Assessment (11 questions, 11–33, lower is better) ------------ */

export type HealthAssessmentQuestion = { key: string; label: string; options: { value: 1 | 2 | 3; label: string }[]; info: string };

export type HealthAssessmentDefinition = {
  questions: HealthAssessmentQuestion[];
  scale_min: number;
  scale_max: number;
  polyphenol_lines: { amount: string; note: string }[];
  neurological_row: { epa_dha_dose: string; condition: string; note: string };
  calculation_version: string;
};

export type HealthAssessmentHistoryItem = {
  attempt_id: string;
  answers: Record<string, 1 | 2 | 3>;
  total: number;
  bucket: string;
  status: string;
  interpretation: string;
  tone: "good" | "moderate" | "elevated" | "significant";
  epa_dha_dose: string;
  polyphenol_lines: { amount: string; note: string }[];
  calculation_version: string;
  completed_at: string;
};

export type HealthAssessmentResult = HealthAssessmentHistoryItem & { member_id: string };

export type HealthAssessmentHistory = {
  member_id: string;
  latest: HealthAssessmentHistoryItem | null;
  history: HealthAssessmentHistoryItem[];
};

export const getHealthAssessmentDefinition = () => apiJson<HealthAssessmentDefinition>("/api/v1/health-assessment/definition");
export const getHealthAssessmentHistory = () => apiJson<HealthAssessmentHistory>(`/api/v1/members/${ME}/health-assessment`);
export const calculateHealthAssessment = (answers: Record<string, 1 | 2 | 3>) =>
  postJson<HealthAssessmentResult>("/api/v1/health-assessment/calculate", { input: { answers } });

/* ---- Simple Quiz (8 yes/no; a count, never a Health Number input) --------- */

export type SimpleQuizDefinition = {
  questions: { key: string; label: string }[];
  total_questions: number;
  progress_note: string;
  calculation_version: string;
};

export type SimpleQuizHistoryItem = {
  attempt_id: string;
  answers: Record<string, "yes" | "no">;
  yes_count: number;
  no_count: number;
  summary: string;
  progress_note: string;
  calculation_version: string;
  completed_at: string;
};

export type SimpleQuizResult = SimpleQuizHistoryItem & { member_id: string };

export type SimpleQuizHistory = {
  member_id: string;
  latest: SimpleQuizHistoryItem | null;
  history: SimpleQuizHistoryItem[];
};

export const getSimpleQuizDefinition = () => apiJson<SimpleQuizDefinition>("/api/v1/simple-quiz/definition");
export const getSimpleQuizHistory = () => apiJson<SimpleQuizHistory>(`/api/v1/members/${ME}/simple-quiz`);
export const calculateSimpleQuiz = (answers: Record<string, "yes" | "no">) =>
  postJson<SimpleQuizResult>("/api/v1/simple-quiz/calculate", { input: { answers } });

/* ---- Care Studio content published for members --------------------------- */

export type MemberCareItem = {
  id: string;
  kind: "fitness" | "supplement" | "resource";
  title: string;
  description: string;
  category: string | null;
  content_type: "video" | "program" | "article" | "link" | "copy";
  youtube_embed_url: string | null;
  external_url: string | null;
  body: string;
  cautions: string | null;
  references: string | null;
  display_order: number;
};

export const getPublishedCare = (kind: MemberCareItem["kind"]) => apiJson<MemberCareItem[]>(`/api/v1/care/${kind}`);
