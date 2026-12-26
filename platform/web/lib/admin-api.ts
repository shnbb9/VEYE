import { SLOW_TIMEOUT_MS, apiJson, postJson } from "@/lib/api";
import { apiPath } from "@/lib/api-base";
import type { Message } from "@/lib/companion-api";

const BASE = "/api/v1/admin/companion";

export type Overview = {
  conversations_total: number;
  conversations_needing_review: number;
  feedback_total: number;
  feedback_unreviewed: number;
  knowledge_sources_active: number;
  knowledge_sources_total: number;
  traces_last_7_days: number;
  escalations_last_7_days: number;
  llm_provider: string;
  llm_model: string | null;
  langfuse_status: string;
};

export type ConversationSummary = {
  id: string;
  member_name: string;
  member_email: string;
  started_at: string;
  last_message_at: string;
  message_count: number;
  flagged: boolean;
  flag_reason: string | null;
  reviewed_at: string | null;
  reviewed_by: string | null;
  resolved_at: string | null;
  resolved_by: string | null;
  priority: "high" | "medium" | "low" | null;
  first_message: string;
  feedback_rating: string | null;
  outcomes: string[];
};

export type PolicyDecision = {
  id: string;
  outcome: string;
  category: string | null;
  matched_rule: string | null;
  retrieval_scopes: string[];
  member_data_scopes: string[];
  reason: string;
  policy_version: string;
  created_at: string;
};

export type AdminMessage = Message & {
  provider: string | null;
  model: string | null;
  latency_ms: number | null;
  safety_result: string | null;
  context_scopes: string[];
  /** Written from health information the member does not share with the team: the content is a notice, not the reply. */
  withheld: boolean;
  trace_id: string | null;
  policy_decision: PolicyDecision | null;
};

export type ConversationDetail = {
  summary: ConversationSummary;
  member: { name: string; email: string; member_since: string; health_number: string; email_verified: boolean; is_synthetic: boolean };
  messages: AdminMessage[];
};

export type FeedbackRow = {
  id: string;
  conversation_id: string;
  message_id: string;
  member_name: string;
  rating: string;
  reason: string | null;
  comment: string | null;
  submitted_at: string;
  reviewed_at: string | null;
  reviewed_by: string | null;
  reply_excerpt: string;
  reply_withheld: boolean;
};

export type KnowledgeDocument = {
  id: string;
  source_version: number;
  filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
  is_current: boolean;
  ingestion_status: string;
  ingestion_error: string | null;
  /** What the reader took and what it left behind. Not a failure. */
  extraction_note: string | null;
  /** Part of it was not read, or it holds something to look at before approving it. */
  needs_checking: boolean;
  chunk_count: number;
  ingested_at: string | null;
  created_at: string;
};

export type KnowledgeSource = {
  id: string;
  title: string;
  type: string;
  scope_key: string;
  scope_label: string;
  description: string;
  reference_label: string | null;
  status: "Draft" | "Inactive" | "Active" | "Archived";
  version: number;
  approved_by: string | null;
  approved_at: string | null;
  effective_date: string | null;
  is_synthetic: boolean;
  /** Sprout can find it now, in the index this environment searches. */
  retrievable: boolean;
  availability: "answering" | "ready_to_activate" | "not_indexed" | "no_document" | "unreadable" | "archived";
  availability_note: string;
  index_ready: boolean;
  indexed_at: string | null;
  /** The newest upload, when it could not be read and so replaced nothing. */
  failed_upload: KnowledgeDocument | null;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  current_document: KnowledgeDocument | null;
  documents: KnowledgeDocument[];
  storage: string;
};

export type KnowledgeSourceInput = {
  title: string;
  type: string;
  scope_key: string;
  description: string;
  reference_label: string | null;
  effective_date: string | null;
};

export type KnowledgePassages = { source_id: string; version: number; filename: string | null; note: string | null; total: number; passages: { ordinal: number; heading: string | null; text: string }[] };
export type QaFixture = { name: string; filename: string; suggested_title: string; question: string; expects: string };

