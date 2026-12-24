"""How long Sprout's trace logs (`ai_trace_events`) are kept (owner, 24 Dec 2026).

The console chooses one of four periods; the nightly housekeeping removes what
is older. There is deliberately no way to delete traces on demand: the period
is the only control. A member's own traces still go with their erasure
(`app/erasure/service.py`), whatever the period.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.observability.models import AiTraceEvent
from app.product_settings.models import ProductSetting

RETENTION_KEY = "ai_trace_retention_days"
CHOICES: dict[int, str] = {30: "1 month", 90: "3 months", 180: "6 months", 365: "1 year"}
DEFAULT_DAYS = 365


def read_retention(db: Session) -> tuple[int, datetime | None, str | None]:
    row = db.get(ProductSetting, RETENTION_KEY)
    if row is None:
        return DEFAULT_DAYS, None, None
    value = (row.value or {}).get("value")
    days = value if isinstance(value, int) and value in CHOICES else DEFAULT_DAYS
    return days, row.updated_at, row.updated_by


def write_retention(db: Session, days: int, *, by: str) -> None:
    if days not in CHOICES:
        raise ValueError(f"Keep traces for one of {sorted(CHOICES)} days.")
    row = db.get(ProductSetting, RETENTION_KEY)
    if row is None:
        db.add(ProductSetting(key=RETENTION_KEY, value={"value": days}, updated_by=by))
    else:
        row.value = {"value": days}
        row.updated_by = by
    db.flush()


def prune_ai_traces(db: Session, *, now: datetime | None = None) -> int:
    """Traces older than the chosen period. One bounded DELETE on the
    created_at index."""
    days, _, _ = read_retention(db)
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    removed = db.query(AiTraceEvent).filter(AiTraceEvent.created_at < cutoff).delete(synchronize_session=False)
    db.flush()
    return int(removed or 0)
