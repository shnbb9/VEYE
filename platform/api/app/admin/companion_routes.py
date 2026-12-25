"""Admin Companion: overview, conversations (review), feedback and settings."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.admin.audit import record_audit
from app.admin.schemas import (
    AdminMessageOut,
    ConversationPriorityIn,
    ConversationDetailOut,
    ConversationSummaryOut,
    FeedbackRowOut,
    MemberContextCardOut,
    OverviewOut,
    PolicyDecisionOut,
    ResolveRequest,
    ReviewRequest,
    SettingsIn,
    SettingsOut,
)
from app.assessments.repository import health_number_history
from app.auth.models import UserAccount
from app.auth.principal import CurrentPrincipal, require_admin
from app.companion.models import CompanionConversation, CompanionFeedback, CompanionMessage, CompanionPolicyDecision
from app.companion.policy import MEMBER_DATA_SCOPES, OUTCOME_ESCALATE, POLICY_VERSION, default_policy
from app.companion.routes import message_out
from app.companion.settings import OPTIONS, get_or_create_settings, options_of
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.health_permission.service import HealthPermissionService
from app.knowledge.models import SCOPES
from app.knowledge.service import KnowledgeService
from app.members.models import Member
from app.observability.models import AiTraceEvent

router = APIRouter(prefix="/api/v1/admin/companion", tags=["admin-companion"], dependencies=[Depends(require_admin)])

# A reply Sprout wrote from the member's health information says what is in
# it, so it is shown only while the member shares with the team. Whether
# Sprout may use that information is their other choice and opens nothing here.
WITHHELD_REPLY = "Hidden. Sprout wrote this from health information this member does not share with the team."


People = dict[UUID, tuple["Member | None", "UserAccount | None"]]


def _member_user(db: Session, member_id: UUID, people: People | None = None) -> tuple[Member | None, UserAccount | None]:
    if people is not None and member_id in people:
        return people[member_id]
    member = db.get(Member, member_id)
    user = db.query(UserAccount).filter(UserAccount.member_id == member_id).one_or_none()
    return member, user


def people_for(db: Session, member_ids) -> People:
    """Every member and account a list screen names, in two queries rather
    than two per row (a list is up to 200 rows)."""
    ids = {m for m in member_ids if m is not None}
    if not ids:
        return {}
    members = {m.id: m for m in db.query(Member).filter(Member.id.in_(ids)).all()}
    users = {u.member_id: u for u in db.query(UserAccount).filter(UserAccount.member_id.in_(ids)).all()}
    return {m: (members.get(m), users.get(m)) for m in ids}


def summary_out(db: Session, conversation: CompanionConversation, people: People | None = None) -> ConversationSummaryOut:
    member, user = _member_user(db, conversation.member_id, people)
    messages = conversation.messages
    first = next((m.content for m in messages if m.role == "member"), "")
    feedback = next((m.feedback.rating for m in messages if m.feedback is not None), None)
    outcomes = sorted({m.outcome for m in messages if m.outcome})
    return ConversationSummaryOut(
        id=conversation.id, member_name=(user.display_name if user else member.display_name if member else "Member"),
        member_email=(user.email if user else member.email if member else ""), started_at=conversation.started_at,
        last_message_at=conversation.last_message_at, message_count=conversation.message_count, flagged=conversation.flagged,
        flag_reason=conversation.flag_reason, reviewed_at=conversation.reviewed_at, reviewed_by=conversation.reviewed_by,
        resolved_at=conversation.resolved_at, resolved_by=conversation.resolved_by, priority=conversation.priority,
        first_message=first[:160], feedback_rating=feedback, outcomes=outcomes,
    )


@router.get("/overview", response_model=OverviewOut)
def overview(db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> OverviewOut:
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    knowledge = KnowledgeService(db, runtime.object_store, runtime.embeddings)
    sources = knowledge.list_sources()
    return OverviewOut(
        conversations_total=db.query(func.count(CompanionConversation.id)).scalar() or 0,
        conversations_needing_review=db.query(func.count(CompanionConversation.id)).filter(
            CompanionConversation.flagged.is_(True), CompanionConversation.reviewed_at.is_(None)).scalar() or 0,
        feedback_total=db.query(func.count(CompanionFeedback.id)).scalar() or 0,
        feedback_unreviewed=db.query(func.count(CompanionFeedback.id)).filter(CompanionFeedback.reviewed_at.is_(None)).scalar() or 0,
        knowledge_sources_active=sum(1 for s in knowledge.states(sources).values() if s.answering), knowledge_sources_total=len(sources),
        traces_last_7_days=db.query(func.count(AiTraceEvent.id)).filter(AiTraceEvent.created_at >= week_ago).scalar() or 0,
        escalations_last_7_days=db.query(func.count(CompanionPolicyDecision.id)).filter(
            CompanionPolicyDecision.outcome == "escalate", CompanionPolicyDecision.created_at >= week_ago).scalar() or 0,
        llm_provider=runtime.llm.name, llm_model=getattr(runtime.llm, "model", None), langfuse_status=runtime.langfuse_status,
    )


@router.get("/conversations", response_model=list[ConversationSummaryOut])
def conversations(filter: str = Query(default="needs_review", pattern="^(needs_review|reviewed|unresolved|all)$"), q: str = "",
                  db: Session = Depends(get_db)) -> list[ConversationSummaryOut]:
    query = (db.query(CompanionConversation)
             .options(selectinload(CompanionConversation.messages).selectinload(CompanionMessage.feedback))
             .filter(CompanionConversation.message_count > 0))
    if filter == "needs_review":
        query = query.filter(CompanionConversation.flagged.is_(True), CompanionConversation.reviewed_at.is_(None))
    elif filter == "reviewed":
        query = query.filter(CompanionConversation.reviewed_at.is_not(None))
    elif filter == "unresolved":
        query = query.filter(CompanionConversation.flagged.is_(True), CompanionConversation.reviewed_at.is_not(None),
                             CompanionConversation.resolved_at.is_(None))
    # The search runs in the query, not over the page the query returned.
    #
    # It used to filter the Python list AFTER `.limit(200)`, over `member_name`
    # and `first_message` — and `first_message` is the first 160 characters of
    # the first member message. So a box labelled "Search members and messages"
    # read one truncated message per conversation, within the most recent 200,
    # and answered "no conversations" for anything older or anything said later
    # in a thread. A member's conversation was unfindable and the screen said it
    # did not exist.
    needle = q.strip().lower()
    if needle:
        # autoescape, so a typed "%" or "_" is those characters and not a LIKE
        # wildcard that would match every conversation.
        def holds(column):
            return func.lower(column).contains(needle, autoescape=True)

        # UserAccount.display_name is a Python property over first/last, so the
        # parts are matched here (and the pair, for a full name typed in full).
        # Member.display_name is a column.
        named: set[UUID] = set(db.scalars(
            select(UserAccount.member_id).where(
                UserAccount.member_id.is_not(None),
                or_(holds(UserAccount.first_name), holds(UserAccount.last_name),
                    holds(UserAccount.first_name + " " + UserAccount.last_name),
                    holds(UserAccount.email)),
            )).all())
        named |= set(db.scalars(select(Member.id).where(holds(Member.display_name))).all())
        # Nor may a search find what a screen may not show.
        readable = or_(CompanionMessage.not_from_records(),
                       CompanionConversation.member_id.in_(HealthPermissionService(db).sharing_member_ids()))
        spoken = (select(CompanionMessage.conversation_id)
                  .join(CompanionConversation, CompanionConversation.id == CompanionMessage.conversation_id)
                  .where(holds(CompanionMessage.content), readable))
        query = query.filter(or_(CompanionConversation.member_id.in_(named), CompanionConversation.id.in_(spoken)))
    rows = query.order_by(CompanionConversation.last_message_at.desc()).limit(200).all()
    people = people_for(db, (c.member_id for c in rows))
    return [summary_out(db, c, people) for c in rows]


def _decision_out(decision: CompanionPolicyDecision | None) -> PolicyDecisionOut | None:
    if decision is None:
        return None
    return PolicyDecisionOut(id=decision.id, outcome=decision.outcome, category=decision.category, matched_rule=decision.matched_rule,
                             retrieval_scopes=decision.retrieval_scopes, member_data_scopes=decision.member_data_scopes,
                             reason=decision.reason, policy_version=decision.policy_version, created_at=decision.created_at)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def conversation_detail(conversation_id: UUID, db: Session = Depends(get_db)) -> ConversationDetailOut:
    # Each message shows its sources, feedback and policy decision: loaded
    # with the messages, not three queries per message.
    conversation = (db.query(CompanionConversation)
                    .options(selectinload(CompanionConversation.messages).selectinload(CompanionMessage.sources),
                             selectinload(CompanionConversation.messages).selectinload(CompanionMessage.feedback),
                             selectinload(CompanionConversation.messages).selectinload(CompanionMessage.policy_decision))
                    .filter(CompanionConversation.id == conversation_id).one_or_none())
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    member, user = _member_user(db, conversation.member_id)
    # The Health Number is a health record: the console sees it only while the
    # member shares their health records, read fresh on every request (as
    # Member 360 does through `_apply_sharing`). This card once showed it to
    # every administrator whatever the member had decided.
    shares = HealthPermissionService(db).shares_health_data(conversation.member_id)
    if shares:
        latest = health_number_history(db, conversation.member_id)
        hn = f"{float(latest[0].displayed_score):.1f} — {latest[0].status}" if latest else "Not completed"
    else:
        hn = "Not shared"
    messages = []
    for m in conversation.messages:
        base = message_out(m)
        withheld = m.from_records and not shares
        if withheld:
            base.content, base.actions = WITHHELD_REPLY, []
        messages.append(AdminMessageOut(**base.model_dump(), provider=m.provider, model=m.model, latency_ms=m.latency_ms,
                                        safety_result=m.safety_result, context_scopes=m.context_scopes if shares else [], trace_id=m.trace_id,
                                        policy_decision=_decision_out(m.policy_decision), withheld=withheld))
    return ConversationDetailOut(
        summary=summary_out(db, conversation, {conversation.member_id: (member, user)}),
        member=MemberContextCardOut(name=user.display_name if user else (member.display_name if member else "Member"),
                                    email=user.email if user else (member.email if member else ""),
                                    member_since=member.created_at if member else conversation.started_at, health_number=hn,
                                    email_verified=bool(user and user.email_verified_at), is_synthetic=bool(user and user.is_synthetic)),
        messages=messages,
    )


NEWER = "Something was handed to a person after this page was opened. Read it below, then mark it."


def _nothing_newer(db: Session, conversation_id: UUID, seen: UUID | None) -> None:
    """Reading is of what was on the screen. A message handed over since then
    would otherwise leave the queue without anybody having seen it. Holds the
    row, so one arriving now waits and puts it back in the queue."""
    (db.query(CompanionConversation).filter(CompanionConversation.id == conversation_id)
     .populate_existing().with_for_update(key_share=True).one_or_none())
    if seen is None:
        return
    read_to = (db.query(CompanionMessage.created_at)
               .filter(CompanionMessage.id == seen, CompanionMessage.conversation_id == conversation_id).scalar())
    if read_to is None:
        raise HTTPException(status_code=422, detail="That message is not in this conversation.")
    newer = (db.query(CompanionMessage.id).join(CompanionPolicyDecision, CompanionPolicyDecision.id == CompanionMessage.policy_decision_id)
             .filter(CompanionMessage.conversation_id == conversation_id, CompanionMessage.role == "member",
                     CompanionMessage.created_at > read_to, CompanionPolicyDecision.outcome == OUTCOME_ESCALATE).first())
    if newer is not None:
        raise HTTPException(status_code=409, detail=NEWER)


@router.post("/conversations/{conversation_id}/review", response_model=ConversationSummaryOut)
def review_conversation(conversation_id: UUID, payload: ReviewRequest, principal: CurrentPrincipal = Depends(require_admin),
                        db: Session = Depends(get_db)) -> ConversationSummaryOut:
    conversation = db.get(CompanionConversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    _nothing_newer(db, conversation_id, payload.seen_message_id)
    conversation.reviewed_at = datetime.now(timezone.utc)
    conversation.reviewed_by = principal.display_name
    record_audit(db, principal, "conversation.reviewed", "companion_conversation", str(conversation.id), {"note": payload.note})
    db.commit()
    db.refresh(conversation)
    return summary_out(db, conversation)


def _flagged(db: Session, conversation_id: UUID) -> CompanionConversation:
    conversation = db.get(CompanionConversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if not conversation.flagged:
        raise HTTPException(status_code=409, detail="Sprout did not hand this conversation to a person.")
    return conversation


@router.post("/conversations/{conversation_id}/resolve", response_model=ConversationSummaryOut)
def resolve_conversation(conversation_id: UUID, payload: ResolveRequest | None = None, principal: CurrentPrincipal = Depends(require_admin),
                         db: Session = Depends(get_db)) -> ConversationSummaryOut:
    """Nothing is left to do about it. Resolving it also means it was read."""
    conversation = _flagged(db, conversation_id)
    _nothing_newer(db, conversation_id, payload.seen_message_id if payload else None)
    now = datetime.now(timezone.utc)
    conversation.resolved_at, conversation.resolved_by = now, principal.display_name
    if conversation.reviewed_at is None:
        conversation.reviewed_at, conversation.reviewed_by = now, principal.display_name
    record_audit(db, principal, "conversation.resolved", "companion_conversation", str(conversation.id), {})
    db.commit()
    db.refresh(conversation)
    return summary_out(db, conversation)


@router.post("/conversations/{conversation_id}/reopen", response_model=ConversationSummaryOut)
def reopen_conversation(conversation_id: UUID, principal: CurrentPrincipal = Depends(require_admin),
                        db: Session = Depends(get_db)) -> ConversationSummaryOut:
    conversation = _flagged(db, conversation_id)
    conversation.resolved_at = conversation.resolved_by = None
    record_audit(db, principal, "conversation.reopened", "companion_conversation", str(conversation.id), {})
    db.commit()
    db.refresh(conversation)
    return summary_out(db, conversation)


@router.put("/conversations/{conversation_id}/priority", response_model=ConversationSummaryOut)
def set_conversation_priority(conversation_id: UUID, payload: ConversationPriorityIn,
                              principal: CurrentPrincipal = Depends(require_admin),
                              db: Session = Depends(get_db)) -> ConversationSummaryOut:
    conversation = _flagged(db, conversation_id)
    before = conversation.priority
    conversation.priority = payload.priority
    record_audit(db, principal, "conversation.priority_set", "companion_conversation", str(conversation.id),
                 {"from": before or "", "to": payload.priority or ""})
    db.commit()
    db.refresh(conversation)
    return summary_out(db, conversation)


EXCERPT_CHARS = 160


def _reply_excerpt(message) -> str:
    """The first part of Sprout's reply, and an ellipsis when there is more.

    A bare `content[:160]` ends mid-sentence with no mark, so a reviewer judging
    whether the reply was any good cannot tell a short answer from a cut one.
    The cut is moved back to the last space so a word is never halved.
    """
    if message is None:
        return ""
    content = message.content or ""
    if len(content) <= EXCERPT_CHARS:
        return content
    head = content[:EXCERPT_CHARS]
    space = head.rfind(" ")
    if space > EXCERPT_CHARS // 2:
        head = head[:space]
    return head.rstrip(" ,;:-–—") + "…"


@router.get("/feedback", response_model=list[FeedbackRowOut])
def feedback(filter: str = Query(default="all", pattern="^(all|unreviewed|reviewed)$"), db: Session = Depends(get_db)) -> list[FeedbackRowOut]:
    query = db.query(CompanionFeedback).options(selectinload(CompanionFeedback.message))
    if filter == "unreviewed":
        query = query.filter(CompanionFeedback.reviewed_at.is_(None))
    elif filter == "reviewed":
        query = query.filter(CompanionFeedback.reviewed_at.is_not(None))
    sharing = HealthPermissionService(db).sharing_member_ids()
    rows = query.order_by(CompanionFeedback.submitted_at.desc()).limit(200).all()
    people = people_for(db, (fb.member_id for fb in rows))
    return [_feedback_row(db, fb, sharing, people) for fb in rows]


def _feedback_row(db: Session, fb: CompanionFeedback, sharing: set[UUID], people: People | None = None) -> FeedbackRowOut:
    member, user = _member_user(db, fb.member_id, people)
    withheld = bool(fb.message is not None and fb.message.from_records and fb.member_id not in sharing)
    return FeedbackRowOut(
        id=fb.id, conversation_id=fb.conversation_id, message_id=fb.message_id,
        member_name=user.display_name if user else (member.display_name if member else "Member"), rating=fb.rating,
        reason=fb.reason, comment=fb.comment, submitted_at=fb.submitted_at, reviewed_at=fb.reviewed_at, reviewed_by=fb.reviewed_by,
        reply_excerpt=WITHHELD_REPLY if withheld else _reply_excerpt(fb.message), reply_withheld=withheld,
    )


@router.post("/feedback/{feedback_id}/review", response_model=FeedbackRowOut)
def review_feedback(feedback_id: UUID, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> FeedbackRowOut:
    fb = db.get(CompanionFeedback, feedback_id)
    if fb is None:
        raise HTTPException(status_code=404, detail="Feedback not found.")
    fb.reviewed_at = datetime.now(timezone.utc)
    fb.reviewed_by = principal.display_name
    record_audit(db, principal, "feedback.reviewed", "companion_feedback", str(fb.id), {"rating": fb.rating})
    db.commit()
    return _feedback_row(db, fb, HealthPermissionService(db).sharing_member_ids())


FIXED_RULES = tuple(rule["key"] for rule in default_policy()["prohibited"])


def _words(keywords: list[str]) -> list[str]:
    """As somebody typed them: trimmed, each once, and none that is empty or
    would match everything."""
    kept: dict[str, str] = {}
    for word in (" ".join(k.split()) for k in keywords):
        # A "word" with no letter or digit in it ("*", "-", "...") is found in
        # every message: under a topic it lets anything through, under a
        # hand-over rule it emails the team about everything (security review).
        if word and any(ch.isalnum() for ch in word):
            kept.setdefault(word.lower(), word)
    return list(kept.values())


def _policy_problem(policy: dict) -> str | None:
    """The lists are the team's to extend. The rules themselves are not: what
    is refused, and what is handed to a person, stays so whoever saves."""
    rules = {rule["key"]: rule for rule in policy["prohibited"]}
    for fixed in default_policy()["prohibited"]:
        rule = rules.get(fixed["key"])
        if rule is None or rule["action"] != fixed["action"]:
            return f"'{fixed['label']}' is a safety rule: it cannot be removed or changed to another kind."
        if not rule["keywords"]:
            return f"'{fixed['label']}' needs at least one keyword."
    for topic in policy["topics"]:
        if topic["allowed"] and not topic["keywords"]:
            return f"'{topic['label']}' needs at least one keyword, or switch the topic off."
    return None


def _with_fixed_rules(policy: dict) -> dict:
    """A row that lost one, before losing one was refused, gets it back when
    the settings are next saved."""
    rules = list(policy.get("prohibited", []))
    has = {rule["key"] for rule in rules}
    return {**policy, "prohibited": rules + [rule for rule in default_policy()["prohibited"] if rule["key"] not in has]}


def settings_out(row) -> SettingsOut:
    return SettingsOut(
        enabled=row.enabled, name=row.name, welcome=row.welcome, returning_welcome=row.returning_welcome,
        safe_response=row.safe_response, fallback=row.fallback, escalation_response=row.escalation_response,
        quick_prompts=row.quick_prompts, policy=_with_fixed_rules(row.policy), member_data_scope_options=list(MEMBER_DATA_SCOPES),
        retrieval_scope_options=dict(SCOPES), options=options_of(row), option_labels=dict(OPTIONS), fixed_rules=list(FIXED_RULES), updated_at=row.updated_at, updated_by=row.updated_by,
    )


@router.get("/settings", response_model=SettingsOut)
def get_settings(db: Session = Depends(get_db)) -> SettingsOut:
    row = get_or_create_settings(db)
    db.commit()
    return settings_out(row)


@router.put("/settings", response_model=SettingsOut)
def update_settings(payload: SettingsIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> SettingsOut:
    row = get_or_create_settings(db)
    policy = payload.policy.model_dump()
    policy["version"] = policy.get("version") or POLICY_VERSION
    for rule in (*policy["topics"], *policy["prohibited"]):
        rule["keywords"] = _words(rule["keywords"])
    if (problem := _policy_problem(policy)) is not None:
        raise HTTPException(status_code=422, detail=problem)
    unknown_options = set(payload.options or {}) - set(OPTIONS)
    if unknown_options:
        raise HTTPException(status_code=422, detail=f"Unknown options: {sorted(unknown_options)}")
    unknown_scopes = {s for t in policy["topics"] for s in t["member_data_scopes"]} - set(MEMBER_DATA_SCOPES)
    unknown_retrieval = {s for t in policy["topics"] for s in t["retrieval_scopes"]} - set(SCOPES)
    if unknown_scopes or unknown_retrieval:
        raise HTTPException(status_code=422, detail=f"Unknown scopes: {sorted(unknown_scopes | unknown_retrieval)}")
    changed = [k for k in ("enabled", "name", "welcome", "returning_welcome", "safe_response", "fallback", "escalation_response")
               if getattr(row, k) != getattr(payload, k)]
    row.enabled, row.name, row.welcome, row.returning_welcome = payload.enabled, payload.name, payload.welcome, payload.returning_welcome
    row.safe_response, row.fallback, row.escalation_response = payload.safe_response, payload.fallback, payload.escalation_response
    row.quick_prompts = [p.model_dump() for p in payload.quick_prompts]
    row.policy = policy
    before = options_of(row)
    if payload.options is not None:
        row.options = {**before, **payload.options}
    switched = {key: value for key, value in options_of(row).items() if before[key] != value}
    row.updated_by = principal.display_name
    record_audit(db, principal, "settings.updated", "companion_settings", "1",
                 {"changed": changed + ["quick_prompts", "policy"], "topics_allowed": [t["key"] for t in policy["topics"] if t["allowed"]]}
                 | ({"options": switched} if switched else {}))
    db.commit()
    db.refresh(row)
    return settings_out(row)
