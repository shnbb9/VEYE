"""Persistence for Body Composition attempts (member route + seed)."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.progress.body_composition.models import BodyCompositionAttempt
from app.progress.body_composition.schemas import BodyCompositionInput
from app.progress.body_composition.service import BODY_COMPOSITION_CALCULATION_VERSION, calculate_body_composition


class ResultOutOfRange(ValueError):
    """A calculated figure the result's column cannot hold. The measurement
    limits keep every result inside them today; if a limit or a table ever
    moves, the member hears which figure, rather than the database failing."""

    def __init__(self, label: str) -> None:
        self.label = label
        super().__init__(f"The {label} these measurements give cannot be recorded. Please check the measurements you entered.")


# (column, label, largest value its Numeric(precision, 1) column holds)
_COLUMNS = (("bmi", "BMI", Decimal("999.9")), ("fat_mass_lb", "fat mass", Decimal("9999.9")),
            ("lean_mass_lb", "lean mass", Decimal("9999.9")))


def _recordable(value: float | None, label: str, largest: Decimal) -> Decimal | None:
    """The figure as stored. Only checked against the column: never rounded,
    clamped or recalculated (the formula is the client's)."""
    if value is None:
        return None
    stored = Decimal(str(value))
    if not stored.is_finite() or abs(stored.quantize(Decimal("0.1"))) > largest:
        raise ResultOutOfRange(label)
    return stored


def record_body_composition_attempt(
    db: Session, member_id: UUID, payload: BodyCompositionInput, *, completed_at: datetime | None = None
) -> BodyCompositionAttempt:
    result = calculate_body_composition(payload)
    stored = {column: _recordable(getattr(result, column), label, largest) for column, label, largest in _COLUMNS}
    attempt = BodyCompositionAttempt(
        member_id=member_id,
        measurements=payload.model_dump(exclude_none=True),
        sex=result.sex,
        bmi=stored["bmi"],
        body_fat_percent=result.body_fat_percent,
        fat_mass_lb=stored["fat_mass_lb"],
        lean_mass_lb=stored["lean_mass_lb"],
        unavailable_reason=result.unavailable_reason,
        calculation_version=BODY_COMPOSITION_CALCULATION_VERSION,
        completed_at=completed_at or datetime.now(timezone.utc),
    )
    db.add(attempt)
    db.flush()
    return attempt


def body_composition_history(db: Session, member_id: UUID) -> list[BodyCompositionAttempt]:
    return (
        db.query(BodyCompositionAttempt)
        .filter(BodyCompositionAttempt.member_id == member_id)
        .order_by(BodyCompositionAttempt.completed_at.desc(), BodyCompositionAttempt.created_at.desc())
        .all()
    )
