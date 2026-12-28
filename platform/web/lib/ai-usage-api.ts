import { apiJson, postJson } from "@/lib/api";

/* The AI usage screen (Companion → Settings → Advanced). Amounts only: how much
   the models are used, for what and by whom, never what was said. */

const BASE = "/api/v1/admin/companion/usage";

export type UsagePeriod = "month" | "today" | "last_30_days";

export type UsageAmount = {
  cost_usd: number;
  answers: number;
  calls: number;
  failed_calls: number;
  /** Of the calls: the provider did not say how much it read or wrote. */
  unreported_calls: number;
  /** Of the calls: not in the cost, because the size or the price is not known. */
  unpriced_calls: number;
  stand_in_calls: number;
};

export type ModelUse = {
  provider: string;
  model: string;
  stand_in: boolean;
  calls: number;
  failed_calls: number;
  input_tokens: number;
  output_tokens: number;
  unreported_calls: number;
  unpriced_calls: number;
  cost_usd: number;
};

export type PurposeUse = {
  key: string;
  label: string;
  describes: string;
  calls: number;
  failed_calls: number;
  unreported_calls: number;
  unpriced_calls: number;
  cost_usd: number;
  models: ModelUse[];
};

/** Days are `YYYY-MM-DD`, in UTC. */
export type PeriodUse = {
  start: string;
  end: string;
  before_start: string;
  before_end: string;
  now: UsageAmount;
  before: UsageAmount | null;
  purposes: PurposeUse[];
};

export type DayUse = { day: string; cost_usd: number; answers: number; unpriced_calls: number };

export type UsageLimits = {
  dollars_a_day: number | null;
  messages_a_day: number | null;
  dollars_today: number;
  all_spent: boolean;
  member_reads: string;
  updated_at: string | null;
  updated_by: string | null;
};

export type AiUsage = {
  today: string;
  counting_since: string | null;
  answers_with: "model" | "stand_in" | "not_set_up";
  model: string | null;
  prices_read: string;
  price_changes: { model: string; on: string; times: number }[];
  periods: Record<UsagePeriod, PeriodUse>;
  days: DayUse[];
  limits: UsageLimits;
};

export type MemberUse = {
  member_id: string;
  name: string;
  email: string;
  archived: boolean;
  answers: number;
  cost_usd: number;
  unpriced_calls: number;
  share: number | null;
  last_used: string | null;
  own_limit: boolean;
  messages_a_day: number | null;
};

export type MemberUsePage = { rows: MemberUse[]; total: number; page: number; page_size: number; total_usd: number; rest_usd: number };

export const getAiUsage = () => apiJson<AiUsage>(BASE);
export const getMemberUsage = (period: UsagePeriod, q: string, page: number) =>
  apiJson<MemberUsePage>(`${BASE}/members?${new URLSearchParams({ period, q, page: String(page) })}`);
export const setUsageLimits = (input: { dollars_a_day: number | null; messages_a_day: number | null }) => postJson<UsageLimits>(`${BASE}/limits`, input, "PUT");
/** This member's own number; `null` is no limit for them. */
export const setMemberLimit = (memberId: string, messages: number | null) => postJson<void>(`${BASE}/members/${memberId}/limit`, { messages_a_day: messages }, "PUT");
/** Back to whatever everyone has. */
export const clearMemberLimit = (memberId: string) => apiJson<void>(`${BASE}/members/${memberId}/limit`, { method: "DELETE" });

/* ---- in words -------------------------------------------------------------- */

const DOLLARS = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

/** Dollars and cents. A real amount that rounds to nothing never reads $0.00. */
export function dollars(amount: number): string {
  return amount > 0 && amount < 0.005 ? "under $0.01" : DOLLARS.format(amount);
}

/** What something cost, when part of it may not be known. */
export function costWords(use: { cost_usd: number; unpriced_calls: number }): string {
  if (use.unpriced_calls === 0) return dollars(use.cost_usd);
  return use.cost_usd > 0 ? `${dollars(use.cost_usd)} or more` : "Cost not known";
}

/** A day is a key, not a moment: read and shown in UTC, it is the same day everywhere. */
export function dayWords(day: string, withYear = false): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC", ...(withYear ? { year: "numeric" } : {}) });
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
