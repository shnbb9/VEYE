"""Production admin console: Home overview, Members, Member 360, Assessments
and Insights — every figure a PostgreSQL aggregate of the real (local,
synthetic) data. Nothing here is invented: no revenue, no growth
percentages, no clinical conclusions. Historical calculated results are
read-only; the console shows them exactly as the member's records hold them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import Select, String, Subquery, cast, func, literal, null, select, union_all
from sqlalchemy.orm import Session

from app.assessments.models import HealthNumberAttempt
from app.assessments.routes import history_item as health_number_item
from app.assessments.schemas import HealthNumberHistoryItem
from app.assessments.service import CALCULATION_VERSION as HEALTH_NUMBER_VERSION
from app.admin.audit import AccountActivityRow, account_activity, record_audit
from app.admin.attention_routes import waiting_count
from app.admin.retention import RetentionOut, retention
from app.admin.trends import NOT_SHARED, TREND_STATES, Trend, compare, newest_attempts, trends_for
from app.auth.dependencies import get_auth_service
from app.auth.models import AuthSession, UserAccount
from app.auth.principal import PORTAL_MEMBER, CurrentPrincipal, require_admin
from app.auth.schemas import DeliveryOut
from app.auth.service import AuthService
from app.companion.models import CompanionConversation, CompanionFeedback, CompanionMessage
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.food.models import FoodDiaryEntry
from app.food.photos import MealPhotoError, MealPhotoService
from app.food.routes import MealOut, meal_out
from app.guided_flows.models import GuidedFlow, MemberGuidedFlowSession
from app.health_permission.models import (
    STATE_LABELS as PERMISSION_LABELS,
    STATE_NOT_REQUESTED,
    MemberHealthPermission,
)
from app.health_permission.service import HealthPermissionService
from app.members.activity import active_since
from app.members.models import Member
from app.members.service import MemberProfileService, ProfileError, photo_version
from app.mood.models import MoodEntry
from app.mood.schemas import MoodEntryOut, MoodStats
from app.mood.service import compute_stats, entry_out as mood_entry_out
from app.requests.models import STATUS_IN_PROGRESS, STATUS_NEW, MemberRequest
from app.requests.schemas import RequestOut
from app.requests.service import request_out
from app.progress.blood_markers.models import BloodMarkerAttempt
from app.progress.blood_markers.routes import history_item as blood_markers_item
from app.progress.blood_markers.schemas import BloodMarkersHistoryItem
from app.progress.blood_markers.service import BLOOD_MARKERS_CALCULATION_VERSION
from app.progress.body_composition.models import BodyCompositionAttempt
from app.progress.body_composition.routes import history_item as body_composition_item
from app.progress.body_composition.schemas import BodyCompositionHistoryItem
from app.progress.body_composition.service import BODY_COMPOSITION_CALCULATION_VERSION
from app.progress.health_assessment.models import HealthAssessmentAttempt
from app.progress.health_assessment.routes import history_item as health_assessment_item
from app.progress.health_assessment.schemas import HealthAssessmentHistoryItem
from app.progress.health_assessment.service import HEALTH_ASSESSMENT_CALCULATION_VERSION
from app.progress.simple_quiz.models import SimpleQuizAttempt
from app.progress.simple_quiz.routes import history_item as simple_quiz_item
from app.progress.simple_quiz.schemas import SimpleQuizHistoryItem
from app.progress.simple_quiz.service import SIMPLE_QUIZ_CALCULATION_VERSION
from app.food_choices.models import MemberFoodSelection
from app.members.invitations import PENDING as INVITE_PENDING, MemberInvitation
from app.progress.starts import unfinished
from app.prospects.models import ACTIVE_STATUSES, ProspectAssessment
from app.requests.service import RequestService

router = APIRouter(prefix="/api/v1/admin", tags=["admin-console"], dependencies=[Depends(require_admin)])

# The five instruments, their tables and pinned calculation versions. The
# calculation logic itself is system managed: nothing here edits a weight.
INSTRUMENTS = {
    "health_number": ("Health Number", HealthNumberAttempt, HEALTH_NUMBER_VERSION,
                      "12 questions; 1–10, lower is better; four bands. Onboarding and the dedicated My Progress assessment."),
    "body_composition": ("Body Composition", BodyCompositionAttempt, BODY_COMPOSITION_CALCULATION_VERSION,
                         "Standard BMI plus the client's body-fat tables (female constants, male lookup). Unsupported combinations report not available."),
    "blood_markers": ("Blood Markers", BloodMarkerAttempt, BLOOD_MARKERS_CALCULATION_VERSION,
                      "TG/HDL, HOMA-IR, AA/EPA and HbA1c with goal flags; supplement suggestion by the client's table."),
    "health_assessment": ("Health Assessment", HealthAssessmentAttempt, HEALTH_ASSESSMENT_CALCULATION_VERSION,
                          "11 questions scoring 1–3; total 11–33, lower is better; six bands; EPA/DHA suggestion by score."),
    "simple_quiz": ("Simple Quiz", SimpleQuizAttempt, SIMPLE_QUIZ_CALCULATION_VERSION,
                    "8 yes/no questions; a dated count. Never creates or changes a Health Number."),
}
InstrumentKey = Literal["health_number", "body_composition", "blood_markers", "health_assessment", "simple_quiz"]


# ---------------------------------------------------------------- schemas
class TrackerCounts(BaseModel):
    health_number: int
    body_composition: int
    blood_markers: int
    health_assessment: int
    simple_quiz: int


class RecentMember(BaseModel):
    member_id: UUID
    name: str
    email: str
    joined_at: datetime
    email_verified: bool
    is_synthetic: bool


class ActivityRow(BaseModel):
    at: datetime
    member_id: UUID
    member_name: str
    kind: str          # health_number | body_composition | blood_markers | health_assessment | simple_quiz | companion | guided_flow
    summary: str


class OverviewOut(BaseModel):
    members_total: int
    members_verified: int
    members_new_last_7_days: int
    members_new_last_30_days: int
    members_active_last_7_days: int
    completions: TrackerCounts                 # attempts saved (all time)
    members_completed: TrackerCounts           # distinct members with at least one attempt
    guided_sessions_total: int
    guided_sessions_in_progress: int
    guided_sessions_completed: int
    companion_conversations_total: int
    companion_conversations_last_7_days: int
    companion_feedback_unreviewed: int
    requests_open: int
    requests_new: int
    requests_in_progress: int
    questions_awaiting_reply: int
    attention_waiting: int
    mood_entries_total: int
    food_diary_entries_total: int
    recent_members: list[RecentMember]
    recent_activity: list[ActivityRow]
    generated_at: datetime


class MemberRow(BaseModel):
    member_id: UUID
    account_id: UUID
    name: str
    email: str
    initials: str
    joined_at: datetime
    email_verified: bool
    is_active: bool
    is_synthetic: bool
    admin_access: bool
    # None here means one of two different things, so the state says which:
    # the member has no result yet, or they have not shared their records.
    health_number: float | None
    health_number_status: str | None
    health_number_at: datetime | None
    sharing_state: str = STATE_NOT_REQUESTED
    sharing_label: str = ""
    shares_health_data: bool = False
    # How many of the five a member has finished is itself a fact about their
    # health records, so it is withheld with them.
    trackers_completed: int | None
    trend: Trend = NOT_SHARED
    last_active_at: datetime | None
    onboarding: str  # Complete | Not started
    has_photo: bool = False
    photo_version: str | None = None
    archived_at: datetime | None = None
    archived_by: str | None = None
    archive_reason: str | None = None


class MemberSegments(BaseModel):
    """People who have started and not finished, kept apart because they are
    different people: a prospect has no account, an unverified registration has
    not proved its address, and a member who has not done the quiz is a member."""

    prospects: int
    unverified: int
    onboarding_incomplete: int
    invitations_pending: int
    archived: int


class MembersPage(BaseModel):
    rows: list[MemberRow]
    total: int
    page: int
    page_size: int
    segments: MemberSegments
    # How many of the members matching the other filters are in each trend
    # state; "not_shared" is everyone whose trend the console may not see.
    trends: dict[str, int]


class GuidedSessionOut(BaseModel):
    flow_key: str
    flow_title: str
    flow_version: int
    status: str
    current_node: str
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class ConversationRow(BaseModel):
    id: UUID
    started_at: datetime
    last_message_at: datetime
    message_count: int
    flagged: bool
    reviewed_at: datetime | None


class MemberAccountOut(BaseModel):
    """The sign-in account behind a member profile: what an administrator may
    see and act on. No health content, and nothing role-shaped."""

    user_id: UUID
    email: str
    pending_email: str | None
    email_verified: bool
    is_active: bool
    deactivated_at: datetime | None
    active_sessions: int
    last_session_at: datetime | None
    admin_access: bool
    is_synthetic: bool


class Member360Out(BaseModel):
    profile: MemberRow
    phone: str | None
    postal_code: str | None
    health_number: list[HealthNumberHistoryItem]
    body_composition: list[BodyCompositionHistoryItem]
    blood_markers: list[BloodMarkersHistoryItem]
    health_assessment: list[HealthAssessmentHistoryItem]
    simple_quiz: list[SimpleQuizHistoryItem]
    guided_sessions: list[GuidedSessionOut]
    conversations: list[ConversationRow]
    mood_entries: list[MoodEntryOut]
    mood_stats: MoodStats
    food_diary: list[MealOut]
    food_diary_days: int
    requests: list[RequestOut]
    not_connected: list[str]
    # Every health history above is empty unless the member shares. These three
    # say so, rather than letting a reader take an empty history for an
    # inactive member.
    sharing_state: str = STATE_NOT_REQUESTED
    sharing_label: str = ""
    shares_health_data: bool = False
    account: MemberAccountOut
    account_activity: list[AccountActivityRow]


class InstrumentOut(BaseModel):
    key: str
    name: str
    description: str
    calculation_version: str
    calculation_owner: str
    attempts_total: int
    members_scored: int
    last_completed_at: datetime | None
    # Begun in the member app (recorded from the first start on), and never finished.
    starts: int = 0
    starts_unfinished: int = 0


class AttemptRow(BaseModel):
    attempt_id: UUID
    member_id: UUID
    member_name: str
    member_email: str
    completed_at: datetime
    calculation_version: str
    result: str
    detail: dict


class AttemptsPage(BaseModel):
    instrument: InstrumentOut
    rows: list[AttemptRow]
    total: int
    page: int
    page_size: int


class MonthCount(BaseModel):
    month: str  # YYYY-MM
    count: int


class GuidedFlowInsight(BaseModel):
    flow_key: str
    flow_title: str
    started: int
    in_progress: int
    paused: int
    completed: int
    skipped: int


class InsightsOut(BaseModel):
    members_total: int
    # Members who share their health records with the team: the only ones the
    # result counts below include (UAT 22 Dec 2026 read them as all members).
    members_sharing: int = 0
    members_by_month: list[MonthCount]
    attempts: TrackerCounts
    members_completed: TrackerCounts
    attempts_by_month: dict[str, list[MonthCount]]
    guided_flows: list[GuidedFlowInsight]
    companion_conversations: int
    companion_messages: int
    companion_feedback_helpful: int
    companion_feedback_not_helpful: int
    requests_by_kind: dict[str, int]
    requests_by_status: dict[str, int]
    requests_by_month: list[MonthCount]
    mood_entries: int
    mood_members: int
    food_diary_entries: int
    food_diary_members: int
    retention: RetentionOut
    getting_started: "GettingStarted"
    generated_at: datetime


class GettingStarted(BaseModel):
    """How far members get after joining. Health Number completion is counted
    for everyone, as the directory's Onboarding column already shows it."""

    joined: int
    verified: int
    onboarding_complete: int
    food_choices_started: int


