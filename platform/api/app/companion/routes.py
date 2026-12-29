from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, selectinload

from app.auth.dependencies import get_notification_service
from app.auth.principal import CurrentPrincipal, require_member
from app.companion.models import CompanionConversation, CompanionMessage
from app.companion.schemas import (
    AskRequest,
    AskResponse,
    CompanionSessionOut,
    ConversationOut,
    FeedbackOut,
    FeedbackRequest,
    MessageOut,
    MessagePageOut,
    PlanOut,
    PlanRequest,
    PlanSavedOut,
    QuickPromptOut,
    SourceOut,
    SuggestedActionOut,
    WebSourceOut,
)
from datetime import datetime

from pydantic import BaseModel

from app.core.idempotency import Idempotency, Replay, key_in_use
from app.core.rate_limit import RateLimiter, client_address
from app.companion import planner
from app.companion.personal_tip import PersonalTipService
from app.companion.service import CompanionError, CompanionReply, CompanionService, level_read, unverified_error
from app.core.errors import CodedHTTPException
from app.core.runtime import Runtime, get_runtime
from app.db.session import SessionLocal, get_db
from app.meal_plans.routes import DayIn, PlanMeal, add_day
from app.notifications.service import NotificationService

router = APIRouter(prefix="/api/v1/companion", tags=["companion"])


def get_companion_service(
    db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime),
    notifications: NotificationService = Depends(get_notification_service),
) -> CompanionService:
    return CompanionService(db, runtime, notifications)


def message_out(message: CompanionMessage, *, show_sources: bool = True) -> MessageOut:
    return MessageOut(
        id=message.id, role=message.role, content=message.content, outcome=message.outcome,
        sources=[SourceOut(source_id=str(s.source_id), document_id=str(s.document_id), chunk_id=str(s.chunk_id),
                           source_version=s.source_version, score=round(s.score, 4), title=s.source_title) for s in message.sources] if show_sources else [],
        actions=[SuggestedActionOut(**action) for action in message.suggested_actions or []],
        web_sources=[WebSourceOut(**site) for site in message.web_sources or []],
        feedback=FeedbackOut(rating=message.feedback.rating, reason=message.feedback.reason, comment=message.feedback.comment,
                             submitted_at=message.feedback.submitted_at) if message.feedback else None,
        created_at=message.created_at,
    )


PAGE_SIZE = 50


def message_page(db: Session, conversation_id: UUID, *, before: CompanionMessage | None = None,
                 limit: int = PAGE_SIZE) -> tuple[list[CompanionMessage], bool]:
    """Up to `limit` messages before `before` (the newest when None), oldest
    first, and whether there are earlier ones. Sources and feedback come in two
    more queries, not two per message. A conversation has no length limit, so
    it is never loaded whole."""
    query = (db.query(CompanionMessage)
             .options(selectinload(CompanionMessage.sources), selectinload(CompanionMessage.feedback))
             .populate_existing()
             .filter(CompanionMessage.conversation_id == conversation_id))
    if before is not None:
        query = query.filter(or_(CompanionMessage.created_at < before.created_at,
                                 and_(CompanionMessage.created_at == before.created_at, CompanionMessage.id < before.id)))
    rows = query.order_by(CompanionMessage.created_at.desc(), CompanionMessage.id.desc()).limit(limit + 1).all()
    return list(reversed(rows[:limit])), len(rows) > limit


def loaded_for_display(db: Session, conversation_id: UUID) -> tuple[CompanionConversation, list[CompanionMessage], bool]:
    """The conversation as it now stands, with its newest messages."""
    conversation = db.query(CompanionConversation).populate_existing().filter(CompanionConversation.id == conversation_id).one()
    messages, earlier = message_page(db, conversation_id)
    return conversation, messages, earlier


def plan_out(plan: dict | None) -> PlanOut | None:
    return PlanOut(**plan) if plan is not None else None


