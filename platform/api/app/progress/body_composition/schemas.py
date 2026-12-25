from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


Sex = Literal["Woman", "Man"]


# What no adult body measures, not a clinical band (owner, 22 Dec 2026: UAT
# saved 5,000 lb as a genuine result, and 5,000,160 failed the server). The
# client's tables supply no limits; these only refuse the impossible.
LIMITS: dict[str, tuple[float, float, str, str]] = {
    "weight": (50, 1000, "Weight", "lb"),
    "height": (36, 96, "Height", "in"),
    "abdomen": (15, 90, "Abdomen", "in"),
    "hips": (15, 90, "Hips", "in"),
    "waist": (15, 90, "Waist", "in"),
    "wrist": (3, 14, "Wrist", "in"),
}


def _number(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,}"


class BodyCompositionInput(BaseModel):
    """Measurements use the inches/pounds units of the approved VEYE tables."""

    model_config = ConfigDict(extra="forbid")

    sex: Sex
    weight: float = Field(gt=0)
    height: float = Field(gt=0)
    abdomen: float | None = Field(default=None, gt=0)
    hips: float | None = Field(default=None, gt=0)
    waist: float | None = Field(default=None, gt=0)
    wrist: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_measurements_for_sex(self):
        if self.sex == "Woman":
            if self.abdomen is None or self.hips is None:
                raise ValueError("Women need abdomen and hips measurements.")
            if self.waist is not None or self.wrist is not None:
                raise ValueError("Waist and wrist measurements apply only to men.")
        else:
            if self.waist is None or self.wrist is None:
                raise ValueError("Men need waist and wrist measurements.")
            if self.abdomen is not None or self.hips is not None:
                raise ValueError("Abdomen and hips measurements apply only to women.")
        return self


class BodyCompositionRequest(BaseModel):
    """What a member sends. The limits belong here, not on the input: the
    engine keeps taking whatever its tables define (the shared contract
    vectors reach table columns with a 30 in wrist), and a person is held to
    what a body measures."""

    model_config = ConfigDict(extra="forbid")
    input: BodyCompositionInput

    @model_validator(mode="after")
    def measurements_a_body_has(self):
        for key, (low, high, label, unit) in LIMITS.items():
            value = getattr(self.input, key)
            if value is not None and not low <= value <= high:
                raise ValueError(f"{label} must be between {_number(low)} and {_number(high)} {unit}.")
        return self


class BodyCompositionResult(BaseModel):
    attempt_id: UUID
    member_id: UUID
    sex: Sex
    bmi: float | None
    body_fat_percent: int | None
    fat_mass_lb: float | None
    lean_mass_lb: float | None
    body_fat_available: bool
    unavailable_reason: str | None
    calculation_version: str
    completed_at: datetime


class BodyCompositionHistoryItem(BaseModel):
    attempt_id: UUID
    sex: Sex
    # The member's own submitted measurements, so a retake starts from them
    # (the approved prototype restores the last saved values into the form).
    measurements: dict[str, float | str]
    bmi: float | None
    body_fat_percent: int | None
    fat_mass_lb: float | None
    lean_mass_lb: float | None
    body_fat_available: bool
    unavailable_reason: str | None
    calculation_version: str
    completed_at: datetime


class BodyCompositionHistoryResponse(BaseModel):
    member_id: UUID
    latest: BodyCompositionHistoryItem | None
    history: list[BodyCompositionHistoryItem]