InsightsOut.model_rebuild()


# ---------------------------------------------------------------- helpers
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def sharing_member_ids(db: Session) -> set[UUID]:
    """The members whose health data may appear in this console at all.

    Phase 1 rule, deliberately conservative: a health, mood or food figure
    belongs in an admin total only while that member has granted sharing. An
    aggregate is not a safe harbour — "3 members scored" over a population of
    four tells you about the fourth, and the Home feed was pairing a member's
    name with their result outright.

    There is no de-identified analytics exception here. If one is wanted, it is
    a client and legal decision, not something to assume.
    """
    return HealthPermissionService(db).sharing_member_ids()


# Some members: their ids, or the query that finds them. A total over many
# members takes the query (`HealthPermissionService.sharing_members`), so that
# thousands of ids are not sent with each count.
Members = Collection[UUID] | Select[tuple[UUID]]


def _count(db: Session, model, allowed: Members | None = None) -> int:
    query = db.query(func.count(model.id))
    if allowed is not None:
        query = query.filter(model.member_id.in_(allowed))
    return query.scalar() or 0


def _distinct_members(db: Session, model, allowed: Members | None = None) -> int:
    query = db.query(func.count(func.distinct(model.member_id)))
    if allowed is not None:
        query = query.filter(model.member_id.in_(allowed))
    return query.scalar() or 0


