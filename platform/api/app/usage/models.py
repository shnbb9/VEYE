"""How much the models are used. Only how much.

No words, no topics, nothing about health, no conversation and no time of day:
a day, what it was for, which model, whose use it was where a member caused it,
and numbers. What was said is in the conversation; what a turn looked like is
in `ai_trace_events`, under a pseudonym and only for as long as it is kept.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Date, DateTime, Float, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

NOT_A_MEMBERS = text("member_id IS NULL")
A_MEMBERS = text("member_id IS NOT NULL")


class AiUsageDay(Base):
    """One day's total for one purpose, model and member (UTC days).

    Unique in two halves, because PostgreSQL holds that no NULL equals another:
    a member's rows, and the rows that are no one member's. The meter adds to a
    row inside the database (`meter.add`), never by reading it first.

    When a member is deleted their amounts are moved to the rows that are no
    one's (`meter.let_go_of`), so nothing here says whose they were and the
    total Google will bill is unchanged."""

    __tablename__ = "ai_usage_days"
    __table_args__ = (
        Index("uq_ai_usage_days_member", "day", "purpose", "provider", "model", "member_id", unique=True,
              postgresql_where=A_MEMBERS, sqlite_where=A_MEMBERS),
        Index("uq_ai_usage_days_nobody", "day", "purpose", "provider", "model", unique=True,
              postgresql_where=NOT_A_MEMBERS, sqlite_where=NOT_A_MEMBERS),
        Index("ix_ai_usage_days_member_day", "member_id", "day"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=True)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Of `calls`: gave no answer. It may have been paid for all the same.
    failed_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # Of `calls`: the provider did not say how much it read or wrote.
    unreported_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # In US dollars, of the calls whose price is known.
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Of `calls`: not in the cost above, because the size or the price is not known.
    unpriced_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AiMemberLimit(Base):
    """One member's own number of Sprout messages a day, instead of everyone's.
    `messages_a_day` empty: no limit for them."""

    __tablename__ = "ai_member_limits"

    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), primary_key=True)
    messages_a_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                                                 onupdate=lambda: datetime.now(timezone.utc), nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