export type QuickPromptSetting = { id: string; label: string; prompt: string; active: boolean };
export type Topic = { key: string; label: string; allowed: boolean; keywords: string[]; retrieval_scopes: string[]; member_data_scopes: string[]; why: string | null };
export type ProhibitedRule = { key: string; label: string; action: "prohibit" | "escalate"; keywords: string[]; why: string | null };
export type Policy = { version: string; topics: Topic[]; prohibited: ProhibitedRule[]; member_data_scopes_enabled: string[]; escalation_categories: string[] };
export type Settings = {
  enabled: boolean;
  name: string;
  welcome: string;
  returning_welcome: string;
  safe_response: string;
  fallback: string;
  escalation_response: string;
  quick_prompts: QuickPromptSetting[];
  policy: Policy;
  member_data_scope_options: string[];
  retrieval_scope_options: Record<string, string>;
  options: Record<string, boolean>;
  option_labels: Record<string, string>;
  /** Rules that can be added to and never removed or relaxed. */
  fixed_rules: string[];
  updated_at: string;
  updated_by: string | null;
};
export type SettingsInput = Pick<Settings, "enabled" | "name" | "welcome" | "returning_welcome" | "safe_response" | "fallback" | "escalation_response" | "quick_prompts" | "policy" | "options">;

export type TraceRow = {
  trace_id: string;
  created_at: string;
  member_ref: string;
  session_ref: string;
  conversation_id: string | null;
  provider: string | null;
  model: string | null;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  policy_outcome: string;
  policy_category: string | null;
  safety_result: string;
  retrieval_count: number;
  top_retrieval_score: number | null;
  feedback: string | null;
  error_category: string | null;
  exporters: string;
  /** From a demo or test account; null on rows from before this was recorded. */
  is_synthetic: boolean | null;
};

export type Whose = "all" | "members" | "test";
export type AiMonitoring = {
  window_days: number;
  whose: Whose;
  counts: { members: number; test: number; not_recorded: number };
  failed: number;
  simulated: number;
  traces: number;
  answered: number;
  average_latency_ms: number | null;
  p95_latency_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  by_provider: Record<string, number>;
  by_outcome: Record<string, number>;
  by_error: Record<string, number>;
  feedback: Record<string, number>;
  telemetry: { exporters: string[]; capture_content: boolean; environment: string };
  langfuse_status: string;
  recent: TraceRow[];
};

export type RetrievalDiagnostics = {
  index: { sources_total: number; sources_retrievable: number; sources_by_status: Record<string, number>; documents_ingested: number; chunks_total: number; embedding_model: string; relevance_floor: number | null; not_searchable?: string[] };
  recent: TraceRow[];
  average_top_score: number | null;
  empty_retrievals: number;
  samples: { key: string; question: string }[];
};

export type DiagnosticHit = { source_id: string; document_id: string; chunk_id: string; title: string; source_version: number; scope_key: string; heading: string | null; score: number; excerpt: string; used: boolean; why_not: string | null };

export type SafetyAnalytics = {
  window_days: number;
  decisions_by_outcome: Record<string, number>;
  decisions_by_category: Record<string, number>;
  safety_results: Record<string, number>;
  escalations: ConversationSummary[];
  policy_version: string;
};

export type ProviderCheck = { key: string; label: string; status: "passed" | "failed" | "skipped"; category: string | null; explanation: string | null; latency_ms: number | null; simulated: boolean };
export type Readiness = {
  state: "simulated" | "not_set_up" | "untested" | "working" | "failing";
  says: string;
  partly_simulated: boolean;
  last: { at: string; by: string; passed: boolean; simulated: boolean; checks: ProviderCheck[] } | null;
  last_success_at: string | null;
};
export type PreviewChoice = { key: string; label: string; describes: string };
export type PreviewOptions = { personas: PreviewChoice[]; questions: PreviewChoice[]; typed_refused: boolean; simulated: boolean };
export type PreviewReply = {
  reply: string; outcome: string; policy_outcome: string; policy_category: string | null; matched_rule: string | null; problem: string | null;
  sources: { title: string; version: number; heading: string | null; score: number }[];
  actions: { type: string; target: string | null; label: string }[];
  given: string[]; provider: string | null; model: string | null; simulated: boolean; safety_result: string | null;
  latency_ms: number | null; input_tokens: number | null; output_tokens: number | null;
};

export type ProviderStatus = {
  environment: string;
  readiness: Readiness;
  auth_provider: Record<string, unknown>;
  email: Record<string, unknown>;
  llm: Record<string, unknown>;
  embeddings: Record<string, unknown>;
  object_store: Record<string, unknown>;
  telemetry: Record<string, unknown>;
  langfuse: Record<string, unknown>;
  database: Record<string, unknown>;
};

export type AuditEntry = { id: string; actor_name: string; action: string; entity_type: string; entity_id: string | null; details: Record<string, unknown>; created_at: string };
export type AuditPage = { rows: AuditEntry[]; total: number; page: number; page_size: number };

export const getOverview = () => apiJson<Overview>(`${BASE}/overview`);
export const listConversations = (filter: "needs_review" | "reviewed" | "unresolved" | "all", q = "") =>
  apiJson<ConversationSummary[]>(`${BASE}/conversations?filter=${filter}&q=${encodeURIComponent(q)}`);
