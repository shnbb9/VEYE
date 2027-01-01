from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SystemAlert(Base):
    """One thing that is wrong, from when it began until it is settled. The same
    thing again is counted on the same row. It names a part of Veye and a kind of
    failure; never a person, an address or what anybody wrote."""

    __tablename__ = "system_alerts"
    __table_args__ = (
        # One open row for one thing, also when two servers meet it at once.
        Index("uq_system_alerts_open", "kind", "place", "detail", unique=True,
              postgresql_where=text("settled_at IS NULL"), sqlite_where=text("settled_at IS NULL")),
        Index("ix_system_alerts_last_at", "last_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    place: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    detail: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    times: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    told_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)     # when the email was queued
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_by: Mapped[str | None] = mapped_column(String(160), nullable=True)                   # empty: it stopped by itself
