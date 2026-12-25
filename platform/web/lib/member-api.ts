/* Member account, Mood Tracker, Food Diary, Requests, published content and
   support details — the Phase-1 slices added on 21 Sep 2026. Every member
   call is for the signed-in member only (`/members/me/…`). */

import type { Appearance } from "@/lib/appearance";
import type { Account } from "@/lib/auth-api";
import { apiJson, ME, postJson, SLOW_TIMEOUT_MS } from "@/lib/api";
import { apiPath } from "@/lib/api-base";

/* ---- profile ------------------------------------------------------------- */

export type ProfileInput = { first_name: string; last_name: string; phone?: string | null; postal_code?: string | null };

export const updateProfile = (input: ProfileInput) => postJson<Account>(`/api/v1/members/${ME}/profile`, input, "PUT");

/** Light, Dark or Match device, for the signed-in account (both portals). */
/* keepalive: chosen and then the page reloaded at once, the save still reaches
   the account (otherwise the account's old choice wins when the page comes back). */
export const updateAppearance = (appearance: Appearance) =>
  apiJson<Account>(`/api/v1/members/${ME}/appearance`, { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ appearance }) });

/** A square of the upright original, in its pixels (see AvatarCropDialog). */
export type PhotoCrop = { x: number; y: number; size: number };

/** A new picture; the avatar is cut from `crop` (the centred square without one). */
export async function uploadPhoto(file: File, crop?: PhotoCrop): Promise<Account> {
  const body = new FormData();
  body.append("file", file, file.name);
  if (crop) {
    body.append("crop_x", String(crop.x));
    body.append("crop_y", String(crop.y));
    body.append("crop_size", String(crop.size));
  }
  return apiJson<Account>(`/api/v1/members/${ME}/photo`, { method: "POST", body });
}

/** Cut the avatar again from the kept original — no new upload. */
export const recropPhoto = (crop: PhotoCrop) => postJson<Account>(`/api/v1/members/${ME}/photo/crop`, crop, "PUT");

export const removePhoto = () => apiJson<Account>(`/api/v1/members/${ME}/photo`, { method: "DELETE" });

/** The member's own photo URL, cache-busted by the account's photo_version. */
export const myPhotoUrl = (version: string) => apiPath(`/api/v1/members/${ME}/photo?v=${encodeURIComponent(version)}`);
/** The kept original the crop editor works on (the owner's own only). */
export const myOriginalPhotoUrl = (version: string) => apiPath(`/api/v1/members/${ME}/photo?size=original&v=${encodeURIComponent(version)}`);
export const exportUrl = () => apiPath(`/api/v1/members/${ME}/export`);

/* ---- mood ---------------------------------------------------------------- */

export type Mood = "happy" | "excited" | "calm" | "neutral" | "tired" | "stressed" | "sad" | "angry";
export type MoodEntry = { id: string; entry_date: string; mood: Mood; mood_label: string; note: string; created_at: string; updated_at: string };
export type MoodStats = {
  month: string; days_logged_this_month: number; day_streak: number; top_mood: Mood | null; top_mood_label: string | null;
  balance_score: number | null; balance_window_days: number; balance_entries: number;
};
export type MoodOverview = { entries: MoodEntry[]; stats: MoodStats; latest: MoodEntry | null };

/** The browser's calendar day (YYYY-MM-DD) — streaks and the 30-day window follow the member's clock. */
export function localDateKey(date = new Date()): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export const getMood = (month?: string) =>
  apiJson<MoodOverview>(`/api/v1/members/${ME}/mood?today=${localDateKey()}${month ? `&month=${month}` : ""}`);
export const logMood = (entry_date: string, mood: Mood, note: string) =>
  postJson<MoodEntry>(`/api/v1/members/${ME}/mood?today=${localDateKey()}`, { entry_date, mood, note }, "PUT");
export const removeMood = (entry_date: string) => apiJson<void>(`/api/v1/members/${ME}/mood/${entry_date}`, { method: "DELETE" });

/* ---- food diary ---------------------------------------------------------- */

/** The prototype macro estimate (grams and kcal), calculated by the API.
    Null everywhere while it is switched off (owner, 22 Dec 2026). */
export type Macros = { protein_g: number; carbs_g: number; fat_g: number; kcal: number };
export type Meal = { id: string; entry_date: string; meal_time: string; description: string; feelings: string[]; notes: string; created_at: string; updated_at: string;
  /** Changes when the meal's photo does; null = no photo. */
  photo_version?: string | null } & { [K in keyof Macros]: number | null };