def _tracker_counts(db: Session, distinct: bool, allowed: Members | None = None) -> TrackerCounts:
    fn = _distinct_members if distinct else _count
    return TrackerCounts(
        health_number=fn(db, HealthNumberAttempt, allowed), body_composition=fn(db, BodyCompositionAttempt, allowed),
        blood_markers=fn(db, BloodMarkerAttempt, allowed), health_assessment=fn(db, HealthAssessmentAttempt, allowed),
        simple_quiz=fn(db, SimpleQuizAttempt, allowed),
    )


def _member_accounts(db: Session) -> list[tuple[Member, UserAccount]]:
    query = db.query(Member, UserAccount).join(UserAccount, UserAccount.member_id == Member.id)
    return [(member, user) for member, user in query.order_by(Member.created_at.desc()).all()]


def _active_members(*columns: Any) -> Select[Any]:
    """Members as every total means it: with an account, and not archived."""
    return (select(*columns).select_from(Member).join(UserAccount, UserAccount.member_id == Member.id)
            .where(Member.archived_at.is_(None)))


def _initials(user: UserAccount) -> str:
    return f"{(user.first_name or ' ')[0]}{(user.last_name or ' ')[0]}".strip().upper() or "M"


def member_moments() -> Subquery:
    """Everything that makes a member active, one row each: whose, when, and
    which of the five instruments it was (none for a Sprout conversation or a
    session). What "last active" means is decided here and nowhere else."""
    none = cast(null(), String)
    return union_all(
        *(select(model.member_id.label("member_id"), model.completed_at.label("at"), cast(literal(key), String).label("instrument"))
          for key, (_, model, _, _) in INSTRUMENTS.items()),
        select(CompanionConversation.member_id, CompanionConversation.last_message_at, none),
        select(UserAccount.member_id, AuthSession.last_seen_at, none)
        .join(UserAccount, UserAccount.id == AuthSession.user_id).where(UserAccount.member_id.is_not(None)),
    ).subquery()


@dataclass(slots=True)
class DirectoryEntry:
    """What the directory searches, filters, sorts and counts by, for one
    member. The row a person sees is a MemberRow, built for the page shown."""

    member_id: UUID
    name: str
    email: str
    joined_at: datetime
    email_verified: bool
    is_active: bool
    archived_at: datetime | None
    sharing_state: str
    onboarding: str
    trend: Trend                      # NOT_SHARED unless the member shares
    last_active_at: datetime | None

    @property
    def sharing_label(self) -> str:
        return SHARING_LABELS.get(self.sharing_state, self.sharing_state)

    @property
    def health_number(self) -> float | None:
        return self.trend.current


def _directory(db: Session) -> list[DirectoryEntry]:
    """Every member, as light as the directory's questions allow: columns, in
    two queries, however many there are. A result of somebody who does not
    share is never read, so nothing done with these entries can reveal one."""
    shares = HealthPermissionService.sharing_members()
    results = newest_attempts(db, per_member=2, member_ids=shares)
    sharing, moments = shares.subquery(), member_moments()
    active = select(moments.c.member_id, func.max(moments.c.at).label("at"),
                    func.count().filter(moments.c.instrument == "health_number").label("health_numbers")).group_by(moments.c.member_id).subquery()
    return [DirectoryEntry(
        member_id=member_id, name=f"{first} {last}".strip(), email=email, joined_at=joined_at, email_verified=verified_at is not None,
        is_active=is_active, archived_at=archived_at, sharing_state=state or STATE_NOT_REQUESTED,
        onboarding="Complete" if scored else "Not started",
        trend=compare(results.get(member_id, [])) if sharer else NOT_SHARED, last_active_at=_aware(active_at),
    ) for member_id, first, last, email, joined_at, verified_at, is_active, archived_at, active_at, scored, state, sharer in db.execute(
        select(Member.id, UserAccount.first_name, UserAccount.last_name, UserAccount.email, Member.created_at, UserAccount.email_verified_at,
               UserAccount.is_active, Member.archived_at, active.c.at, active.c.health_numbers,
               MemberHealthPermission.state, sharing.c.member_id)
        .join(UserAccount, UserAccount.member_id == Member.id).outerjoin(active, active.c.member_id == Member.id)
        .outerjoin(MemberHealthPermission, MemberHealthPermission.member_id == Member.id)
        .outerjoin(sharing, sharing.c.member_id == Member.id))]


def _member_rows(db: Session, member_ids: list[UUID]) -> list[MemberRow]:
    """The rows of these members, in this order: a page of the directory, or
    the one member Member 360 shows. Never of everybody."""
    latest_hn = {owner: attempts[0] for owner, attempts in newest_attempts(db, per_member=1, member_ids=member_ids).items()}
    moments = member_moments()
    activity = {member_id: (at, instruments) for member_id, at, instruments in db.execute(
        select(moments.c.member_id, func.max(moments.c.at), func.count(func.distinct(moments.c.instrument)))
        .where(moments.c.member_id.in_(member_ids)).group_by(moments.c.member_id))}
    accounts = {member.id: (member, user) for member, user in
                db.query(Member, UserAccount).join(UserAccount, UserAccount.member_id == Member.id).filter(Member.id.in_(member_ids))}

    rows: list[MemberRow] = []
    for member, user in (accounts[member_id] for member_id in member_ids if member_id in accounts):
        hn = latest_hn.get(member.id)
        last_active_at, instruments = activity.get(member.id, (None, 0))
        rows.append(MemberRow(
            member_id=member.id, account_id=user.id, name=user.display_name, email=user.email, initials=_initials(user),
            joined_at=_aware(member.created_at), email_verified=user.email_verified_at is not None, is_active=user.is_active,
            is_synthetic=user.is_synthetic, admin_access=user.admin_access,
            health_number=float(hn.displayed_score) if hn else None, health_number_status=hn.status if hn else None,
            health_number_at=_aware(hn.completed_at) if hn else None,
            trackers_completed=instruments, last_active_at=_aware(last_active_at),
            onboarding="Complete" if hn else "Not started",
            has_photo=bool(user.photo_object_key), photo_version=photo_version(user),
            archived_at=_aware(member.archived_at), archived_by=member.archived_by, archive_reason=member.archive_reason,
        ))
    return rows


