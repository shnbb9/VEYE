from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.companion.schemas import MessageOut, SuggestedActionOut


# ---- overview ----------------------------------------------------------------------------------
class OverviewOut(BaseModel):
    conversations_total: int
    conversations_needing_review: int
    feedback_total: int
    feedback_unreviewed: int
    knowledge_sources_active: int
    knowledge_sources_total: int
    traces_last_7_days: int
    escalations_last_7_days: int
    llm_provider: str
    llm_model: str | None
    langfuse_status: str


# ---- conversations ---------------------------------------------------------------------------------
class ConversationSummaryOut(BaseModel):
    id: UUID
    member_name: str
    member_email: str
    started_at: datetime
    last_message_at: datetime
    message_count: int
    flagged: bool
    flag_reason: str | None
    reviewed_at: datetime | None
    reviewed_by: str | None
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    priority: str | None = None
    first_message: str
    feedback_rating: str | None
    outcomes: list[str]


class PolicyDecisionOut(BaseModel):
    id: UUID
    outcome: str
    category: str | None
    matched_rule: str | None
    retrieval_scopes: list[str]
    member_data_scopes: list[str]
    reason: str
    policy_version: str
    created_at: datetime


class AdminMessageOut(MessageOut):
    provider: str | None = None
    model: str | None = None
    latency_ms: int | None = None
    safety_result: str | None = None
    context_scopes: list[str] = []
    trace_id: str | None = None
    policy_decision: PolicyDecisionOut | None = None
    # Written from health information the member does not share with the team:
    # `content` is a notice, not the reply.
    withheld: bool = False


class MemberContextCardOut(BaseModel):
    name: str
    email: str
    member_since: datetime
    health_number: str
    email_verified: bool
    is_synthetic: bool


class ConversationDetailOut(BaseModel):
    summary: ConversationSummaryOut
    member: MemberContextCardOut
    messages: list[AdminMessageOut]


class ConversationPriorityIn(BaseModel):
    """null takes the label off again."""
    priority: Literal["high", "medium", "low"] | None


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=500)
    # The last message that was on screen: what came after it has not been read.
    seen_message_id: UUID | None = None


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seen_message_id: UUID | None = None


# ---- feedback ---------------------------------------------------------------------------------------
class FeedbackRowOut(BaseModel):
    id: UUID
    conversation_id: UUID
    message_id: UUID
    member_name: str
    rating: str
    reason: str | None
    comment: str | None
    submitted_at: datetime
    reviewed_at: datetime | None
    reviewed_by: str | None
    reply_excerpt: str
    reply_withheld: bool = False


# ---- knowledge sources --------------------------------------------------------------------------------
class DocumentOut(BaseModel):
    id: UUID
    source_version: int
    filename: str
    content_type: str
    byte_size: int
    sha256: str
    is_current: bool
    ingestion_status: str
    ingestion_error: str | None
    extraction_note: str | None = None
    # Part of it was not read, or it holds something to look at before approving it.
    needs_checking: bool = False
    chunk_count: int
    ingested_at: datetime | None
    created_at: datetime


class KnowledgeSourceOut(BaseModel):
    id: UUID
    title: str
    type: str
    scope_key: str
    scope_label: str
    description: str
    reference_label: str | None
    status: str
    version: int
    approved_by: str | None
    approved_at: datetime | None
    effective_date: date | None
    is_synthetic: bool
    # Sprout can find it now, in the index this deployment searches.
    retrievable: bool
    availability: str
    availability_note: str
    index_ready: bool
    indexed_at: datetime | None
    # The newest upload, when it could not be read and so replaced nothing.
    failed_upload: DocumentOut | None = None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    current_document: DocumentOut | None
    documents: list[DocumentOut] = []
    storage: str


class PassageOut(BaseModel):
    ordinal: int
    heading: str | None
    text: str


class PassagesOut(BaseModel):
    source_id: UUID
    version: int
    filename: str | None
    note: str | None
    total: int
    passages: list[PassageOut]


class SourceTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=300)


class KnowledgeSourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    type: str
    scope_key: str
    description: str = Field(default="", max_length=2000)
    reference_label: str | None = Field(default=None, max_length=240)
    effective_date: date | None = None


class KnowledgeOptionsOut(BaseModel):
    types: list[str]
    scopes: dict[str, str]
    statuses: list[str]


# ---- settings ----------------------------------------------------------------------------------------------
class QuickPromptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=24)
    label: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=1, max_length=240)
    active: bool = True


class TopicIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    label: str = Field(min_length=1, max_length=120)
    allowed: bool = True
    keywords: list[str] = Field(default_factory=list, max_length=80)
    retrieval_scopes: list[str] = Field(default_factory=list)
    member_data_scopes: list[str] = Field(default_factory=list)
    why: str | None = Field(default=None, max_length=240)


class ProhibitedRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    label: str = Field(min_length=1, max_length=120)
    action: str = Field(pattern="^(prohibit|escalate)$")
    keywords: list[str] = Field(default_factory=list, max_length=80)
    why: str | None = Field(default=None, max_length=240)


class PolicyOut(BaseModel):
    version: str
    topics: list[TopicIn]
    prohibited: list[ProhibitedRuleIn]
    member_data_scopes_enabled: list[str]
    escalation_categories: list[str]