def conversation_out(loaded: tuple[CompanionConversation, list[CompanionMessage], bool], *, show_sources: bool = True) -> ConversationOut:
    conversation, messages, earlier = loaded
    return ConversationOut(id=conversation.id, started_at=conversation.started_at, message_count=conversation.message_count,
                           flagged=conversation.flagged, messages=[message_out(m, show_sources=show_sources) for m in messages], has_earlier=earlier,
                           plan=plan_out(planner.shown(conversation.plan)))


def _raise(exc: CompanionError):
    if exc.code:
        raise CodedHTTPException(exc.status_code, exc.detail, exc.code) from exc
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/session", response_model=CompanionSessionOut)
def session(principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
            service: CompanionService = Depends(get_companion_service)) -> CompanionSessionOut:
    conversation = service.open_conversation(principal)
    returning = conversation.message_count > 0 or service.has_previous_conversations(principal)
    settings = service.settings
    db.commit()
    loaded = loaded_for_display(db, conversation.id)
    return CompanionSessionOut(
        enabled=settings.enabled, name=settings.name,
        welcome=settings.returning_welcome if returning else settings.welcome,
        quick_prompts=[QuickPromptOut(id=p["id"], label=p["label"], prompt=p["prompt"]) for p in settings.quick_prompts if p.get("active", True)],
        conversation=conversation_out(loaded, show_sources=service.options["show_sources"]),
        provider=service.llm.name, model=getattr(service.llm, "model", None),
        email_verified=principal.email_verified,
    )


def admit(db: Session, request: Request, principal: CurrentPrincipal, service: CompanionService, message: str) -> None:
    """May this message be taken? Decided before the service is asked, so a
    refused one costs no retrieval, no prompt assembly and no model call. Keyed
    on the member rather than the conversation: a new conversation is not a new
    allowance.

    Somebody who may not be safe is answered however many messages they have
    sent: from fixed words, so it costs no model call. Past a much wider limit
    the refusal itself carries the words."""
    limiter = RateLimiter(db)
    subject, address = str(principal.member_id or principal.user_id), client_address(request)
    if limiter.check("companion_message", subject=subject, address=address) is not None:
        assessment = service.assess(principal, " ".join(message.split()))
        if assessment.urgent:
            refusal = limiter.check("companion_safety", subject=subject)
            if refusal is not None:
                raise HTTPException(status_code=429, detail=service.words_for(assessment),
                                    headers={"Retry-After": str(refusal.retry_after)})
            limiter.record("companion_safety", subject=subject)
            return
    limiter.enforce("companion_message", subject=subject, address=address)


def deliver(outbox_ids: list[UUID]) -> None:
    """After the member has their answer. Anything not sent here is picked up
    by the scheduled delivery."""
    with SessionLocal() as db:
        service = NotificationService(db, get_runtime().email)
        for outbox_id in outbox_ids:
            service.dispatch(outbox_id)


def ask_response(reply: CompanionReply) -> AskResponse:
    return AskResponse(
        conversation_id=reply.conversation_id, member_message_id=reply.member_message_id, reply_message_id=reply.reply_message_id,
        reply=reply.reply, outcome=reply.outcome, policy_outcome=reply.policy_outcome, policy_category=reply.policy_category,
        sources=[SourceOut(**s) for s in reply.sources] if reply.show_sources else [], actions=[SuggestedActionOut(**a) for a in reply.actions], web_sources=[WebSourceOut(**site) for site in reply.web_sources], context_scopes=reply.context_scopes, provider=reply.provider,
        model=reply.model, safety_result=reply.safety_result, trace_id=reply.trace_id, personalized=reply.personalized,
        health_context=reply.health_context, safety_level=reply.safety_level, plan=plan_out(reply.plan),
    )