def _segments(db: Session, rows: list[DirectoryEntry]) -> MemberSegments:
    active = [r for r in rows if r.archived_at is None]
    now = _now()
    return MemberSegments(
        prospects=db.query(func.count(ProspectAssessment.id)).filter(
            ProspectAssessment.status.in_(ACTIVE_STATUSES),
            (ProspectAssessment.expires_at.is_(None)) | (ProspectAssessment.expires_at > now)).scalar() or 0,
        unverified=sum(1 for r in active if not r.email_verified),
        onboarding_incomplete=sum(1 for r in active if r.email_verified and r.onboarding != "Complete"),
        invitations_pending=sum(1 for i in db.query(MemberInvitation).filter(
            MemberInvitation.accepted_at.is_(None), MemberInvitation.revoked_at.is_(None)).all() if i.status(now) == INVITE_PENDING),
        archived=len(rows) - len(active))


def _account_out(db: Session, user: UserAccount, runtime: Runtime) -> MemberAccountOut:
    sessions = runtime.auth_provider.live_sessions(db, user.id)
    return MemberAccountOut(
        user_id=user.id, email=user.email, pending_email=user.pending_email,
        email_verified=user.email_verified_at is not None, is_active=user.is_active,
        deactivated_at=_aware(user.deactivated_at) if user.deactivated_at else None,
        active_sessions=len(sessions),
        last_session_at=max((_aware(s.last_seen_at) for s in sessions), default=None),
        admin_access=user.admin_access, is_synthetic=user.is_synthetic,
    )


def _member_or_404(db: Session, member_id: UUID) -> tuple[Member, UserAccount]:
    member = db.get(Member, member_id)
    user = db.query(UserAccount).filter(UserAccount.member_id == member_id).one_or_none() if member else None
    if member is None or user is None:
        raise HTTPException(status_code=404, detail="That member was not found.")
    return member, user


def _month(value: datetime) -> str:
    value = _aware(value)
    return f"{value.year:04d}-{value.month:02d}"


def _by_month(values: list[datetime], months: int = 12) -> list[MonthCount]:
    now = _now()
    keys = []
    year, month = now.year, now.month
    for _ in range(months):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    keys.reverse()
    counts = {key: 0 for key in keys}
    for value in values:
        key = _month(value)
        if key in counts:
            counts[key] += 1
    return [MonthCount(month=key, count=counts[key]) for key in keys]


def _attempt_result(kind: str, attempt) -> tuple[str, dict]:
    if kind == "health_number":
        return f"{attempt.displayed_score} · {attempt.status}", {"bucket": attempt.bucket, "category": attempt.category}
    if kind == "body_composition":
        bmi = f"BMI {attempt.bmi}" if attempt.bmi is not None else "BMI —"
        fat = f"{attempt.body_fat_percent}% body fat" if attempt.body_fat_percent is not None else "body fat not available"
        return f"{bmi} · {fat}", {"sex": attempt.sex, "unavailable_reason": attempt.unavailable_reason}
    if kind == "blood_markers":
        flags = attempt.results.get("in_range", {})
        known = [v for v in flags.values() if v is not None]
        return f"{sum(1 for v in known if v)} of {len(known)} in range", {"in_range": flags, "recommendation": attempt.results.get("recommendation")}
    if kind == "health_assessment":
        return f"{attempt.total} / 33 · {attempt.status}", {"bucket": attempt.bucket, "epa_dha_dose": attempt.epa_dha_dose}
    return f"{attempt.no_count} No / {attempt.yes_count} Yes", {"yes_count": attempt.yes_count, "no_count": attempt.no_count}


