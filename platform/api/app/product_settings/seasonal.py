"""The seasonal look: which winter decoration the pages wear, and on which days.

The console chooses it (Settings -> Seasonal look); every page reads it from one
public endpoint and draws it in the browser. It is decoration only: nothing in
the application depends on it, and with no row saved it is off.

It lives in the product_settings table under a key of its own, so it needs no
migration, and removing the feature is removing this file and one row.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin
from app.db.session import get_db
from app.product_settings.models import ProductSetting

admin_router = APIRouter(prefix="/api/v1/admin/settings", tags=["admin-settings"], dependencies=[Depends(require_admin)])
public_router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

KEY = "seasonal_look"


class Period(BaseModel):
    """One look and its days. Month-day, both ends included; a period may run
    over New Year, and the same days serve every year."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    look: Literal["snow", "garden", "day"] = "snow"
    start: str = Field(alias="from")
    end: str = Field(alias="to")

    @field_validator("start", "end")
    @classmethod
    def a_day_of_every_year(cls, value: str) -> str:
        try:
            # 2027 is not a leap year, so 29 February is refused here rather
            # than being a day that exists one year in four.
            datetime.strptime(f"2027-{value}", "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Give the day as month and day, for example 12-18.") from exc
        if len(value) != 5:
            raise ValueError("Give the day as month and day, for example 12-18.")
        return value


class SeasonalLook(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # off: nothing at all. winter: the winter look on its days. xmas: the same,
    # with the Christmas look taking over on its own days.
    mode: Literal["off", "winter", "xmas"] = "off"
    winter: Period = Field(default_factory=lambda: Period(look="snow", start="12-01", end="02-28"))
    xmas: Period = Field(default_factory=lambda: Period(look="snow", start="12-18", end="01-02"))
    lights: bool = True
    play: bool = True
    lively: bool = False
    site: bool = True
    portal: bool = True
    console: bool = True


class SeasonalLookSaved(BaseModel):
    settings: SeasonalLook
    updated_at: datetime | None = None
    updated_by: str | None = None


def read_seasonal(db: Session) -> SeasonalLook:
    row = db.get(ProductSetting, KEY)
    if row is None:
        return SeasonalLook()
    try:
        return SeasonalLook.model_validate(row.value.get("value") or {})
    except ValidationError:
        # A row this version cannot read means no decoration, never an error page.
        return SeasonalLook()


@public_router.get("/seasonal", response_model=SeasonalLook)
def seasonal_look(db: Session = Depends(get_db)) -> SeasonalLook:
    """What the pages read. It says nothing about who chose it."""
    return read_seasonal(db)


@admin_router.get("/seasonal", response_model=SeasonalLookSaved)
def get_seasonal_look(db: Session = Depends(get_db)) -> SeasonalLookSaved:
    row = db.get(ProductSetting, KEY)
    return SeasonalLookSaved(settings=read_seasonal(db), updated_at=row.updated_at if row else None, updated_by=row.updated_by if row else None)


@admin_router.put("/seasonal", response_model=SeasonalLookSaved)
def put_seasonal_look(payload: SeasonalLook, principal: CurrentPrincipal = Depends(require_admin),
                      db: Session = Depends(get_db)) -> SeasonalLookSaved:
    value = {"value": payload.model_dump(by_alias=True)}
    row = db.get(ProductSetting, KEY)
    if row is None:
        db.add(ProductSetting(key=KEY, value=value, updated_by=principal.display_name))
    else:
        row.value = value
        row.updated_by = principal.display_name
    db.flush()
    record_audit(db, principal, "settings.seasonal.update", "product_setting", KEY,
                 {"mode": payload.mode, "winter": payload.winter.look, "xmas": payload.xmas.look})
    db.commit()
    return get_seasonal_look(db)