export const getConversation = (id: string) => apiJson<ConversationDetail>(`${BASE}/conversations/${id}`);
/** `seen` is the last message that was on screen: what came after it has not been read. */
export const resolveConversation = (id: string, seen: string | null) => postJson<ConversationSummary>(`${BASE}/conversations/${id}/resolve`, { seen_message_id: seen });
export const reopenConversation = (id: string) => postJson<ConversationSummary>(`${BASE}/conversations/${id}/reopen`, {});
export const setConversationPriority = (id: string, priority: ConversationSummary["priority"]) =>
  postJson<ConversationSummary>(`${BASE}/conversations/${id}/priority`, { priority }, "PUT");
export const reviewConversation = (id: string, seen: string | null) => postJson<ConversationSummary>(`${BASE}/conversations/${id}/review`, { seen_message_id: seen });
export const listFeedback = (filter: "all" | "unreviewed" | "reviewed") => apiJson<FeedbackRow[]>(`${BASE}/feedback?filter=${filter}`);
export const reviewFeedback = (id: string) => postJson<FeedbackRow>(`${BASE}/feedback/${id}/review`, {});

export const getKnowledgeOptions = () => apiJson<{ types: string[]; scopes: Record<string, string>; statuses: string[] }>(`${BASE}/knowledge-sources/options`);
export const listKnowledgeSources = () => apiJson<KnowledgeSource[]>(`${BASE}/knowledge-sources`);
export const getKnowledgeSource = (id: string) => apiJson<KnowledgeSource>(`${BASE}/knowledge-sources/${id}`);
export const createKnowledgeSource = (input: KnowledgeSourceInput) => postJson<KnowledgeSource>(`${BASE}/knowledge-sources`, input);
export const updateKnowledgeSource = (id: string, input: KnowledgeSourceInput) => postJson<KnowledgeSource>(`${BASE}/knowledge-sources/${id}`, input, "PUT");
export const transitionKnowledgeSource = (id: string, action: "activate" | "deactivate" | "archive" | "restore") =>
  postJson<KnowledgeSource>(`${BASE}/knowledge-sources/${id}/${action}`, {});
export const getKnowledgePassages = (id: string) => apiJson<KnowledgePassages>(`${BASE}/knowledge-sources/${id}/passages`);
export const indexKnowledgeSource = (id: string) => postJson<KnowledgeSource>(`${BASE}/knowledge-sources/${id}/index`, {});
export const testKnowledgeSource = (id: string, query: string) => postJson<DiagnosticHit[]>(`${BASE}/knowledge-sources/${id}/test`, { query });
/** Only offered by a local test stack; elsewhere there are none. */
export const listQaFixtures = () => apiJson<QaFixture[]>("/api/v1/admin/qa/knowledge-fixtures").catch(() => [] as QaFixture[]);
export const qaFixtureUrl = (name: string) => apiPath(`/api/v1/admin/qa/knowledge-fixtures/${name}`);
export async function attachKnowledgeDocument(id: string, file: File): Promise<KnowledgeSource> {
  const body = new FormData();
  body.append("file", file);
  // Through apiJson: the CSRF token, a 401 told to the session, the upload
  // time limit (a FormData body) and the same readable refusals as every call.
  return apiJson<KnowledgeSource>(`${BASE}/knowledge-sources/${id}/document`, { method: "POST", body });
}

export const getSettings = () => apiJson<Settings>(`${BASE}/settings`);
export const saveSettings = (input: SettingsInput) => postJson<Settings>(`${BASE}/settings`, input, "PUT");

export const getAiMonitoring = (days = 30, whose: Whose = "all") => apiJson<AiMonitoring>(`${BASE}/advanced/ai-monitoring?days=${days}&whose=${whose}`);

/* How long Sprout's trace records are kept (owner, 24 Dec 2026). Older ones are
   deleted by the maintenance job; the console chooses the period, never deletes. */
export const TRACE_RETENTION_DAYS = [30, 90, 180, 365] as const;
export type TraceRetentionDays = (typeof TRACE_RETENTION_DAYS)[number];
export const TRACE_RETENTION_LABELS: Record<TraceRetentionDays, string> = { 30: "1 month", 90: "3 months", 180: "6 months", 365: "1 year" };
export const getTraceRetention = () => apiJson<{ days: number }>(`${BASE}/advanced/ai-monitoring/retention`);
export const setTraceRetention = (days: TraceRetentionDays) => postJson<{ days: number }>(`${BASE}/advanced/ai-monitoring/retention`, { days }, "PUT");