# ---------------------------------------------------------------- routes
@router.get("/overview", response_model=OverviewOut)
def overview(db: Session = Depends(get_db)) -> OverviewOut:
    now = _now()
    week = now - timedelta(days=7)
    month = now - timedelta(days=30)
    # A row here is a member's name beside their health result, which is the
    # plainest disclosure in the console. Nothing enters this feed, or the
    # totals below it, for a member who has not shared.
    allowed = HealthPermissionService.sharing_members()

    attempts: list[tuple[str, Any]] = [
        (kind, attempt) for kind, (_, model, _, _) in INSTRUMENTS.items()
        for attempt in db.query(model).filter(model.member_id.in_(allowed)).order_by(model.completed_at.desc()).limit(12)]
    # Opening Sprout starts an empty conversation; it is not activity, and the
    # Conversations screen does not list it, so no link may lead to it.
    conversations = (db.query(CompanionConversation).filter(CompanionConversation.message_count > 0)
                     .order_by(CompanionConversation.last_message_at.desc()).limit(12).all())
    guided = db.query(MemberGuidedFlowSession).order_by(MemberGuidedFlowSession.updated_at.desc()).limit(12).all()
    requests = db.query(MemberRequest).order_by(MemberRequest.created_at.desc()).limit(12).all()
    # The names of the people in the feed, not of every member.
    in_feed = {row.member_id for row in (*(attempt for _, attempt in attempts), *conversations, *guided, *requests)}
    names = {user.member_id: user.display_name for user in db.query(UserAccount).filter(UserAccount.member_id.in_(in_feed))}

    activity: list[ActivityRow] = []
    for kind, attempt in attempts:
        result, _ = _attempt_result(kind, attempt)
        activity.append(ActivityRow(at=_aware(attempt.completed_at), member_id=attempt.member_id,
                                    member_name=names.get(attempt.member_id, "Member"), kind=kind, summary=result))
    for conversation in conversations:
        activity.append(ActivityRow(at=_aware(conversation.last_message_at), member_id=conversation.member_id,
                                    member_name=names.get(conversation.member_id, "Member"), kind="companion",
                                    summary=f"Sprout conversation · {conversation.message_count} messages"))
    titles = {flow.key: flow.title for flow in db.query(GuidedFlow).all()}
    for session in guided:
        activity.append(ActivityRow(at=_aware(session.updated_at), member_id=session.member_id,
                                    member_name=names.get(session.member_id, "Member"), kind="guided_flow",
                                    summary=f"{titles.get(session.flow_key, session.flow_key)} · {session.status.replace('_', ' ')}"))
    for req in requests:
        activity.append(ActivityRow(at=_aware(req.created_at), member_id=req.member_id or UUID(int=0),
                                    member_name=req.name or names.get(req.member_id, "Visitor"), kind="request",
                                    summary=f"{request_out(req).kind_label} · {req.subject or req.message[:60]}"))
    activity.sort(key=lambda row: row.at, reverse=True)

    total, verified, new_week, new_month = db.execute(_active_members(
        func.count(Member.id), func.count(UserAccount.email_verified_at),
        func.count(Member.id).filter(Member.created_at >= week), func.count(Member.id).filter(Member.created_at >= month))).one()
    # The same count as Insights shows under Retention: one meaning, seven days.
    using = active_since(db, now.date() - timedelta(days=6))
    active_week = sum(1 for member_id in db.scalars(_active_members(Member.id).where(Member.erasure_requested_at.is_(None))) if member_id in using)
    newest = db.execute(_active_members(Member, UserAccount).order_by(Member.created_at.desc()).limit(6)).all()

    return OverviewOut(
        members_total=total, members_verified=verified, members_new_last_7_days=new_week,
        members_new_last_30_days=new_month, members_active_last_7_days=active_week,
        completions=_tracker_counts(db, distinct=False, allowed=allowed),
        members_completed=_tracker_counts(db, distinct=True, allowed=allowed),
        guided_sessions_total=_count(db, MemberGuidedFlowSession),
        guided_sessions_in_progress=db.query(func.count(MemberGuidedFlowSession.id)).filter(MemberGuidedFlowSession.status.in_(("in_progress", "paused"))).scalar() or 0,
        guided_sessions_completed=db.query(func.count(MemberGuidedFlowSession.id)).filter(MemberGuidedFlowSession.status == "completed").scalar() or 0,
        companion_conversations_total=_count(db, CompanionConversation),
        companion_conversations_last_7_days=db.query(func.count(CompanionConversation.id)).filter(CompanionConversation.last_message_at >= week).scalar() or 0,
        companion_feedback_unreviewed=db.query(func.count(CompanionFeedback.id)).filter(CompanionFeedback.reviewed_at.is_(None)).scalar() or 0,
        requests_open=db.query(func.count(MemberRequest.id)).filter(MemberRequest.status.in_((STATUS_NEW, STATUS_IN_PROGRESS))).scalar() or 0,
        requests_new=db.query(func.count(MemberRequest.id)).filter(MemberRequest.status == STATUS_NEW).scalar() or 0,
        requests_in_progress=db.query(func.count(MemberRequest.id)).filter(MemberRequest.status == STATUS_IN_PROGRESS).scalar() or 0,
        questions_awaiting_reply=RequestService(db).questions_awaiting(),
        attention_waiting=waiting_count(db),
        mood_entries_total=_count(db, MoodEntry, allowed),
        # The diary is not part of the sharing choice (Cara, 25 Nov 2026).
        food_diary_entries_total=_count(db, FoodDiaryEntry),
        recent_members=[RecentMember(member_id=member.id, name=user.display_name, email=user.email, joined_at=_aware(member.created_at),
                                     email_verified=user.email_verified_at is not None, is_synthetic=user.is_synthetic) for member, user in newest],
        recent_activity=activity[:15], generated_at=now,
    )


# The five words the directory uses, agreed with Cara (25 Nov 2026).
SHARING_LABELS = {**PERMISSION_LABELS, "not_requested": "Not requested", "requested": "Requested", "granted": "Shared",
                  "declined": "Declined", "revoked": "Revoked"}


def _apply_sharing(db: Session, rows: list[MemberRow]) -> dict[UUID, str]:
    """Stamp each row with the member's sharing state and withhold the Health
    Number where it was not given.

    Every screen that renders a MemberRow goes through here. The members list
    and Member 360 both build rows from `_member_rows`, and gating only one of
    them left the figure on the other — which is precisely what happened, and
    why there is one function rather than two copies of the rule. What the
    directory filters and sorts by is withheld in `_directory`, at the query.
    """
    ids = [r.member_id for r in rows]
    sharing = HealthPermissionService(db).states_for(ids)
    allowed = set(db.scalars(HealthPermissionService.sharing_members().where(MemberHealthPermission.member_id.in_(ids))))
    trends = trends_for(db, allowed)
    for row in rows:
        row.sharing_state = sharing.get(row.member_id, STATE_NOT_REQUESTED)
        row.sharing_label = SHARING_LABELS.get(row.sharing_state, row.sharing_state)
        row.shares_health_data = row.member_id in allowed
        row.trend = trends.get(row.member_id, NOT_SHARED)
        if not row.shares_health_data:
            row.health_number = None
            row.health_number_status = None
            row.health_number_at = None
            row.trackers_completed = None
    return sharing