@router.post("/messages", response_model=AskResponse, status_code=201)
def ask(payload: AskRequest, request: Request, background: BackgroundTasks,
        principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
        service: CompanionService = Depends(get_companion_service)) -> AskResponse:
    admit(db, request, principal, service, payload.message)
    subject = str(principal.member_id or principal.user_id)

    idempotency = Idempotency(db)
    try:
        # Claimed before the model is reached, so a retried send pays once.
        idempotency.claim("companion_message", payload.idempotency_key, subject=subject)
    except Replay as replay:
        db.commit()
        return _answered_earlier(db, principal, service, replay.entity_id, payload.message)
    db.commit()

    try:
        reply = service.ask(principal, payload.message, conversation_id=payload.conversation_id)
    except Exception as exc:
        db.rollback()
        # The claim was committed before the work; a failed attempt gives it
        # back, or every retry with this key would be refused for two days.
        try:
            idempotency.release("companion_message", payload.idempotency_key)
            db.commit()
        except Exception:  # pragma: no cover - the original error is the one to report
            db.rollback()
        if isinstance(exc, CompanionError):
            _raise(exc)
        raise
    idempotency.complete("companion_message", payload.idempotency_key, str(reply.reply_message_id))
    db.commit()
    if reply.outbox_ids:
        background.add_task(deliver, reply.outbox_ids)
    return ask_response(reply)


@router.post("/messages/{message_id}/feedback", response_model=FeedbackOut)
def feedback(message_id: UUID, payload: FeedbackRequest, principal: CurrentPrincipal = Depends(require_member),
             db: Session = Depends(get_db), service: CompanionService = Depends(get_companion_service)) -> FeedbackOut:
    try:
        row = service.submit_feedback(principal, message_id, rating=payload.rating, reason=payload.reason, comment=payload.comment)
    except CompanionError as exc:
        db.rollback()
        _raise(exc)
    db.commit()
    return FeedbackOut(rating=row.rating, reason=row.reason, comment=row.comment, submitted_at=row.submitted_at)


@router.get("/conversations/{conversation_id}/messages", response_model=MessagePageOut)
def earlier_messages(conversation_id: UUID, before: UUID = Query(..., description="the id of the oldest message already shown"),
                     limit: int = Query(default=PAGE_SIZE, ge=1, le=PAGE_SIZE),
                     principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
                     service: CompanionService = Depends(get_companion_service)) -> MessagePageOut:
    """The messages before one already shown, in the member's own
    conversation only (another member's, or a message from another
    conversation, is "not found")."""
    try:
        conversation = service.conversation_for_member(principal, conversation_id)
    except CompanionError as exc:
        _raise(exc)
    cursor = db.get(CompanionMessage, before)
    if cursor is None or cursor.conversation_id != conversation.id:
        raise HTTPException(status_code=404, detail="Message not found.")
    messages, earlier = message_page(db, conversation.id, before=cursor, limit=limit)
    return MessagePageOut(messages=[message_out(m, show_sources=service.options["show_sources"]) for m in messages], has_earlier=earlier)


@router.post("/conversations/clear", response_model=ConversationOut)
def clear(principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
          service: CompanionService = Depends(get_companion_service)) -> ConversationOut:
    conversation = service.clear_conversation(principal)
    db.commit()
    return conversation_out(loaded_for_display(db, conversation.id), show_sources=service.options["show_sources"])


@router.post("/plan/save", response_model=PlanSavedOut, status_code=201)
def save_plan(payload: PlanRequest, principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
              service: CompanionService = Depends(get_companion_service)) -> PlanSavedOut:
    """The day Sprout and the member put together becomes one of their days in
    Meal Planning, because they pressed Save. Sprout itself saves nothing."""
    assert principal.member_id is not None
    try:
        conversation, plan = service.day_to_save(principal, payload.conversation_id)
    except CompanionError as exc:
        db.rollback()
        _raise(exc)
    row = add_day(db, principal.member_id, DayIn(name=planner.DAY_NAME, mode="ai", meals=[PlanMeal(**meal) for meal in planner.as_meals(plan)]))
    conversation.plan = None
    db.commit()
    return PlanSavedOut(day_id=row.id, name=row.name)