export type DiaryHistoryDay = { entry_date: string; meals: number; kcal: number | null; saved: boolean; last_updated: string | null };
export type DiaryDay = { entry_date: string; meals: Meal[]; totals: Macros | null; saved_at: string | null; history: DiaryHistoryDay[]; feelings: string[]; days_logged: number; created_id?: string | null };
export type MealInput = { entry_date: string; meal_time: string; description: string; feelings: string[]; notes: string };

export const getDiaryDay = (date: string) => apiJson<DiaryDay>(`/api/v1/members/${ME}/food-diary?date=${date}`);
export const addMeal = (input: MealInput) => postJson<DiaryDay>(`/api/v1/members/${ME}/food-diary`, input);
export const updateMeal = (id: string, input: MealInput) => postJson<DiaryDay>(`/api/v1/members/${ME}/food-diary/${id}`, input, "PUT");
export const removeMeal = (id: string) => apiJson<DiaryDay>(`/api/v1/members/${ME}/food-diary/${id}`, { method: "DELETE" });
export const estimateMacros = (description: string) =>
  postJson<{ estimate: Macros | null }>(`/api/v1/members/${ME}/food-diary/estimate`, { description });
export const saveDiaryDay = (date: string) => postJson<DiaryDay>(`/api/v1/members/${ME}/food-diary/days/${date}/save`, {});
export const getDiaryFeedback = (date: string) => apiJson<{ entry_date: string; text: string }>(`/api/v1/members/${ME}/food-diary/feedback?date=${date}`);

/* A meal's photo (15 Nov 2026): a file, a camera snapshot or a link the API
   fetches and keeps its own copy of. One per meal; a new one replaces it. */
export async function addMealPhoto(mealId: string, photo: Blob, name = "meal.jpg"): Promise<DiaryDay> {
  const body = new FormData();
  body.append("file", photo, name);
  return apiJson<DiaryDay>(`/api/v1/members/${ME}/food-diary/${mealId}/photo`, { method: "PUT", body });
}
export const addMealPhotoFromLink = (mealId: string, url: string) =>
  postJson<DiaryDay>(`/api/v1/members/${ME}/food-diary/${mealId}/photo/link`, { url }, "POST", SLOW_TIMEOUT_MS);
export const removeMealPhoto = (mealId: string) => apiJson<DiaryDay>(`/api/v1/members/${ME}/food-diary/${mealId}/photo`, { method: "DELETE" });
export const mealPhotoUrl = (mealId: string, version: string, size: "full" | "thumb" = "thumb") =>
  apiPath(`/api/v1/members/${ME}/food-diary/${mealId}/photo?size=${size}&v=${encodeURIComponent(version)}`);

/* ---- meal planning ------------------------------------------------------- */

export const MEAL_TYPES = ["Meal", "Snack", "Breakfast", "Lunch", "Dinner", "Brunch", "Exercise", "Routine"] as const;
export type PlanMeal = { name: string; type: string; time: string; notes: string };
export type PlanDay = { id: string; name: string; notes: string; describe: string; mode: "manual" | "ai"; meals: PlanMeal[]; assigned_date: string | null; created_at: string; updated_at: string };
export type PlanDays = { days: PlanDay[]; created_id: string | null };
export type PlanDayInput = { name: string; notes: string; describe: string; mode: "manual" | "ai"; meals: PlanMeal[] };
export type SampleDay = { key: string; label: string; options: { label: string | null; meals: PlanMeal[] }[] };

const PLANS = `/api/v1/members/${ME}/meal-plans`;
export const getPlanDays = () => apiJson<PlanDays>(`${PLANS}/days`);
export const getSampleDays = () => apiJson<SampleDay[]>(`${PLANS}/samples`);
export const createPlanDay = (input: PlanDayInput) => postJson<PlanDays>(`${PLANS}/days`, input);
export const updatePlanDay = (id: string, input: PlanDayInput) => postJson<PlanDays>(`${PLANS}/days/${id}`, input, "PUT");
export const duplicatePlanDay = (id: string) => postJson<PlanDays>(`${PLANS}/days/${id}/duplicate`, {});
export const assignPlanDay = (id: string, date: string) => postJson<PlanDays>(`${PLANS}/days/${id}/assign`, { date });
export const deletePlanDay = (id: string) => apiJson<PlanDays>(`${PLANS}/days/${id}`, { method: "DELETE" });
export const copySampleDay = (key: string, option: number) => postJson<PlanDays>(`${PLANS}/samples/copy`, { key, option });