@router.get("/members", response_model=MembersPage)
def members(
    q: str = Query(default="", max_length=120),
    status: Literal["any", "active", "inactive", "unverified"] = Query(default="any"),
    onboarding: Literal["any", "complete", "not_started"] = Query(default="any"),
    active: Literal["any", "week", "month", "longer", "never"] = Query(default="any"),
    sharing: Literal["any", "not_requested", "requested", "granted", "declined", "revoked"] = Query(default="any"),
    trend: Literal["any", "improved", "worsened", "unchanged", "first", "not_comparable", "none", "not_shared"] = Query(default="any"),
    result_within: int | None = Query(default=None, ge=1, le=3650),
    archived: Literal["exclude", "include", "only"] = Query(default="exclude"),
    sort: Literal["name", "joined", "health_number", "last_active", "sharing", "trend"] = Query(default="name"),
    direction: Literal["asc", "desc"] = Query(default="asc"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> MembersPage:
    # What somebody does not share is already withheld in these entries, before
    # any filter or sort, so neither can be used to infer it.
    rows = _directory(db)
    segments = _segments(db, rows)
    if archived != "include":
        rows = [r for r in rows if (r.archived_at is not None) == (archived == "only")]
    needle = q.strip().lower()
    now = _now()
    if needle:
        rows = [r for r in rows if needle in r.name.lower() or needle in r.email.lower() or needle in str(r.member_id)]
    if status == "active":
        rows = [r for r in rows if r.is_active]
    elif status == "inactive":
        rows = [r for r in rows if not r.is_active]
    elif status == "unverified":
        rows = [r for r in rows if not r.email_verified]
    if sharing != "any":
        rows = [r for r in rows if r.sharing_state == sharing]
    if result_within:
        rows = [r for r in rows if r.trend.current_at and r.trend.current_at >= now - timedelta(days=result_within)]
    if onboarding == "complete":
        rows = [r for r in rows if r.onboarding == "Complete"]
    elif onboarding == "not_started":
        rows = [r for r in rows if r.onboarding != "Complete"]
    if active == "week":
        rows = [r for r in rows if r.last_active_at and r.last_active_at >= now - timedelta(days=7)]
    elif active == "month":
        rows = [r for r in rows if r.last_active_at and r.last_active_at >= now - timedelta(days=30)]
    elif active == "longer":
        rows = [r for r in rows if r.last_active_at and r.last_active_at < now - timedelta(days=30)]
    elif active == "never":
        rows = [r for r in rows if r.last_active_at is None]

    found = Counter(r.trend.state for r in rows)
    counts = {state: found[state] for state in TREND_STATES}
    if trend != "any":
        rows = [r for r in rows if r.trend.state == trend]

    keys: dict[str, Any] = {
        "name": lambda r: r.name.lower(),
        "joined": lambda r: r.joined_at,
        "health_number": lambda r: r.health_number,
        "last_active": lambda r: r.last_active_at,
        "sharing": lambda r: r.sharing_label,
        "trend": lambda r: r.trend.delta,
    }
    # A member with nothing to sort by goes last whichever way the column runs,
    # and the id settles ties, so a row is on exactly one page. Ties turn
    # round with the column: equal values (several members on 1.0) once stayed
    # put, and pressing a header twice then changed nothing on screen.
    key = keys[sort]
    present = sorted((r for r in rows if key(r) is not None), key=lambda r: (key(r), str(r.member_id)),
                     reverse=(direction == "desc"))
    rows = present + sorted((r for r in rows if key(r) is None), key=lambda r: str(r.member_id))
    total = len(rows)
    start = (page - 1) * page_size
    shown = _member_rows(db, [r.member_id for r in rows[start:start + page_size]])
    _apply_sharing(db, shown)
    return MembersPage(rows=shown, total=total, page=page, page_size=page_size, segments=segments, trends=counts)


@router.get("/members/{member_id}", response_model=Member360Out)
def member_360(member_id: UUID, principal: CurrentPrincipal = Depends(require_admin),
               db: Session = Depends(get_db),
               runtime: Runtime = Depends(get_runtime)) -> Member360Out:
    member, user = _member_or_404(db, member_id)
    profile = next(iter(_member_rows(db, [member_id])), None)
    if profile is None:
        raise HTTPException(status_code=404, detail="That member was not found.")
    _apply_sharing(db, [profile])
    titles = {flow.key: flow.title for flow in db.query(GuidedFlow).all()}
    sessions = (db.query(MemberGuidedFlowSession).filter(MemberGuidedFlowSession.member_id == member_id)
                .order_by(MemberGuidedFlowSession.updated_at.desc()).all())
    conversations = (db.query(CompanionConversation).filter(CompanionConversation.member_id == member_id,
                                                            CompanionConversation.message_count > 0)
                     .order_by(CompanionConversation.last_message_at.desc()).limit(20).all())

    # The member's decision, read now rather than remembered: withdrawing has
    # to take effect on the very next request, not when a cache expires.
    permission = HealthPermissionService(db).for_member(member_id)
    shares = HealthPermissionService(db).shares_health_data(member_id)

    def history(model, item):
        if not shares:
            return []
        return [item(a) for a in db.query(model).filter(model.member_id == member_id)
                .order_by(model.completed_at.desc(), model.created_at.desc()).all()]

    moods = (db.query(MoodEntry).filter(MoodEntry.member_id == member_id)
             .order_by(MoodEntry.entry_date.desc()).all()) if shares else []
    # The food diary is not part of the sharing choice (Cara, 25 Nov 2026; the
    # terms members read say so) — but nothing is read about a member who has
    # asked to be deleted.
    diary = member.erasure_requested_at is None
    meals = (db.query(FoodDiaryEntry).filter(FoodDiaryEntry.member_id == member_id)
             .order_by(FoodDiaryEntry.entry_date.desc(), FoodDiaryEntry.meal_time.desc()).limit(60).all()) if diary else []
    diary_days = (db.query(func.count(func.distinct(FoodDiaryEntry.entry_date)))
                  .filter(FoodDiaryEntry.member_id == member_id).scalar() or 0) if diary else 0
    requests = db.query(MemberRequest).filter(MemberRequest.member_id == member_id).order_by(MemberRequest.created_at.desc()).all()

    # Who looked at whose records, when, and whether they were entitled to.
    # The health values themselves are deliberately not in the entry: an audit
    # log that copies the data it is auditing has doubled the problem.
    record_audit(db, principal, "health.viewed" if shares else "health.withheld", "member", str(member_id),
                 {"permission": permission.state, "policy_version": permission.policy_version or "", "food_diary_entries": len(meals)})
    db.commit()

    return Member360Out(
        profile=profile, phone=user.phone, postal_code=user.postal_code,
        health_number=history(HealthNumberAttempt, health_number_item),
        body_composition=history(BodyCompositionAttempt, body_composition_item),
        blood_markers=history(BloodMarkerAttempt, blood_markers_item),
        health_assessment=history(HealthAssessmentAttempt, health_assessment_item),
        simple_quiz=history(SimpleQuizAttempt, simple_quiz_item),
        guided_sessions=[GuidedSessionOut(flow_key=s.flow_key, flow_title=titles.get(s.flow_key, s.flow_key), flow_version=s.flow_version,
                                          status=s.status, current_node=s.current_node, started_at=_aware(s.started_at),
                                          updated_at=_aware(s.updated_at), completed_at=_aware(s.completed_at)) for s in sessions],
        conversations=[ConversationRow(id=c.id, started_at=_aware(c.started_at), last_message_at=_aware(c.last_message_at),
                                       message_count=c.message_count, flagged=c.flagged, reviewed_at=_aware(c.reviewed_at)) for c in conversations],
        mood_entries=[mood_entry_out(m) for m in moods], mood_stats=compute_stats(moods, today=_now().date()),
        food_diary=[meal_out(m) for m in meals], food_diary_days=diary_days,
        requests=[request_out(r) for r in requests],
        not_connected=["Mindfulness", "Activity Tracker (Exercise, Meditation)"],
        sharing_state=permission.state,
        sharing_label=SHARING_LABELS.get(permission.state, permission.state),
        shares_health_data=shares,
        account=_account_out(db, user, runtime),
        account_activity=account_activity(db, user_id=user.id, limit=10),
    )


@router.get("/members/{member_id}/food-diary/{meal_id}/photo")
def member_meal_photo(member_id: UUID, meal_id: UUID, size: Literal["full", "thumb"] = "thumb", db: Session = Depends(get_db),
                      runtime: Runtime = Depends(get_runtime)) -> Response:
    """A meal photo goes with the diary entry it belongs to, and is served only
    under its own member."""
    member, _ = _member_or_404(db, member_id)
    row = db.get(FoodDiaryEntry, meal_id)
    if row is None or row.member_id != member_id or member.erasure_requested_at is not None:
        raise HTTPException(status_code=404, detail="No photo.")
    try:
        data, content_type = MealPhotoService(db, runtime.media_store, max_bytes=0).read(row, size)
    except MealPhotoError as exc:
        raise HTTPException(status_code=404, detail="No photo.") from exc
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "private, max-age=0, must-revalidate", "X-Content-Type-Options": "nosniff"})