@router.post("/plan/stop", status_code=204)
def stop_plan(payload: PlanRequest, principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
              service: CompanionService = Depends(get_companion_service)) -> None:
    try:
        service.conversation_for_member(principal, payload.conversation_id).plan = None
    except CompanionError as exc:
        db.rollback()
        _raise(exc)
    db.commit()


class PersonalTipOut(BaseModel):
    """The dashboard's Personal tip. `generated` is false when this is the
    honest fallback rather than something Sprout wrote, so the screen can say
    which it is instead of passing a placeholder off as personalisation."""

    text: str
    generated: bool
    generated_at: datetime | None
    source: str
    tip_version: str


@router.get("/personal-tip", response_model=PersonalTipOut)
def personal_tip(principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db),
                 runtime: Runtime = Depends(get_runtime)) -> PersonalTipOut:
    """Cached per member and regenerated only when their own summaries move or
    the tip gets old — a dashboard refresh never costs a model call."""
    if not principal.email_verified:
        _raise(unverified_error())
    # A cached tip is free, so the limit is only spent when one would be
    # written: this guards the regeneration path, not the read.
    tip = PersonalTipService(db, runtime.llm, limiter=RateLimiter(db),
                             subject=str(principal.member_id or principal.user_id)).get(principal)
    db.commit()
    return PersonalTipOut(text=tip.text, generated=tip.generated, generated_at=tip.generated_at,
                          source=tip.source, tip_version=tip.context_version)


def _answered_earlier(db: Session, principal: CurrentPrincipal, service: CompanionService, reply_message_id: str,
                      message_text: str) -> AskResponse:
    """The answer the first attempt produced, read back rather than stored.

    Only the message id is kept against the idempotency key, so a member's
    words are not copied into a second table; the reply is re-read from the
    conversation it belongs to, scoped to this member so one person replaying
    another's key cannot be handed their answer."""
    message = (db.query(CompanionMessage)
               .join(CompanionConversation, CompanionConversation.id == CompanionMessage.conversation_id)
               .filter(CompanionMessage.id == UUID(reply_message_id),
                       CompanionConversation.member_id == principal.member_id)
               .one_or_none())
    if message is None:
        raise HTTPException(status_code=404, detail="That earlier answer is no longer available.")
    # The words it answered, found by the decision both turns carry. Other words
    # under the same key are another question, not a repeat of this one.
    asked = (db.query(CompanionMessage)
             .filter(CompanionMessage.conversation_id == message.conversation_id, CompanionMessage.role == "member",
                     CompanionMessage.policy_decision_id == message.policy_decision_id)
             .first()) if message.policy_decision_id else None
    if asked is None:
        raise HTTPException(status_code=404, detail="That earlier answer is no longer available.")
    if asked.content != " ".join(message_text.split()):
        raise key_in_use()
    decision = message.policy_decision
    return AskResponse(
        conversation_id=message.conversation_id, member_message_id=asked.id, reply_message_id=message.id,
        reply=message.content, outcome=message.outcome or "answered",
        policy_outcome=decision.outcome, policy_category=decision.category,
        sources=[SourceOut(source_id=str(s.source_id), document_id=str(s.document_id), chunk_id=str(s.chunk_id), source_version=s.source_version,
                           score=round(s.score, 4), title=s.source_title) for s in message.sources] if service.options["show_sources"] else [], actions=[SuggestedActionOut(**a) for a in message.suggested_actions or []], web_sources=[WebSourceOut(**site) for site in message.web_sources or []], context_scopes=list(message.context_scopes or []),
        provider=message.provider, model=message.model,
        safety_result=message.safety_result, trace_id=message.trace_id, personalized=bool(message.personal),
        health_context="used" if message.personal else "none", safety_level=level_read(decision), plan=plan_out(planner.shown(message.conversation.plan)),
    )
