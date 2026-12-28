"""The console's AI usage screen (Companion -> Settings -> Advanced)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin
from app.companion.providers.google_backend import PRICES, PRICES_READ
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.usage import limits, meter, report
from app.usage.models import AiMemberLimit

router = APIRouter(prefix="/api/v1/admin/companion/usage", tags=["admin-ai-usage"], dependencies=[Depends(require_admin)])

Messages = Annotated[int, Field(ge=1, le=limits.MOST_MESSAGES)]


class AmountOut(BaseModel):
    cost_usd: float
    answers: int
    calls: int
    failed_calls: int
    unreported_calls: int
    unpriced_calls: int
    stand_in_calls: int


class ModelUseOut(BaseModel):
    provider: str
    model: str
    stand_in: bool
    calls: int
    failed_calls: int
    input_tokens: int
    output_tokens: int
    unreported_calls: int
    unpriced_calls: int
    cost_usd: float


class PurposeOut(BaseModel):
    key: str
    label: str
    describes: str
    calls: int
    failed_calls: int
    unreported_calls: int
    unpriced_calls: int
    cost_usd: float
    models: list[ModelUseOut]


class PeriodOut(BaseModel):
    start: date
    end: date
    before_start: date
    before_end: date
    now: AmountOut
    # None: nothing was being counted for all of it, so there is no comparison.
    before: AmountOut | None
    purposes: list[PurposeOut]


class DayOut(BaseModel):
    day: date
    cost_usd: float
    answers: int
    unpriced_calls: int


class LimitsOut(BaseModel):
    dollars_a_day: float | None
    messages_a_day: int | None
    # Of today's cost, what counts towards the first.
    dollars_today: float
    all_spent: bool
    member_reads: str
    updated_at: datetime | None
    updated_by: str | None


class PriceChangeOut(BaseModel):
    model: str
    on: date
    times: float


class UsageOut(BaseModel):
    today: date
    counting_since: date | None
    # What answers members now: a model, the built-in stand-in, or nothing.
    answers_with: Literal["model", "stand_in", "not_set_up"]
    model: str | None
    prices_read: date
    price_changes: list[PriceChangeOut]
    periods: dict[str, PeriodOut]
    days: list[DayOut]
    limits: LimitsOut


class MemberUseOut(BaseModel):
    member_id: UUID
    name: str
    email: str
    archived: bool
    answers: int
    cost_usd: float
    unpriced_calls: int
    share: float | None
    last_used: date | None
    own_limit: bool
    messages_a_day: int | None


class MemberUsePage(BaseModel):
    rows: list[MemberUseOut]
    total: int
    page: int
    page_size: int
    total_usd: float
    rest_usd: float


class LimitsIn(BaseModel):
    """Empty (null) is no limit. Nought is refused: switching Sprout off is a
    switch of its own, and says so to members."""
    model_config = ConfigDict(extra="forbid")
    dollars_a_day: Annotated[float, Field(ge=0.01, le=limits.MOST_DOLLARS, allow_inf_nan=False)] | None
    messages_a_day: Messages | None


class MemberLimitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages_a_day: Messages | None


def _limits_out(db: Session) -> LimitsOut:
    now = limits.read(db)
    return LimitsOut(dollars_a_day=now.dollars_a_day, messages_a_day=now.messages_a_day, dollars_today=limits.dollars_today(db),
                     all_spent=limits.all_spent(db, now), member_reads=limits.LIMIT_REACHED, updated_at=now.updated_at, updated_by=now.updated_by)


def _answers_with(runtime: Runtime) -> Literal["model", "stand_in", "not_set_up"]:
    if runtime.llm.name == meter.STAND_IN:
        return "stand_in"
    return "model" if runtime.llm.describe().get("configured", True) else "not_set_up"


@router.get("", response_model=UsageOut)
def usage(db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> UsageOut:
    today, since = meter.today(), report.counting_since(db)
    periods = {}
    for key in report.PERIODS:
        p = report.period(key, today)
        before = report.amount(db, p.before_start, p.before_end) if since is not None and since <= p.before_start else None
        periods[key] = PeriodOut(
            start=p.start, end=p.end, before_start=p.before_start, before_end=p.before_end, now=AmountOut(**vars(report.amount(db, p.start, p.end))),
            before=AmountOut(**vars(before)) if before is not None else None, purposes=[PurposeOut(**row) for row in report.by_purpose(db, p.start, p.end)])
    in_use = {m.model for p in periods.values() for row in p.purposes for m in row.models} | {str(getattr(runtime.llm, "model", ""))}
    return UsageOut(
        today=today, counting_since=since, answers_with=_answers_with(runtime), model=getattr(runtime.llm, "model", None), prices_read=PRICES_READ,
        price_changes=[PriceChangeOut(**change) for change in report.price_changes(in_use & set(PRICES), today)], periods=periods,
        days=[DayOut(**day) for day in report.by_day(db, today - timedelta(days=29), today)], limits=_limits_out(db))


@router.get("/members", response_model=MemberUsePage)
def members(period: Literal["month", "today", "last_30_days"] = "month", q: str = Query(default="", max_length=120), page: int = Query(default=1, ge=1, le=100_000),
            page_size: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> MemberUsePage:
    return MemberUsePage(**report.members(db, report.period(period, meter.today()), q=q, page=page, page_size=page_size))


@router.put("/limits", response_model=LimitsOut)
def set_limits(payload: LimitsIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> LimitsOut:
    before = limits.read(db)
    dollars = round(payload.dollars_a_day, 2) if payload.dollars_a_day is not None else None
    if (before.dollars_a_day, before.messages_a_day) != (dollars, payload.messages_a_day):
        limits.write(db, dollars_a_day=dollars, messages_a_day=payload.messages_a_day, by=principal.display_name)
        record_audit(db, principal, "ai_usage.limits_changed", "product_setting", limits.LIMITS_KEY,
                     {"dollars_a_day": _said(dollars), "messages_a_day": _said(payload.messages_a_day),
                      "dollars_a_day_before": _said(before.dollars_a_day), "messages_a_day_before": _said(before.messages_a_day)})
        db.commit()
    return _limits_out(db)


@router.put("/members/{member_id}/limit", status_code=204)
def set_member_limit(member_id: UUID, payload: MemberLimitIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """This member's own number, instead of everyone's; empty is no limit for them."""
    _member(db, member_id)
    row = db.get(AiMemberLimit, member_id)
    before = "the same as everyone" if row is None else _said(row.messages_a_day)
    if row is None:
        db.add(AiMemberLimit(member_id=member_id, messages_a_day=payload.messages_a_day, updated_by=principal.display_name))
    else:
        row.messages_a_day, row.updated_by = payload.messages_a_day, principal.display_name
    _record(db, principal, member_id, before, _said(payload.messages_a_day))


@router.delete("/members/{member_id}/limit", status_code=204)
def clear_member_limit(member_id: UUID, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """Back to whatever everyone has."""
    _member(db, member_id)
    row = db.get(AiMemberLimit, member_id)
    if row is not None:
        before = _said(row.messages_a_day)
        db.delete(row)
        _record(db, principal, member_id, before, "the same as everyone")


def _said(value: float | int | None) -> str:
    return "no limit" if value is None else str(value)


def _record(db: Session, principal: CurrentPrincipal, member_id: UUID, before: str, after: str) -> None:
    if before != after:
        record_audit(db, principal, "ai_usage.member_limit_changed", "member", str(member_id), {"messages_a_day": after, "messages_a_day_before": before})
    db.commit()


def _member(db: Session, member_id: UUID) -> None:
    if report.member_exists(db, member_id) is None:
        raise HTTPException(status_code=404, detail="That member was not found.")