/* How long Sprout conversations are kept (owner, 24 Dec 2026). The default is
   until the member's account is deleted; conversations linked to a safety
   hand-over are always kept, whatever is chosen. */
export const CONVERSATION_RETENTION = ["until_account_deleted", 30, 90, 180, 365] as const;
export type ConversationRetention = (typeof CONVERSATION_RETENTION)[number];
export const CONVERSATION_RETENTION_LABELS: Record<ConversationRetention, string> = {
  until_account_deleted: "Until the member's account is deleted", 30: "1 month", 90: "3 months", 180: "6 months", 365: "1 year",
};
// The API calls the choice `keep` (admin/advanced_routes.py).
export const getConversationRetention = async (): Promise<{ retention: ConversationRetention }> =>
  ({ retention: (await apiJson<{ keep: ConversationRetention }>(`${BASE}/advanced/conversation-retention`)).keep });
export const setConversationRetention = async (retention: ConversationRetention): Promise<{ retention: ConversationRetention }> =>
  ({ retention: (await postJson<{ keep: ConversationRetention }>(`${BASE}/advanced/conversation-retention`, { keep: retention }, "PUT")).keep });
export const getRetrievalDiagnostics = () => apiJson<RetrievalDiagnostics>(`${BASE}/advanced/retrieval-diagnostics`);
export const runDiagnosticQuery = (query: string, scopes: string[]) => postJson<DiagnosticHit[]>(`${BASE}/advanced/retrieval-diagnostics/query`, { query, scopes, limit: 5 }, "POST", SLOW_TIMEOUT_MS);
export const runSampleQuery = (sample: string) => postJson<DiagnosticHit[]>(`${BASE}/advanced/retrieval-diagnostics/query`, { sample, limit: 5 }, "POST", SLOW_TIMEOUT_MS);
export const getSafetyAnalytics = (days = 30) => apiJson<SafetyAnalytics>(`${BASE}/advanced/safety-analytics?days=${days}`);
export const getProviderStatus = () => apiJson<ProviderStatus>(`${BASE}/advanced/provider-status`);
export const testProviders = () => postJson<Readiness>(`${BASE}/advanced/provider-status/test`, {});
export const getPreviewOptions = () => apiJson<PreviewOptions>(`${BASE}/advanced/preview`);
export const runPreview = (input: { persona: string; question?: string; typed?: string }) => postJson<PreviewReply>(`${BASE}/advanced/preview`, input);
export type AuditArea = "all" | "companion" | "members" | "content" | "requests" | "settings" | "administrators";
export const getAudit = (page = 1, limit = 100, area: AuditArea = "all") =>
  apiJson<AuditPage>(`${BASE}/advanced/audit?page=${page}&limit=${limit}&area=${area}`);

/* ---- Guided Experiences (Companion → Settings → Guided Experiences) -------- */
export type GuidedFlowVersion = {
  id: string; key: string; title: string; version: number; status: "Draft" | "Active" | "Archived"; source: string | null;
  content_meta: Record<string, unknown>; node_count: number; created_at: string; updated_at: string; published_at: string | null;
  published_by: string | null; sessions_total: number; sessions_in_progress: number; sessions_completed: number;
};
export type GuidedFlowGroup = { key: string; title: string; active_version: number | null; versions: GuidedFlowVersion[] };
export type GuidedFlowEdge = { from_node: string; via: string | null; to_node: string };
export type GuidedFlowDefinition = {
  key: string; title: string; version: number; start: string; description?: string;
  sections?: { key: string; title: string; start: string; kind: string }[];
  content_meta?: Record<string, unknown>;
  nodes: Record<string, {
    type: string; section?: string; text: string; source_ref?: string; copy_origin?: string; next?: string; pause?: boolean; task?: string; note?: string;
    choices?: { key: string; label: string; next: string }[]; check?: { state: string; if_true: string; if_false: string }; action?: { type: string; target?: string };
  }>;
};
export type GuidedFlowDetail = { flow: GuidedFlowVersion; definition: GuidedFlowDefinition; edges: GuidedFlowEdge[]; validation: string };

export const listGuidedFlows = () => apiJson<GuidedFlowGroup[]>(`${BASE}/guided-flows`);
export const getGuidedFlow = (id: string) => apiJson<GuidedFlowDetail>(`${BASE}/guided-flows/${id}`);
export const activateGuidedFlow = (id: string) => postJson<GuidedFlowVersion>(`${BASE}/guided-flows/${id}/activate`, {});
export const deactivateGuidedFlow = (id: string) => postJson<GuidedFlowVersion>(`${BASE}/guided-flows/${id}/deactivate`, {});