/* ---- requests ------------------------------------------------------------ */

export type RequestKind = "contact_us" | "help_question" | "join_beta";
export type RequestStatus = "new" | "in_progress" | "resolved";
/* Veye's answer as the member sees it: the words and when they were sent. The
   console's own record — who typed it, where it went, whether the send
   succeeded — is not on this wire at all. */
export type MemberReply = { id: string; body: string; created_at: string };
export type MemberRequest = {
  id: string; kind: RequestKind; kind_label: string; status: RequestStatus; status_label: string; source: string;
  name: string; email: string; subject: string; message: string; created_at: string; updated_at: string;
  replies: MemberReply[];
};
export type Submitted = { id: string; kind: RequestKind; status: RequestStatus; created_at: string; already_open: boolean };

export const myRequests = () => apiJson<MemberRequest[]>(`/api/v1/members/${ME}/requests`);
// Join Beta is not sent by members (14 Nov 2026, restored 24 Dec 2026); the kind
// stays in RequestKind because requests already held are still read.
export const sendMemberRequest = (input: { kind: Exclude<RequestKind, "join_beta">; subject?: string; message?: string; page?: string }) =>
  postJson<Submitted>(`/api/v1/members/${ME}/requests`, input);
export const sendPublicRequest = (input: { kind: "contact_us" | "help_question"; name?: string; email?: string | null; subject?: string; message: string; page?: string }) =>
  postJson<Submitted>("/api/v1/requests", input);

/* ---- published content + support details --------------------------------- */

export type PublishedEntry = { key: string; category: string | null; title: string; body: string; display_order: number };
export const getPublishedContent = (group: "help_faq" | "member_copy") => apiJson<PublishedEntry[]>(`/api/v1/content/${group}`);

/* ---- Health Data Sharing Permission -------------------------------------- */
/* Only the member grants, declines or withdraws. Withdrawal takes effect on
   the console's next request, not when something expires. */
export type HealthPermissionEvent = {
  id: string; from_state: string; to_state: string; actor: string;
  actor_name: string; source: string; policy_version: string; created_at: string;
  terms_version?: number | null; terms_hash?: string | null; scope?: string[] | null;
  purpose?: string | null; recipient?: string | null; expiry_rule?: string | null; note?: string | null;
};
/** The terms a member reads before deciding (architecture V2 §4.4). The two
 *  HTML fields are generated by the API from a validated document tree with
 *  every text node escaped — never markup anybody typed. */
export type SharingTerms = {
  version: number; label: string; hash: string; published_at: string | null; published_by: string;
  summary_html: string; summary_text: string; details_html: string;
  purpose: string; recipient: string; categories: string[]; companion_use: string;
  expiry_rule: string; withdrawal: string; not_covered: string; decline_effect: string;
};
export type HealthPermission = {
  state: "not_requested" | "requested" | "granted" | "declined" | "revoked";
  state_label: string;
  shares_health_data: boolean;
  policy_version: string;
  current_policy_version: string;
  explanation: string;
  requested_at: string | null;
  requested_by_name: string;
  decided_at: string | null;
  revoked_at: string | null;
  events: HealthPermissionEvent[];
  terms?: SharingTerms | null;
  open_request?: { ref: string; requested_at: string | null; requested_by_name: string; automatic: boolean } | null;
  email_verified?: boolean | null;
};
const PERMISSION = `/api/v1/members/${ME}/health-permission`;
export const getHealthPermission = () => apiJson<HealthPermission>(PERMISSION);
export const getSharingRequest = (ref: string) => apiJson<HealthPermission>(`${PERMISSION}/request/${encodeURIComponent(ref)}`);
/** A decision is sent with the terms it was made against; the API refuses it
 *  if those are no longer the current terms. */
type Decision = { terms: Pick<SharingTerms, "version" | "hash">; requestRef?: string | null };
const decision = (d: Decision) => ({ terms_version: d.terms.version, terms_hash: d.terms.hash, request_ref: d.requestRef ?? null });
export const grantHealthPermission = (d: Decision) => postJson<HealthPermission>(`${PERMISSION}/grant`, decision(d));
export const declineHealthPermission = (d: Decision) => postJson<HealthPermission>(`${PERMISSION}/decline`, decision(d));
export const revokeHealthPermission = () => postJson<HealthPermission>(`${PERMISSION}/revoke`, {});

