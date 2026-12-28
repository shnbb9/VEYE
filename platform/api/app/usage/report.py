"""What the AI usage screen shows, worked out from the daily totals.

An amount and nothing else: who used Sprout how much is not health information,
so it is not held back by a member's sharing choice, and nothing that is held
back by it is shown beside it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.auth.models import UserAccount
from app.companion.providers.google_backend import PRICES
from app.members.models import Member
from app.usage import meter
from app.usage.models import AiMemberLimit, AiUsageDay

TODAY, MONTH, LAST_30 = "today", "month", "last_30_days"
PERIODS = (MONTH, TODAY, LAST_30)

_ANSWERS = func.sum(case((AiUsageDay.purpose == meter.CHAT, AiUsageDay.calls - AiUsageDay.failed_calls), else_=0))
_COST = func.sum(AiUsageDay.estimated_cost_usd)
_UNPRICED = func.sum(AiUsageDay.unpriced_calls)


@dataclass(frozen=True)
class Period:
    """`start` to `end`, both included, and what it is compared with."""
    key: str
    start: date
    end: date
    before_start: date
    before_end: date


def period(key: str, today: date) -> Period:
    if key == TODAY:
        return Period(key, today, today, today - timedelta(days=1), today - timedelta(days=1))
    if key == LAST_30:
        return Period(key, today - timedelta(days=29), today, today - timedelta(days=59), today - timedelta(days=30))
    # This month so far, beside as many days of the month before.
    first = today.replace(day=1)
    last_of_before = first - timedelta(days=1)
    first_of_before = last_of_before.replace(day=1)
    return Period(key, first, today, first_of_before, min(first_of_before + (today - first), last_of_before))


@dataclass(frozen=True)
class Amount:
    cost_usd: float = 0.0
    answers: int = 0
    calls: int = 0
    failed_calls: int = 0
    unreported_calls: int = 0
    unpriced_calls: int = 0
    stand_in_calls: int = 0


def amount(db: Session, start: date, end: date) -> Amount:
    row = db.query(_COST, _ANSWERS, func.sum(AiUsageDay.calls), func.sum(AiUsageDay.failed_calls), func.sum(AiUsageDay.unreported_calls),
                   _UNPRICED, func.sum(case((AiUsageDay.provider == meter.STAND_IN, AiUsageDay.calls), else_=0))
                   ).filter(AiUsageDay.day.between(start, end)).one()
    return Amount(float(row[0] or 0.0), *(int(value or 0) for value in row[1:]))


def counting_since(db: Session) -> date | None:
    return db.query(func.min(AiUsageDay.day)).scalar()


def by_day(db: Session, start: date, end: date) -> list[dict]:
    """Every day, the ones with nothing too."""
    found = {day: (float(cost or 0.0), int(answers or 0), int(unpriced or 0)) for day, cost, answers, unpriced in
             db.query(AiUsageDay.day, _COST, _ANSWERS, _UNPRICED).filter(AiUsageDay.day.between(start, end)).group_by(AiUsageDay.day)}
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return [{"day": day, "cost_usd": cost, "answers": answers, "unpriced_calls": unpriced}
            for day in days for cost, answers, unpriced in [found.get(day, (0.0, 0, 0))]]


def by_purpose(db: Session, start: date, end: date) -> list[dict]:
    """What it was for, the dearest first, with the models that did it."""
    rows = (db.query(AiUsageDay.purpose, AiUsageDay.provider, AiUsageDay.model, func.sum(AiUsageDay.calls), func.sum(AiUsageDay.failed_calls),
                     func.sum(AiUsageDay.input_tokens), func.sum(AiUsageDay.output_tokens), func.sum(AiUsageDay.unreported_calls), _COST, _UNPRICED)
            .filter(AiUsageDay.day.between(start, end)).group_by(AiUsageDay.purpose, AiUsageDay.provider, AiUsageDay.model)
            .order_by(AiUsageDay.provider, AiUsageDay.model).all())
    found: dict[str, dict] = {}
    for purpose, provider, model, calls, failed, read, wrote, unreported, cost, unpriced in rows:
        label, describes = meter.PURPOSES.get(purpose, meter.PURPOSES[meter.OTHER])
        total = found.setdefault(purpose, {"key": purpose, "label": label, "describes": describes, "calls": 0, "failed_calls": 0,
                                           "unreported_calls": 0, "unpriced_calls": 0, "cost_usd": 0.0, "models": []})
        for name, value in (("calls", calls), ("failed_calls", failed), ("unreported_calls", unreported), ("unpriced_calls", unpriced)):
            total[name] += int(value or 0)
        total["cost_usd"] += float(cost or 0.0)
        total["models"].append({"provider": provider, "model": model, "stand_in": provider == meter.STAND_IN, "calls": int(calls), "failed_calls": int(failed),
                                "input_tokens": int(read), "output_tokens": int(wrote), "unreported_calls": int(unreported),
                                "unpriced_calls": int(unpriced), "cost_usd": float(cost or 0.0)})
    return sorted(found.values(), key=lambda row: (-row["cost_usd"], -row["calls"], row["label"]))


def _named(q: str):
    """The same people a search of the member directory would find: by either
    name, the whole name, or the address."""
    needle = q.strip().lower()
    whole = func.lower(UserAccount.first_name + " " + UserAccount.last_name)
    return or_(*(column.contains(needle, autoescape=True) for column in
                 (whole, func.lower(UserAccount.email), func.lower(Member.display_name), func.lower(Member.email))))


def members(db: Session, chosen: Period, *, q: str, page: int, page_size: int) -> dict:
    """Who used how much, the dearest first. Somebody who has asked to be
    deleted is not named any more, though their amounts have not been moved
    yet; what is not listed is `rest_usd`, so the parts add up to the total."""
    used = (select(AiUsageDay.member_id.label("member_id"), _COST.label("cost"), _ANSWERS.label("answers"), _UNPRICED.label("unpriced"),
                   func.max(AiUsageDay.day).label("last_day"))
            .where(AiUsageDay.day.between(chosen.start, chosen.end), AiUsageDay.member_id.is_not(None))
            .group_by(AiUsageDay.member_id).subquery())
    cost = func.coalesce(used.c.cost, 0.0)
    here = Member.erasure_requested_at.is_(None)
    query = (db.query(Member, UserAccount, cost, func.coalesce(used.c.answers, 0), func.coalesce(used.c.unpriced, 0), used.c.last_day, AiMemberLimit)
             .outerjoin(UserAccount, UserAccount.member_id == Member.id).outerjoin(used, used.c.member_id == Member.id)
             .outerjoin(AiMemberLimit, AiMemberLimit.member_id == Member.id).filter(here))
    # Everybody who used it, or has a limit of their own. A search finds
    # anybody, so that a limit can be given before there is any use.
    query = query.filter(_named(q)) if q.strip() else query.filter(or_(used.c.member_id.is_not(None), AiMemberLimit.member_id.is_not(None)))
    total = query.count()
    rows = (query.order_by(cost.desc(), func.coalesce(used.c.answers, 0).desc(), Member.display_name, Member.id)
            .offset((page - 1) * page_size).limit(page_size).all())
    everything = amount(db, chosen.start, chosen.end).cost_usd
    listed = float(db.query(func.sum(used.c.cost)).join(Member, and_(Member.id == used.c.member_id, here)).scalar() or 0.0)
    return {"rows": [_member_row(row, everything) for row in rows], "total": total, "page": page, "page_size": page_size,
            "total_usd": everything, "rest_usd": max(0.0, round(everything - listed, 8))}


def _member_row(row, everything: float) -> dict:
    member, user, cost, answers, unpriced, last_day, own = row
    return {"member_id": member.id, "name": user.display_name if user is not None else member.display_name, "email": user.email if user is not None else member.email,
            "archived": member.archived_at is not None, "answers": int(answers), "cost_usd": float(cost), "unpriced_calls": int(unpriced),
            "share": float(cost) / everything if everything > 0 else None, "last_used": last_day,
            "own_limit": own is not None, "messages_a_day": own.messages_a_day if own is not None else None}


def price_changes(models: set[str], today: date) -> list[dict]:
    """A published price that changes soon or changed lately, because a cost is
    not comparable across it."""
    changes = []
    for model in sorted(models):
        listed = PRICES.get(model, ())
        for (_, read, wrote), (since, read_now, wrote_now) in zip(listed, listed[1:], strict=False):
            if today - timedelta(days=60) <= since <= today + timedelta(days=31):
                changes.append({"model": model, "on": since, "times": round((read_now + wrote_now) / (read + wrote), 2)})
    return changes


def member_exists(db: Session, member_id: UUID) -> Member | None:
    member = db.get(Member, member_id)
    return member if member is not None and member.erasure_requested_at is None else None