@router.get("/members/{member_id}/photo")
def member_photo(member_id: UUID, db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> Response:
    # The member's profile photo for the console: the same bytes the member sees.
    _, user = _member_or_404(db, member_id)
    try:
        data, content_type = MemberProfileService(db, runtime.media_store).read_photo(user)
    except ProfileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, max-age=0, must-revalidate"})


def _instrument_out(db: Session, key: str, allowed: set[UUID] | None = None) -> InstrumentOut:
    name, model, version, description = INSTRUMENTS[key]
    allowed = sharing_member_ids(db) if allowed is None else allowed
    last_query = db.query(func.max(model.completed_at))
    last = (last_query.filter(model.member_id.in_(allowed)).scalar() if allowed else None)
    starts, abandoned = unfinished(db, key, model, allowed)
    return InstrumentOut(key=key, name=name, description=description, calculation_version=version,
                         calculation_owner="System managed", attempts_total=_count(db, model, allowed),
                         members_scored=_distinct_members(db, model, allowed), last_completed_at=_aware(last),
                         starts=starts, starts_unfinished=abandoned)


@router.get("/assessments", response_model=list[InstrumentOut])
def assessments(db: Session = Depends(get_db)) -> list[InstrumentOut]:
    allowed = sharing_member_ids(db)
    return [_instrument_out(db, key, allowed) for key in INSTRUMENTS]


@router.get("/assessments/{key}/attempts", response_model=AttemptsPage)
def assessment_attempts(
    key: InstrumentKey, q: str = Query(default="", max_length=120),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> AttemptsPage:
    name, model, version, _ = INSTRUMENTS[key]
    accounts = {member.id: user for member, user in _member_accounts(db)}
    attempts = db.query(model).order_by(model.completed_at.desc(), model.created_at.desc()).all()
    # One result per row is still that member's health record. A screen that
    # lists every attempt is the easiest way to read around Member 360, so it
    # asks the same question Member 360 asks.
    allowed = sharing_member_ids(db)
    attempts = [a for a in attempts if a.member_id in allowed]
    needle = q.strip().lower()
    rows: list[AttemptRow] = []
    for attempt in attempts:
        user = accounts.get(attempt.member_id)
        member_name = user.display_name if user else "Member"
        member_email = user.email if user else ""
        if needle and needle not in member_name.lower() and needle not in member_email.lower():
            continue
        result, detail = _attempt_result(key, attempt)
        rows.append(AttemptRow(attempt_id=attempt.id, member_id=attempt.member_id, member_name=member_name, member_email=member_email,
                               completed_at=_aware(attempt.completed_at), calculation_version=attempt.calculation_version,
                               result=result, detail=detail))
    total = len(rows)
    start = (page - 1) * page_size
    return AttemptsPage(instrument=_instrument_out(db, key, allowed), rows=rows[start:start + page_size],
                        total=total, page=page, page_size=page_size)


@router.get("/insights", response_model=InsightsOut)
def insights(db: Session = Depends(get_db)) -> InsightsOut:
    # The same population Home and the directory count: a member row with no
    # account is not someone who can sign in, and counting it here gave the
    # console two different totals for the word "Members" on two screens an
    # administrator reads one after the other.
    members = (db.query(Member.created_at)
               .join(UserAccount, UserAccount.member_id == Member.id).filter(Member.archived_at.is_(None)).all())
    joined, verified = db.execute(_active_members(func.count(Member.id), func.count(UserAccount.email_verified_at))).one()
    onboarded = db.scalar(_active_members(func.count(Member.id)).where(Member.id.in_(select(HealthNumberAttempt.member_id)))) or 0
    # Sign-ups, requests and Companion usage carry no health content and stay.
    # Everything derived from a health, mood or food record is counted only for
    # members who have shared.
    allowed = HealthPermissionService.sharing_members()
    attempts_by_month = {key: _by_month([at for (at,) in db.query(model.completed_at).filter(model.member_id.in_(allowed))])
                         for key, (_, model, _, _) in INSTRUMENTS.items()}
    titles = {flow.key: flow.title for flow in db.query(GuidedFlow).all()}
    sessions = db.query(MemberGuidedFlowSession).all()
    flows = []
    for flow_key in sorted({s.flow_key for s in sessions} | set(titles)):
        mine = [s for s in sessions if s.flow_key == flow_key]
        flows.append(GuidedFlowInsight(
            flow_key=flow_key, flow_title=titles.get(flow_key, flow_key), started=len(mine),
            in_progress=sum(1 for s in mine if s.status == "in_progress"), paused=sum(1 for s in mine if s.status == "paused"),
            completed=sum(1 for s in mine if s.status == "completed"), skipped=sum(1 for s in mine if s.status == "skipped"),
        ))
    return InsightsOut(
        members_total=len(members), members_sharing=len(sharing_member_ids(db)), members_by_month=_by_month([at for (at,) in members]),
        attempts=_tracker_counts(db, distinct=False, allowed=allowed),
        members_completed=_tracker_counts(db, distinct=True, allowed=allowed),
        attempts_by_month=attempts_by_month, guided_flows=flows,
        companion_conversations=_count(db, CompanionConversation), companion_messages=_count(db, CompanionMessage),
        companion_feedback_helpful=db.query(func.count(CompanionFeedback.id)).filter(CompanionFeedback.rating == "helpful").scalar() or 0,
        companion_feedback_not_helpful=db.query(func.count(CompanionFeedback.id)).filter(CompanionFeedback.rating == "not_helpful").scalar() or 0,
        requests_by_kind={kind: count for kind, count in db.query(MemberRequest.kind, func.count(MemberRequest.id)).group_by(MemberRequest.kind).all()},
        requests_by_status={status: count for status, count in db.query(MemberRequest.status, func.count(MemberRequest.id)).group_by(MemberRequest.status).all()},
        requests_by_month=_by_month([at for (at,) in db.query(MemberRequest.created_at).all()]),
        mood_entries=_count(db, MoodEntry, allowed), mood_members=_distinct_members(db, MoodEntry, allowed),
        food_diary_entries=_count(db, FoodDiaryEntry),
        food_diary_members=_distinct_members(db, FoodDiaryEntry),
        retention=retention(db),
        getting_started=GettingStarted(
            joined=joined, verified=verified, onboarding_complete=onboarded,
            food_choices_started=_distinct_members(db, MemberFoodSelection, _active_members(Member.id))),
        generated_at=_now(),
    )


# ---- member account actions ---------------------------------------------------
# What an administrator may do to a member's SIGN-IN account. Assessment data
# stays read-only everywhere; none of these routes touches a stored result.

class MemberAccountActionOut(BaseModel):
    account: MemberAccountOut
    delivery: DeliveryOut | None = None
    message: str


def _account_target(db: Session, member_id: UUID) -> UserAccount:
    _, user = _member_or_404(db, member_id)
    if user.admin_access:
        # An administrator's own access is managed on the Administrators page,
        # where the "last active administrator" guard lives.
        raise HTTPException(status_code=409,
                            detail="This person also has console access. Manage their account under Settings → Administrators.")
    return user


@router.post("/members/{member_id}/deactivate", response_model=MemberAccountActionOut)
def deactivate_member(member_id: UUID, principal: CurrentPrincipal = Depends(require_admin),
                      db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime),
                      auth: AuthService = Depends(get_auth_service)) -> MemberAccountActionOut:
    user = _account_target(db, member_id)
    if not user.is_active:
        raise HTTPException(status_code=409, detail="That account is already deactivated.")
    delivery = auth.set_account_active(user, active=False)
    record_audit(db, principal, "member_account.deactivated", "user_account", str(user.id), {"email": user.email})
    db.commit()
    (delivery,) = auth.deliver_now(delivery)  # after the commit, nothing held open
    return MemberAccountActionOut(
        account=_account_out(db, user, runtime),
        delivery=DeliveryOut(kind=delivery.kind, status=delivery.status, detail=delivery.detail) if delivery else None,
        message="The account is deactivated and every session has ended.",
    )


@router.post("/members/{member_id}/reactivate", response_model=MemberAccountActionOut)
def reactivate_member(member_id: UUID, principal: CurrentPrincipal = Depends(require_admin),
                      db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime),
                      auth: AuthService = Depends(get_auth_service)) -> MemberAccountActionOut:
    user = _account_target(db, member_id)
    if user.is_active:
        raise HTTPException(status_code=409, detail="That account is already active.")
    auth.set_account_active(user, active=True)
    record_audit(db, principal, "member_account.reactivated", "user_account", str(user.id), {"email": user.email})
    db.commit()
    return MemberAccountActionOut(account=_account_out(db, user, runtime),
                                  message="The account is active again. They can sign in as before.")