class SettingsOut(BaseModel):
    enabled: bool
    name: str
    welcome: str
    returning_welcome: str
    safe_response: str
    fallback: str
    escalation_response: str
    quick_prompts: list[QuickPromptIn]
    policy: PolicyOut
    member_data_scope_options: list[str]
    retrieval_scope_options: dict[str, str]
    options: dict[str, bool]
    option_labels: dict[str, str]
    # Rules whose words may be added to and which cannot be removed or relaxed.
    fixed_rules: list[str]
    updated_at: datetime
    updated_by: str | None


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    name: str = Field(min_length=1, max_length=48)
    welcome: str = Field(min_length=1, max_length=1000)
    returning_welcome: str = Field(min_length=1, max_length=1000)
    safe_response: str = Field(min_length=1, max_length=1000)
    fallback: str = Field(min_length=1, max_length=1000)
    escalation_response: str = Field(min_length=1, max_length=1000)
    quick_prompts: list[QuickPromptIn] = Field(max_length=12)
    policy: PolicyOut
    # Left out: as they were. A console from before the switches saves without them.
    options: dict[str, bool] | None = None


# ---- advanced ---------------------------------------------------------------------------------------------------
class TraceRowOut(BaseModel):
    trace_id: str
    created_at: datetime
    member_ref: str
    session_ref: str
    conversation_id: UUID | None
    provider: str | None
    model: str | None
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None
    policy_outcome: str
    policy_category: str | None
    safety_result: str
    retrieval_count: int
    top_retrieval_score: float | None
    feedback: str | None
    error_category: str | None
    exporters: str
    is_synthetic: bool | None = None


class AiMonitoringOut(BaseModel):
    window_days: int
    # Whose turns these figures are of: all, members, or demo and test accounts.
    whose: str
    counts: dict[str, int]
    traces: int
    answered: int
    # Meant to be answered, and not.
    failed: int
    # Written by the built-in stand-in, not by an AI model.
    simulated: int
    average_latency_ms: int | None
    p95_latency_ms: int | None
    input_tokens: int
    output_tokens: int
    by_provider: dict[str, int]
    by_outcome: dict[str, int]
    by_error: dict[str, int]
    feedback: dict[str, int]
    telemetry: dict
    langfuse_status: str
    recent: list[TraceRowOut]


class SampleQuestionOut(BaseModel):
    key: str
    question: str


class RetrievalDiagnosticsOut(BaseModel):
    index: dict
    recent: list[TraceRowOut]
    average_top_score: float | None
    empty_retrievals: int
    samples: list[SampleQuestionOut] = []


class QaFixtureOut(BaseModel):
    name: str
    filename: str
    suggested_title: str
    # What only this document answers, and what the answer has to hold.
    question: str
    expects: str


class DiagnosticQueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=300)
    scopes: list[str] = Field(default_factory=list)
    limit: int = Field(default=4, ge=1, le=10)
    # One of the server's own questions instead (see SampleQuestionOut): its
    # words are known to be nobody's, so an outside provider may be asked.
    sample: str | None = Field(default=None, max_length=40)


class DiagnosticHitOut(BaseModel):
    source_id: str
    document_id: str
    chunk_id: str
    title: str
    source_version: int
    scope_key: str
    heading: str | None
    score: float
    excerpt: str
    # Would Sprout be given it, or was it too far off, or said already?
    used: bool = True
    why_not: str | None = None


class SafetyAnalyticsOut(BaseModel):
    window_days: int
    decisions_by_outcome: dict[str, int]
    decisions_by_category: dict[str, int]
    safety_results: dict[str, int]
    escalations: list[ConversationSummaryOut]
    policy_version: str


class ProviderCheckOut(BaseModel):
    key: str
    label: str
    status: str
    category: str | None = None
    explanation: str | None = None
    latency_ms: int | None = None
    simulated: bool = False


class ProviderTestOut(BaseModel):
    at: datetime
    by: str
    passed: bool
    simulated: bool
    checks: list[ProviderCheckOut]


class ReadinessOut(BaseModel):
    state: str
    says: str
    partly_simulated: bool
    last: ProviderTestOut | None
    last_success_at: datetime | None


class PreviewChoiceOut(BaseModel):
    key: str
    label: str
    describes: str = ""


class PreviewOptionsOut(BaseModel):
    personas: list[PreviewChoiceOut]
    questions: list[PreviewChoiceOut]
    # The provider here is outside VEYE and not cleared: typed words are refused.
    typed_refused: bool
    simulated: bool


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    persona: str = Field(max_length=40)
    question: str | None = Field(default=None, max_length=40)
    typed: str | None = Field(default=None, max_length=500)


class PreviewSourceOut(BaseModel):
    title: str
    version: int
    heading: str | None
    score: float


class PreviewOut(BaseModel):
    reply: str
    outcome: str
    policy_outcome: str
    policy_category: str | None
    matched_rule: str | None
    problem: str | None
    sources: list[PreviewSourceOut]
    actions: list[SuggestedActionOut]
    given: list[str]
    provider: str | None
    model: str | None
    simulated: bool
    safety_result: str | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None


class ProviderStatusOut(BaseModel):
    environment: str
    readiness: ReadinessOut
    auth_provider: dict
    email: dict
    llm: dict
    embeddings: dict
    object_store: dict
    telemetry: dict
    langfuse: dict
    database: dict


class AuditEntryOut(BaseModel):
    id: UUID
    actor_name: str
    action: str
    entity_type: str
    entity_id: str | None
    details: dict
    created_at: datetime


class AuditPage(BaseModel):
    """The audit log is read a window at a time, and says so.

    The console used to take the most recent hundred entries and render them
    with nothing to say a hundred was a limit, so an administrator looking for
    an older action saw a complete-looking list that did not contain it. The
    total travels with the rows for exactly that reason.
    """

    rows: list[AuditEntryOut]
    total: int
    page: int
    page_size: int