/* Sprout personalization: the member's other choice. It has its own words, its
   own record and its own routes; nothing about the one above is sent with it. */
export type SproutTerms = {
  version: number; label: string; hash: string; title: string; purpose: string; recipient: string; information: string[];
  never: string; separate: string; outside_ai: string; withdrawal: string; without: string; expiry_rule: string;
};
export type SproutPermissionEvent = { id: string; from_state: string; to_state: string; policy_version: string; terms_version: number | null; created_at: string };
export type SproutPermission = {
  state: "off" | "on" | "turned_off";
  state_label: string;
  personalizes: boolean;
  authorized_at: string | null;
  revoked_at: string | null;
  policy_version: string;
  terms: SproutTerms;
  email_verified: boolean;
  events: SproutPermissionEvent[];
  was_combined: boolean;
};
const SPROUT = `/api/v1/members/${ME}/sprout-permission`;
export const getSproutPermission = () => apiJson<SproutPermission>(SPROUT);
/** Sent with the exact words on screen, so a yes is never credited to words that have since changed. */
export const turnOnSprout = (terms: SproutTerms) =>
  postJson<SproutPermission>(`${SPROUT}/grant`, { terms_version: terms.version, terms_hash: terms.hash });
export const turnOffSprout = () => postJson<SproutPermission>(`${SPROUT}/revoke`, {});

/* The dashboard's Personal tip: written by Sprout from the member's own
   summaries, cached per member, and regenerated only when their data moves.
   `generated` is false when this is the honest fallback, so the screen can
   say which it is rather than passing a placeholder off as personalisation. */
export type PersonalTip = {
  text: string; generated: boolean; generated_at: string | null;
  source: "companion" | "fallback"; tip_version: string;
};
// May be written by Sprout on the way, so it is given a model's time.
export const getPersonalTip = () => apiJson<PersonalTip>("/api/v1/companion/personal-tip", { timeoutMs: SLOW_TIMEOUT_MS });

export type SupportDetails = { support_email: string; support_phone: string };
export const getSupportDetails = () => apiJson<SupportDetails>("/api/v1/settings/support");

/* ---- Food Choices -------------------------------------------------------- */
/* The member screen is the approved prototype's four checklists (owner's
   choice, 14 Nov 2026). Their lists come from the API (`checklist.py`, taken
   from the prototype itself), so the screen holds no food data of its own:
   a second copy here is exactly how the prototype's scoring once drifted. */

export type FoodChecklistGroup = { tier: string; label: string; items: string[] };
export type FoodChecklistCategory = { key: string; label: string; info: string; tier_info: string; groups: FoodChecklistGroup[] };
export type FoodChecklistCatalog = { categories: FoodChecklistCategory[]; custom_tiers: string[] };
export type FoodCustomTier = "best" | "fair" | "limit";
export type FoodCustomFood = { name: string; tier: FoodCustomTier; status: "pending" };
export type FoodChecklist = {
  selections: Record<string, string[]>;
  custom: Record<string, FoodCustomFood[]>;
  gotit: Record<string, boolean>;
  saved_at: string | null;
};
export type FoodChecklistInput = {
  selections: Record<string, string[]>;
  custom: Record<string, { name: string; tier: FoodCustomTier }[]>;
  gotit: Record<string, boolean>;
};

const FOOD_CHECKLIST = `/api/v1/members/${ME}/food-choices/checklist`;
export const getFoodChecklistCatalog = () => apiJson<FoodChecklistCatalog>(`${FOOD_CHECKLIST}/catalog`);
export const getFoodChecklist = () => apiJson<FoodChecklist>(FOOD_CHECKLIST);
export const saveFoodChecklist = (input: FoodChecklistInput) => postJson<FoodChecklist>(FOOD_CHECKLIST, input, "PUT");

/* The HOW TO meal builder's lists and plan. Kept with its API, but not on the
   member screen since 14 Nov 2026. Every tier, portion and rule comes from
   the API, which reads them from one transcribed source (`app/food_choices/`). */

export type FoodSex = "woman" | "man";
export type FoodOccasion = "meal" | "snack";

