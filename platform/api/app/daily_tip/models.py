"""Daily Health tips written by a model.

The tip members read is still the Member copy entry `daily_health_tip`: the
dashboard has one place to read it from, whoever wrote it. This table is the
record of what the model wrote, when, with what, and what the team did with
it (published, discarded, or left waiting)."""

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

STATUS_WRITING = "writing"      # claimed, the model is being asked
STATUS_DRAFT = "draft"          # written, waiting for the team
STATUS_PUBLISHED = "published"  # copied into the daily_health_tip entry
STATUS_DISCARDED = "discarded"  # the team said no
STATUS_FAILED = "failed"        # nothing usable came back
STATUSES = (STATUS_WRITING, STATUS_DRAFT, STATUS_PUBLISHED, STATUS_DISCARDED, STATUS_FAILED)

ORIGIN_DAILY = "daily"          # the once-a-day tip, at most one row per day
ORIGIN_MANUAL = "manual"        # an administrator pressed "Write one now"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DailyTip(Base):
    __tablename__ = "daily_tips"
    __table_args__ = (
        # The day's own tip is claimed once, whoever asks first.
        UniqueConstraint("written_for", "origin", "claim", name="uq_daily_tips_day_claim"),
        Index("ix_daily_tips_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    written_for: Mapped[date] = mapped_column(Date, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    # "day" for the daily claim, the row id for a manual one, so only the daily
    # tip is unique per day.
    claim: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    requested_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
