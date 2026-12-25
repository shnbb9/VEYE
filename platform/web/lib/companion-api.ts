import { apiJson, postJson } from "@/lib/api";

export type Source = { source_id: string; document_id: string; chunk_id: string; source_version: number; score: number; title: string };
export type Feedback = { rating: "helpful" | "not_helpful"; reason: string | null; comment: string | null; submitted_at: string };
/** A button under a reply. The server names an application area; routeForAction (guided-flows-api.ts) owns the route, and an unknown one shows nothing. */
export type SuggestedAction = { type: string; target: string | null; label: string };
export type Message = {
  id: string;
  role: "member" | "sprout";
  content: string;
  outcome: string | null;
  sources: Source[];
  feedback: Feedback | null;
  actions?: SuggestedAction[];
  created_at: string;
};
export type Conversation = { id: string; started_at: string; message_count: number; flagged: boolean; messages: Message[] };
export type QuickPrompt = { id: string; label: string; prompt: string };
export type CompanionSession = {
  enabled: boolean;
  name: string;
  welcome: string;
  quick_prompts: QuickPrompt[];
  conversation: Conversation;
  provider: string;
  model: string | null;
};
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
};

export const getCompanionSession = () => apiJson<CompanionSession>("/api/v1/companion/session");
export const askSprout = (message: string, conversation_id: string | null) =>
  postJson<AskResponse>("/api/v1/companion/messages", { message, conversation_id });
export const sendFeedback = (messageId: string, rating: Feedback["rating"], reason?: string, comment?: string) =>
  postJson<Feedback>(`/api/v1/companion/messages/${messageId}/feedback`, { rating, reason: reason ?? null, comment: comment ?? null });
export const clearConversation = () => postJson<Conversation>("/api/v1/companion/conversations/clear", {});