@router.post("/members/{member_id}/resend-verification", response_model=MemberAccountActionOut)
def resend_member_verification(member_id: UUID, principal: CurrentPrincipal = Depends(require_admin),
                               db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime),
                               auth: AuthService = Depends(get_auth_service)) -> MemberAccountActionOut:
    user = _account_target(db, member_id)
    if user.email_verified_at is not None:
        raise HTTPException(status_code=409, detail="That email address is already verified.")
    delivery = auth.send_verification(user)
    record_audit(db, principal, "member_account.verification_resent", "user_account", str(user.id),
                 {"email": user.email, "delivery": delivery.status})
    db.commit()
    (delivery,) = auth.deliver_now(delivery)
    return MemberAccountActionOut(
        account=_account_out(db, user, runtime),
        delivery=DeliveryOut(kind=delivery.kind, status=delivery.status, detail=delivery.detail),
        message="A fresh verification email has been sent.",
    )


@router.post("/members/{member_id}/send-password-reset", response_model=MemberAccountActionOut)
def send_member_password_reset(member_id: UUID, principal: CurrentPrincipal = Depends(require_admin),
                               db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime),
                               auth: AuthService = Depends(get_auth_service)) -> MemberAccountActionOut:
    """Send the member the ordinary reset link. An administrator never sets or
    sees a password: only the person holding that mailbox can choose one."""
    user = _account_target(db, member_id)
    delivery = auth.request_password_reset(user.email, portal=PORTAL_MEMBER)
    if delivery is None:
        raise HTTPException(status_code=409, detail="That account cannot receive a reset link.")
    record_audit(db, principal, "member_account.password_reset_sent", "user_account", str(user.id),
                 {"email": user.email, "delivery": delivery.status})
    db.commit()
    (delivery,) = auth.deliver_now(delivery)
    return MemberAccountActionOut(
        account=_account_out(db, user, runtime),
        delivery=DeliveryOut(kind=delivery.kind, status=delivery.status, detail=delivery.detail),
        message="A password-reset link has been emailed to the member.",
    )
