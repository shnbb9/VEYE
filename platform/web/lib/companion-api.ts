import { SLOW_TIMEOUT_MS, apiJson, postJson } from "@/lib/api";

export type Source = { source_id: string; document_id: string; chunk_id: string; source_version: number; score: number; title: string };
export type Feedback = { rating: "helpful" | "not_helpful"; reason: string | null; comment: string | null; submitted_at: string };
/** A button under a reply. The server names an application area; routeForAction (guided-flows-api.ts) owns the route, and an unknown one shows nothing. */
export type SuggestedAction = { type: string; target: string | null; label: string };
/** A site that a web search returned for a reply. */
export type WebSource = { title: string; url: string };
export type Message = {
  id: string;
  role: "member" | "sprout";
  content: string;
  outcome: string | null;
  sources: Source[];
  feedback: Feedback | null;
  actions?: SuggestedAction[];
  web_sources?: WebSource[];
  created_at: string;
};
/** The day of meals being put together in the conversation (companion/planner.py). */
export type DayPlan = { wake: string; bed: string; complete: boolean; can_save: boolean; meals: { kind: string; time: string; foods: string }[] };
/** `messages` is the latest page (50); `has_earlier` says older ones exist.
 *  An API that does not send it is read as "nothing earlier". */
export type Conversation = { id: string; started_at: string; message_count: number; flagged: boolean; messages: Message[]; has_earlier?: boolean; plan?: DayPlan | null };
export type QuickPrompt = { id: string; label: string; prompt: string };
export type CompanionSession = {
  enabled: boolean;
  name: string;
  welcome: string;
  quick_prompts: QuickPrompt[];
  conversation: Conversation;
  provider: string;
  model: string | null;
  /** False while the member's email address is not verified: Sprout then
   *  answers nothing (owner, 24 Dec 2026). Absent from an older API, which
   *  is read as verified. */
  email_verified?: boolean | null;
};
/** The `code` the API sends with its 403 while the address is unverified. */
export const EMAIL_UNVERIFIED = "email_unverified";
export type AskResponse = {
  conversation_id: string;
  member_message_id: string;
  reply_message_id: string;
  reply: string;
  outcome: "answered" | "prohibited" | "escalated" | "off_topic" | "unavailable" | "support" | "safety";
  policy_outcome: string;
  policy_category: string | null;
  sources: Source[];
  actions: SuggestedAction[];
  web_sources?: WebSource[];
  context_scopes: string[];
  provider: string | null;
  model: string | null;
  safety_result: string | null;
  trace_id: string | null;
  personalized: boolean;
  /** What happened to the member's health information: their Sprout choice is off, or this environment may not use it. */
  health_context: "used" | "off" | "restricted" | "none";
  /** How worried the fixed rules were about the message, if at all. */
  safety_level: string | null;
  plan?: DayPlan | null;
};

const CONVERSATION_ROUTE = "/api/v1/companion/session";
export const getCompanionSession = () => apiJson<CompanionSession>(CONVERSATION_ROUTE);

/** Whether older messages exist, wherever the answer put the flag. */
export function hasEarlier(answer: { has_earlier?: unknown; conversation?: { has_earlier?: unknown } | null } | null | undefined): boolean {
  return answer?.conversation?.has_earlier === true || answer?.has_earlier === true;
}

/** The page of messages before `before` (oldest first) in the member's own
 *  conversation (companion/routes.py earlier_messages). */
export async function getEarlierMessages(conversationId: string, before: string, limit = 50): Promise<{ messages: Message[]; has_earlier: boolean }> {
  const answer = await apiJson<{ messages?: Message[]; has_earlier?: boolean }>(
    `/api/v1/companion/conversations/${encodeURIComponent(conversationId)}/messages?before=${encodeURIComponent(before)}&limit=${limit}`);
  return { messages: answer.messages ?? [], has_earlier: answer.has_earlier === true };
}
/** `idempotency_key`: the same message sent again after no answer arrived
 *  reuses it, so Sprout is not asked (or paid) twice (companion/schemas.py). */
export const askSprout = (message: string, conversation_id: string | null, idempotency_key?: string) =>
  postJson<AskResponse>("/api/v1/companion/messages", { message, conversation_id, idempotency_key: idempotency_key ?? null }, "POST", SLOW_TIMEOUT_MS);
export const sendFeedback = (messageId: string, rating: Feedback["rating"], reason?: string, comment?: string) =>
  postJson<Feedback>(`/api/v1/companion/messages/${messageId}/feedback`, { rating, reason: reason ?? null, comment: comment ?? null });
export const savePlannedDay = (conversation_id: string) => postJson<{ day_id: string; name: string }>("/api/v1/companion/plan/save", { conversation_id });
export const stopPlanning = (conversation_id: string) => postJson<void>("/api/v1/companion/plan/stop", { conversation_id });
export const clearConversation = () => postJson<Conversation>("/api/v1/companion/conversations/clear", {});
