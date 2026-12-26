"""Admin Companion -> Settings -> Advanced: AI Monitoring, Retrieval
Diagnostics, Safety Analytics, Provider Status and Audit.

Operational information only. No API keys, no vector internals beyond the
model name and chunk counts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session, selectinload

from app.admin import provider_checks
from app.admin.audit import record_audit
from app.admin.companion_routes import people_for, summary_out
from app.admin.knowledge_routes import hit_out
from app.admin.models import AdminAuditEntry
from app.admin.schemas import (
    AiMonitoringOut,
    AuditEntryOut,
    AuditPage,
    DiagnosticHitOut,
    DiagnosticQueryIn,
    PreviewChoiceOut,
    PreviewIn,
    PreviewOptionsOut,
    PreviewOut,
    ProviderStatusOut,
    ReadinessOut,
    RetrievalDiagnosticsOut,
    SafetyAnalyticsOut,
    SampleQuestionOut,
    TraceRowOut,
)
from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin
from app.companion import preview as sprout_preview
from app.companion.models import CompanionConversation, CompanionMessage, CompanionPolicyDecision
from app.companion.providers.llm import DataClassification, leaves_veye
from app.companion.routes import get_companion_service
from app.companion.service import CompanionService
from app.companion.settings import get_or_create_settings
from app.core.config import Settings, reveal
from app.core.rate_limit import RateLimiter, client_address
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.knowledge.samples import SAMPLE_QUESTIONS
from app.knowledge.service import SEARCH_FAILED, IndexNotReady, KnowledgeService
from app.observability.models import AiTraceEvent
from app.observability.retention import CHOICES, read_retention, write_retention
from app.companion import retention as conversation_retention

router = APIRouter(prefix="/api/v1/admin/companion/advanced", tags=["admin-advanced"], dependencies=[Depends(require_admin)])


def trace_row(event: AiTraceEvent) -> TraceRowOut:
    return TraceRowOut(
        trace_id=event.trace_id, created_at=event.created_at, member_ref=event.member_ref, session_ref=event.session_ref,
        conversation_id=event.conversation_id, provider=event.provider, model=event.model, latency_ms=event.latency_ms,
        input_tokens=event.input_tokens, output_tokens=event.output_tokens, policy_outcome=event.policy_outcome,
        policy_category=event.policy_category, safety_result=event.safety_result, retrieval_count=event.retrieval_count,
        top_retrieval_score=event.top_retrieval_score, feedback=event.feedback, error_category=event.error_category,
        exporters=event.exporters, is_synthetic=event.is_synthetic,
    )


def _count_by(rows, attr: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        key = getattr(row, attr) or "none"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


@router.get("/ai-monitoring", response_model=AiMonitoringOut)
def ai_monitoring(days: int = Query(default=30, ge=1, le=365), whose: str = Query(default="all", pattern="^(all|members|test)$"), db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> AiMonitoringOut:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    # The figures need seven small columns, not every row's masked payload
    # JSON: up to a year of traces was loaded whole on each visit.
    everyone = dict(db.query(AiTraceEvent.is_synthetic, func.count(AiTraceEvent.id)).filter(AiTraceEvent.created_at >= since)
                    .group_by(AiTraceEvent.is_synthetic).tuples().all())
    # Rows from before anybody recorded it belong to neither.
    of = [AiTraceEvent.created_at >= since] + ([AiTraceEvent.is_synthetic.is_(whose == "test")] if whose != "all" else [])
    events = (db.query(AiTraceEvent.provider, AiTraceEvent.error_category, AiTraceEvent.policy_outcome, AiTraceEvent.latency_ms,
                       AiTraceEvent.input_tokens, AiTraceEvent.output_tokens, AiTraceEvent.feedback)
              .filter(*of).all())
    recent = db.query(AiTraceEvent).filter(*of).order_by(AiTraceEvent.created_at.desc()).limit(50).all()
    answered = [e for e in events if e.provider and e.error_category is None and e.policy_outcome == "allow"]
    latencies = sorted(e.latency_ms for e in answered)
    p95 = latencies[min(len(latencies) - 1, int(round(0.95 * (len(latencies) - 1))))] if latencies else None
    return AiMonitoringOut(
        window_days=days, whose=whose, counts={"members": everyone.get(False, 0), "test": everyone.get(True, 0), "not_recorded": everyone.get(None, 0)},
        traces=len(events), answered=len(answered), failed=sum(1 for e in events if e.error_category),
        simulated=sum(1 for e in answered if e.provider == "mock"),
        average_latency_ms=int(sum(latencies) / len(latencies)) if latencies else None, p95_latency_ms=p95,
        input_tokens=sum(e.input_tokens or 0 for e in events), output_tokens=sum(e.output_tokens or 0 for e in events),
        by_provider=_count_by(answered, "provider"), by_outcome=_count_by(events, "policy_outcome"),
        by_error=_count_by([e for e in events if e.error_category], "error_category"), feedback=_count_by([e for e in events if e.feedback], "feedback"),
        telemetry=runtime.telemetry.describe(), langfuse_status=runtime.langfuse_status, recent=[trace_row(e) for e in recent],
    )


class RetentionChoice(BaseModel):
    days: int
    label: str


class TraceRetentionOut(BaseModel):
    days: int
    label: str
    choices: list[RetentionChoice]
    updated_at: datetime | None
    updated_by: str | None


class TraceRetentionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int


def _retention_out(db: Session) -> TraceRetentionOut:
    days, at, by = read_retention(db)
    return TraceRetentionOut(days=days, label=CHOICES[days], choices=[RetentionChoice(days=d, label=l) for d, l in CHOICES.items()],
                             updated_at=at, updated_by=by)


@router.get("/ai-monitoring/retention", response_model=TraceRetentionOut)
def trace_retention(db: Session = Depends(get_db)) -> TraceRetentionOut:
    """How long trace logs are kept. Changed here, never deleted from here:
    there is no route that removes traces on demand (owner, 24 Dec 2026)."""
    return _retention_out(db)


@router.put("/ai-monitoring/retention", response_model=TraceRetentionOut)
def set_trace_retention(payload: TraceRetentionIn, principal: CurrentPrincipal = Depends(require_admin),
                        db: Session = Depends(get_db)) -> TraceRetentionOut:
    if payload.days not in CHOICES:
        raise HTTPException(status_code=422, detail="Choose 1 month, 3 months, 6 months or 1 year.")
    before, _, _ = read_retention(db)
    write_retention(db, payload.days, by=principal.display_name)
    record_audit(db, principal, "ai_trace_retention.set", "product_setting", "ai_trace_retention_days",
                 {"days": payload.days, "previous_days": before})
    db.commit()
    return _retention_out(db)


class ConversationRetentionChoice(BaseModel):
    keep: str | int
    label: str


class ConversationRetentionOut(BaseModel):
    keep: str | int
    label: str
    choices: list[ConversationRetentionChoice]
    updated_at: datetime | None
    updated_by: str | None


class ConversationRetentionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # "until_account_deleted", or 30, 90, 180 or 365 (days since last used).
    keep: str | int


def _conversation_retention_out(db: Session) -> ConversationRetentionOut:
    keep, at, by = conversation_retention.read_retention(db)
    return ConversationRetentionOut(keep=keep, label=conversation_retention.CHOICES[keep],
                                    choices=[ConversationRetentionChoice(keep=k, label=l) for k, l in conversation_retention.CHOICES.items()],
                                    updated_at=at, updated_by=by)


@router.get("/conversation-retention", response_model=ConversationRetentionOut)
def sprout_conversation_retention(db: Session = Depends(get_db)) -> ConversationRetentionOut:
    """How long Sprout conversations are kept. There is no route that
    deletes a conversation on demand (owner, 24 Dec 2026)."""
    return _conversation_retention_out(db)


@router.put("/conversation-retention", response_model=ConversationRetentionOut)
def set_sprout_conversation_retention(payload: ConversationRetentionIn, principal: CurrentPrincipal = Depends(require_admin),
                                      db: Session = Depends(get_db)) -> ConversationRetentionOut:
    if not conversation_retention.valid(payload.keep):
        raise HTTPException(status_code=422, detail="Choose until the account is deleted, 1 month, 3 months, 6 months or 1 year.")
    before, _, _ = conversation_retention.read_retention(db)
    conversation_retention.write_retention(db, payload.keep, by=principal.display_name)
    record_audit(db, principal, "conversation_retention.set", "product_setting", conversation_retention.RETENTION_KEY,
                 {"keep": payload.keep, "previous": before})
    db.commit()
    return _conversation_retention_out(db)


@router.get("/retrieval-diagnostics", response_model=RetrievalDiagnosticsOut)
def retrieval_diagnostics(db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> RetrievalDiagnosticsOut:
    service = KnowledgeService(db, runtime.object_store, runtime.embeddings)
    events = (db.query(AiTraceEvent).filter(AiTraceEvent.policy_outcome == "allow")
              .order_by(AiTraceEvent.created_at.desc()).limit(50).all())
    scores = [e.top_retrieval_score for e in events if e.top_retrieval_score is not None]
    return RetrievalDiagnosticsOut(
        index=service.index_stats(), recent=[trace_row(e) for e in events],
        average_top_score=round(sum(scores) / len(scores), 4) if scores else None,
        empty_retrievals=sum(1 for e in events if e.retrieval_count == 0),
        samples=[SampleQuestionOut(key=key, question=question) for key, question in SAMPLE_QUESTIONS.items()],
    )


@router.post("/retrieval-diagnostics/query", response_model=list[DiagnosticHitOut])
def retrieval_query(payload: DiagnosticQueryIn, db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> list[DiagnosticHitOut]:
    """What the approved index gives for a question, and which of it Sprout
    would be given. Administrator text only, never member data."""
    service = KnowledgeService(db, runtime.object_store, runtime.embeddings)
    if payload.sample is not None and payload.sample not in SAMPLE_QUESTIONS:
        raise HTTPException(status_code=422, detail="Choose one of the sample questions.")
    question = SAMPLE_QUESTIONS[payload.sample] if payload.sample is not None else payload.query.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Type a question, or choose a sample one.")
    # What was typed is not known to be an administrator's own test words, so
    # an outside provider is asked as if it were a member's: it refuses unless
    # the deployment is cleared. The sample questions are the server's.
    classification = DataClassification.GENERAL if payload.sample is not None else DataClassification.REAL_MEMBER
    try:
        hits = service.search(question, scopes=payload.scopes or None, limit=payload.limit, classification=classification)
    except SEARCH_FAILED as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return [hit_out(hit) for hit in hits]


@router.get("/safety-analytics", response_model=SafetyAnalyticsOut)
def safety_analytics(days: int = Query(default=30, ge=1, le=365), db: Session = Depends(get_db)) -> SafetyAnalyticsOut:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    # Only the columns that are counted: not every decision and every reply
    # Sprout wrote in the window, loaded whole.
    decisions = (db.query(CompanionPolicyDecision.outcome, CompanionPolicyDecision.category)
                 .filter(CompanionPolicyDecision.created_at >= since).all())
    replies = (db.query(CompanionMessage.safety_result)
               .filter(CompanionMessage.role == "sprout", CompanionMessage.created_at >= since).all())
    escalated = (db.query(CompanionConversation)
                 .options(selectinload(CompanionConversation.messages).selectinload(CompanionMessage.feedback))
                 .filter(CompanionConversation.flagged.is_(True)).order_by(CompanionConversation.last_message_at.desc()).limit(50).all())
    people = people_for(db, (c.member_id for c in escalated))
    return SafetyAnalyticsOut(
        window_days=days, decisions_by_outcome=_count_by(decisions, "outcome"), decisions_by_category=_count_by(decisions, "category"),
        safety_results=_count_by(replies, "safety_result"), escalations=[summary_out(db, c, people) for c in escalated],
        policy_version=str(get_or_create_settings(db).policy.get("version", "")),
    )


def _auth_status(runtime: Runtime, settings: Settings) -> dict:
    """What actually authenticates people, and what still guards them.

    The split matters more than either half: Identity Platform proves who
    somebody is, and every authorization decision — the member profile, the
    administrator boolean, the portal cookie, the session revocation — stays
    in this API whichever provider is in use. The console should be able to
    show that, not a sentence someone wrote once.
    """
    identity = runtime.identity
    return {
        "provider": runtime.auth_provider.name if identity is None else identity.name,
        "sessions": "VEYE server-side, one HttpOnly cookie per portal",
        "authorization": "VEYE (member_id, admin_access, portal isolation)",
        "production_provider": "Google Cloud Identity Platform",
        "identity_verifier": "connected" if identity is not None else "not configured",
        "admin_mfa_required": settings.admin_mfa_required,
        "admin_accepted_second_factors": ", ".join(sorted(settings.admin_second_factors)) or "(none)",
    } | ({} if identity is None else identity.describe())


def _email_status(runtime: Runtime, settings: Settings) -> dict:
    """Derived from what is actually configured.

    This used to say "development / undecided" whatever was running, which
    stopped being true the moment a real relay was configured — a console that
    misreports its own transport is worse than one that says nothing. The
    provider's own describe() never contains the password.
    """
    described = runtime.email.describe()
    live = runtime.email.name == "smtp"
    return described | {
        "mode": "production" if live else "development",
        "production_transport": "Google Workspace SMTP (smtp.gmail.com:587, STARTTLS)",
        "production_ready": live,
        "reply_to_configured": bool(settings.email_reply_to),
        "environment_footer": "suppressed" if settings.is_production else "marks the message as non-production",
    }


def _embeddings_status(db: Session, runtime: Runtime) -> dict:
    """And whether what it searches is all there, when it is not."""
    described = runtime.embeddings.describe()
    missing = KnowledgeService(db, runtime.object_store, runtime.embeddings).not_searchable() if described["configured"] else []
    return described | ({"index_warning": IndexNotReady(runtime.embeddings.index, missing).detail} if missing else {})


@router.get("/provider-status", response_model=ProviderStatusOut)
def provider_status(db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> ProviderStatusOut:
    bind = db.get_bind()
    database = {"dialect": bind.dialect.name, "pgvector": None}
    if bind.dialect.name == "postgresql":
        version = db.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
        database["pgvector"] = version or "not installed"
    settings = runtime.settings
    return ProviderStatusOut(
        environment=settings.environment, readiness=ReadinessOut(**provider_checks.readiness(db, runtime)),
        auth_provider=_auth_status(runtime, settings),
        email=_email_status(runtime, settings),
        llm=runtime.llm.describe(), embeddings=_embeddings_status(db, runtime),
        object_store=runtime.object_store.describe() | {"production_target": "Google Cloud Storage"},
        telemetry=runtime.telemetry.describe(),
        langfuse={"status": runtime.langfuse_status, "enabled": settings.langfuse_enabled, "base_url": settings.langfuse_base_url if settings.langfuse_enabled else None,
                  "keys_present": bool(settings.langfuse_public_key and reveal(settings.langfuse_secret_key))},
        database=database,
    )


@router.post("/provider-status/test", response_model=ReadinessOut)
def test_providers(request: Request, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
                   runtime: Runtime = Depends(get_runtime)) -> ReadinessOut:
    """Ask the configured providers a question of VEYE's own, step by step.
    Costs up to two short model calls with a real provider, so it is limited,
    and one test at a time."""
    if (wait := provider_checks.just_tested(db)) is not None:
        raise HTTPException(status_code=429, detail="This was tested a moment ago. The result is on this page.", headers={"Retry-After": str(wait)})
    RateLimiter(db).enforce("provider_test", subject=str(principal.user_id))
    started = record_audit(db, principal, provider_checks.TESTED, "ai_provider", None, {"started": True})
    db.commit()     # so that a second press meanwhile finds it
    report = provider_checks.run(db, runtime)
    started.details = report.details()
    db.commit()
    return ReadinessOut(**provider_checks.readiness(db, runtime))


@router.get("/preview", response_model=PreviewOptionsOut)
def preview_options(runtime: Runtime = Depends(get_runtime)) -> PreviewOptionsOut:
    outside = [p.describe() for p in (runtime.llm, runtime.embeddings) if leaves_veye(p)]
    return PreviewOptionsOut(
        personas=[PreviewChoiceOut(key=key, label=p.label, describes=p.describes) for key, p in sprout_preview.PERSONAS.items()],
        questions=[PreviewChoiceOut(key=key, label=question) for key, question in sprout_preview.QUESTIONS.items()],
        typed_refused=any(d.get("backend") == "developer" or not d.get("member_data_cleared") for d in outside),
        simulated=not leaves_veye(runtime.llm))


@router.post("/preview", response_model=PreviewOut)
def preview(payload: PreviewIn, request: Request, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
            runtime: Runtime = Depends(get_runtime), companion: CompanionService = Depends(get_companion_service)) -> PreviewOut:
    """What Sprout would say to a made-up member, with the settings as saved.
    Nothing is stored but who tried it and how it ended."""
    if payload.persona not in sprout_preview.PERSONAS:
        raise HTTPException(status_code=422, detail="Choose one of the made-up members.")
    typed = " ".join((payload.typed or "").split())
    if bool(typed) == (payload.question is not None) or (payload.question is not None and payload.question not in sprout_preview.QUESTIONS):
        raise HTTPException(status_code=422, detail="Choose one of the questions, or type one.")
    RateLimiter(db).enforce("sprout_preview", subject=str(principal.user_id), address=client_address(request))
    shown = sprout_preview.preview(db, runtime, companion, persona=payload.persona, question=typed or sprout_preview.QUESTIONS[payload.question], typed=bool(typed))
    record_audit(db, principal, "sprout.previewed", "companion_settings", "1",
                 {"persona": payload.persona, "question": payload.question or "typed", "outcome": shown.outcome, "provider": shown.provider})
    db.commit()
    return PreviewOut(**vars(shown))


# The console's record, by area (owner, 26 Dec 2026: the whole log lives under
# Settings; Sprout's own actions are also shown on their own under Companion).
AUDIT_AREAS: dict[str, tuple[str, ...]] = {
    "companion": ("knowledge_source.", "knowledge_document.", "conversation.", "feedback.", "guided_flow.", "sprout.",
                  "daily_tip.", "ai_trace_retention.", "conversation_retention."),
    "members": ("member.", "member_account.", "member_invitation.", "health.", "health_permission.", "prospect.", "erasure.", "account."),
    "content": ("content.", "care.", "fitness."),
    "requests": ("requests.",),
    "settings": ("settings.",),
    "administrators": ("administrator.",),
}


def _in_area(area: str):
    prefixes = AUDIT_AREAS[area]
    clauses = [AdminAuditEntry.action.startswith(prefix) for prefix in prefixes]
    if area == "companion":    # Companion settings are recorded as settings.updated on companion_settings
        clauses.append((AdminAuditEntry.action == "settings.updated") & (AdminAuditEntry.entity_type == "companion_settings"))
    if area == "settings":     # ...and so are not the console's own settings
        return or_(*clauses) & ~((AdminAuditEntry.action == "settings.updated") & (AdminAuditEntry.entity_type == "companion_settings"))
    return or_(*clauses)


@router.get("/audit", response_model=AuditPage)
def audit(
    limit: int = Query(default=100, ge=1, le=500),
    page: int = Query(default=1, ge=1),
    area: str = Query(default="all", pattern="^(all|companion|members|content|requests|settings|administrators)$"),
    db: Session = Depends(get_db),
) -> AuditPage:
    """Return one window of the audit log, and the size of the whole log.

    `total` is counted rather than inferred from the window: a screen that only
    receives rows cannot tell a full page from the end of the log, which is how
    a hundred-entry cap came to be rendered as if it were everything.
    """
    where = [] if area == "all" else [_in_area(area)]
    total = db.query(func.count(AdminAuditEntry.id)).filter(*where).scalar() or 0
    rows = (db.query(AdminAuditEntry).filter(*where)
            .order_by(AdminAuditEntry.created_at.desc(), AdminAuditEntry.id.desc())
            .offset((page - 1) * limit).limit(limit).all())
    return AuditPage(
        rows=[AuditEntryOut(id=r.id, actor_name=r.actor_name, action=r.action, entity_type=r.entity_type,
                            entity_id=r.entity_id, details=r.details, created_at=r.created_at) for r in rows],
        total=total, page=page, page_size=limit,
    )
