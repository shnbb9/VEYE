"""How much Sprout may be used in a day, if anybody has said (owner, 28 Dec
2026: "no limit for now"). Nothing here is set unless an administrator sets it.

Two numbers, each optional: dollars a day for all of Sprout together, and
messages a day for each member, which one member may have their own of. Both are
read from the meter's totals, so a limit can be passed by what was being
answered at that moment. Days are UTC, as the totals are.

A limit is only about what a model would write. It is looked at after the
policy gate, where every message that has fixed words has already been answered
with them: somebody who may not be safe is never told to come back tomorrow.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.product_settings.models import ProductSetting
from app.usage import meter
from app.usage.models import AiMemberLimit, AiUsageDay

LIMITS_KEY = "ai_usage_limits"
MOST_DOLLARS, MOST_MESSAGES = 10_000, 10_000

# The one sentence a member reads, whichever limit it was.
LIMIT_REACHED = ("I've answered as much as I can for today, and I'd love to pick this up with you tomorrow. "
                 "Everything else in Veye is here for you in the meantime.")


@dataclass(frozen=True)
class Limits:
    dollars_a_day: float | None = None
    messages_a_day: int | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None


def _number(value) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def read(db: Session) -> Limits:
    row = db.get(ProductSetting, LIMITS_KEY)
    if row is None:
        return Limits()
    value = row.value or {}
    messages = _number(value.get("messages_a_day"))
    return Limits(_number(value.get("dollars_a_day")), int(messages) if messages else None, row.updated_at, row.updated_by)


def write(db: Session, *, dollars_a_day: float | None, messages_a_day: int | None, by: str) -> None:
    value = {"dollars_a_day": dollars_a_day, "messages_a_day": messages_a_day}
    row = db.get(ProductSetting, LIMITS_KEY)
    if row is None:
        db.add(ProductSetting(key=LIMITS_KEY, value=value, updated_by=by))
    else:
        row.value, row.updated_by = value, by
    db.flush()


def sprouts_own():
    """Of the totals: what members' use of Sprout came to. Not the tip for
    everyone, nor what the team tries out and prepares."""
    return or_(AiUsageDay.purpose.in_((meter.CHAT, meter.GUIDE, meter.PERSONAL_TIP, meter.LOOKUP)),
               and_(AiUsageDay.purpose == meter.SEARCH, AiUsageDay.member_id.is_not(None)))


def dollars_today(db: Session) -> float:
    return float(db.query(func.sum(AiUsageDay.estimated_cost_usd)).filter(AiUsageDay.day == meter.today(), sprouts_own()).scalar() or 0.0)


def answers_today(db: Session, member_id: UUID) -> int:
    return int(db.query(func.sum(AiUsageDay.calls - AiUsageDay.failed_calls))
               .filter(AiUsageDay.day == meter.today(), AiUsageDay.member_id == member_id, AiUsageDay.purpose == meter.CHAT).scalar() or 0)


def all_spent(db: Session, limits: Limits | None = None) -> bool:
    limits = limits or read(db)
    return limits.dollars_a_day is not None and dollars_today(db) >= limits.dollars_a_day


def reached(db: Session, member_id: UUID | None) -> bool:
    """May a model not be asked for this member's next message?"""
    limits = read(db)
    if all_spent(db, limits):
        return True
    if member_id is None:
        return False
    own = db.get(AiMemberLimit, member_id)
    most = own.messages_a_day if own is not None else limits.messages_a_day
    return most is not None and answers_today(db, member_id) >= most
