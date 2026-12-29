from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SourceOut(BaseModel):
    source_id: str
    document_id: str
    chunk_id: str
    source_version: int
    score: float
    title: str


class FeedbackOut(BaseModel):
    rating: str
    reason: str | None = None
    comment: str | None = None
    submitted_at: datetime


class SuggestedActionOut(BaseModel):
    """A button. `type` and `target` are the application's own names for its
    screens; the browser maps them to a route and ignores one it does not know."""
    type: str
    target: str | None = None
    label: str


class WebSourceOut(BaseModel):
    """A site that a web search returned. The link is Google's."""
    title: str
    url: str


class MessageOut(BaseModel):
    id: UUID
    role: str
    content: str
    outcome: str | None
    sources: list[SourceOut] = []
    feedback: FeedbackOut | None = None
    actions: list[SuggestedActionOut] = []
    web_sources: list[WebSourceOut] = []
    created_at: datetime


class PlannedMealOut(BaseModel):
    kind: str
    time: str
    foods: str


class PlanOut(BaseModel):
    """The day of meals being put together in the conversation."""
    wake: str
    bed: str
    complete: bool
    can_save: bool
    meals: list[PlannedMealOut]


class PlanSavedOut(BaseModel):
    day_id: UUID
    name: str


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: UUID


class ConversationOut(BaseModel):
    id: UUID
    started_at: datetime
    message_count: int
    flagged: bool
    # The newest PAGE_SIZE messages, oldest first; `has_earlier` says there
    # are more before them (GET .../conversations/{id}/messages?before=).
    messages: list[MessageOut]
    has_earlier: bool = False
    plan: PlanOut | None = None


class MessagePageOut(BaseModel):
    messages: list[MessageOut]
    has_earlier: bool


class QuickPromptOut(BaseModel):
    id: str
    label: str
    prompt: str


class CompanionSessionOut(BaseModel):
    enabled: bool
    name: str
    welcome: str
    quick_prompts: list[QuickPromptOut]
    conversation: ConversationOut
    provider: str
    model: str | None
    # False: Sprout answers only from fixed words until the address is proved,
    # so the screen can say so before anybody types.
    email_verified: bool = True


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=500)
    conversation_id: UUID | None = None
    # A retried send must not pay for a second model call or put the member's
    # own message in the conversation twice.
    idempotency_key: str | None = Field(default=None, max_length=128)


class AskResponse(BaseModel):
    conversation_id: UUID
    member_message_id: UUID
    reply_message_id: UUID
    reply: str
    outcome: str
    policy_outcome: str
    policy_category: str | None
    sources: list[SourceOut]
    context_scopes: list[str]
    provider: str | None
    model: str | None
    safety_result: str | None
    trace_id: str | None
    personalized: bool
    # What happened to the member's health information: used, off (their
    # Sprout choice), restricted (on, but not in this environment) or none.
    health_context: str = "none"
    actions: list[SuggestedActionOut] = []
    web_sources: list[WebSourceOut] = []
    plan: PlanOut | None = None
    # How worried the fixed rules were about this message, if at all.
    safety_level: str | None = None


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: str = Field(pattern="^(helpful|not_helpful)$")
    reason: str | None = Field(default=None, max_length=48)
    comment: str | None = Field(default=None, max_length=1000)