export type FoodChoiceItem = {
  name: string;
  tier: string;
  tier_label: string;
  /** The source's own wording, or null where it states no amount. */
  portion: string | null;
  favorable: boolean | null;
  source_ref: string;
};
export type FoodChoiceTier = { tier: string; label: string; allowance: string | null; foods: FoodChoiceItem[] };
export type FoodChoiceGroup = { group: "protein" | "carbohydrate" | "fat"; tiers: FoodChoiceTier[] };
export type FoodChoiceCatalog = {
  sex: FoodSex; source: string; groups: FoodChoiceGroup[]; notes: Record<string, string>;
};

export type FoodChoiceSelections = {
  sex: string;
  selections: Record<string, string[]>;
  write_ins: Record<string, string[]>;
  write_in_note: string;
};
export type FoodChoiceSelectionsInput = {
  sex?: string;
  selections?: Record<string, string[]>;
  write_ins?: Record<string, string[]>;
};

export type HowToPrompt = {
  step: string; text: string; answer: "time" | "choice" | "foods" | "none";
  options: string[]; notes: string[]; recap: string[]; candidates: string[]; source_ref: string;
};
export type HowToOccasion = {
  kind: FoodOccasion; at: string | null; at_label: string | null; confirmed: boolean;
  proteins: string[]; carbohydrates: string[]; fats: string[];
};
export type HowToPlan = {
  id: string; sex: FoodSex; step: string;
  wake: string | null; wake_label: string | null;
  bedtime: string | null; bedtime_label: string | null;
  done_eating_reason: string; occasions: HowToOccasion[]; prompt: HowToPrompt; complete: boolean;
};
export type HowToAnswer = { time?: string; choice?: string; foods?: string[]; cooked?: boolean };

const FOOD_CHOICES = `/api/v1/members/${ME}/food-choices`;

export const getFoodCatalog = (sex: FoodSex, occasion: FoodOccasion = "meal") =>
  apiJson<FoodChoiceCatalog>(`${FOOD_CHOICES}/catalog?sex=${sex}&occasion=${occasion}`);
export const getFoodSelections = () => apiJson<FoodChoiceSelections>(`${FOOD_CHOICES}/selections`);
export const saveFoodSelections = (input: FoodChoiceSelectionsInput) =>
  postJson<FoodChoiceSelections>(`${FOOD_CHOICES}/selections`, input, "PUT");

export const getHowToPlan = () => apiJson<HowToPlan | null>(`${FOOD_CHOICES}/how-to`);
export const startHowToPlan = (sex: FoodSex) => postJson<HowToPlan>(`${FOOD_CHOICES}/how-to`, { sex });
export const answerHowToPlan = (answer: HowToAnswer) =>
  postJson<HowToPlan>(`${FOOD_CHOICES}/how-to/answer`, answer);
export const discardHowToPlan = () => apiJson<void>(`${FOOD_CHOICES}/how-to`, { method: "DELETE" });

/* ---- the Fitness library (15 Nov 2026) ----------------------------------- */
/* Videos the console adds per goal: one main video, the rest nine to a page.
   Players come from the providers' privacy domains only. */

export type FitnessGoalKey = "stronger" | "weight" | "fit" | "performance";
export type FitnessVideo = {
  id: string; goal: FitnessGoalKey; provider: "youtube" | "vimeo"; title: string; subtitle: string;
  embed_url: string; watch_url: string; thumbnail_url: string | null; is_main: boolean;
};
export type FitnessLibrary = {
  goal: FitnessGoalKey; goals: { key: FitnessGoalKey; label: string; count: number }[];
  main: FitnessVideo | null; videos: FitnessVideo[]; page: number; pages: number; total: number; page_size: number;
};

export const getFitnessLibrary = (goal?: FitnessGoalKey, page = 1) =>
  apiJson<FitnessLibrary>(`/api/v1/fitness/library?${goal ? `goal=${goal}&` : ""}page=${page}`);

/* One row a day saying the app was opened — nothing about what was done. Best
   effort: a member never waits for it or sees it fail. */
export const recordActivity = () => apiJson<void>("/api/v1/members/me/activity", { method: "POST" }).catch(() => undefined);
/* A form was begun. Which one and when; never an answer. */
export type InstrumentKey = "health_number" | "body_composition" | "blood_markers" | "health_assessment" | "simple_quiz";
export const recordAssessmentStart = (instrument: InstrumentKey) =>
  postJson<void>("/api/v1/members/me/assessment-starts", { instrument }).catch(() => undefined);
