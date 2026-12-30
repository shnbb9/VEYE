"""Care Studio -> Custom foods: the foods that members add, for the team to
approve or not, and to put on the list for everyone (food_choices/review.py)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin
from app.db.session import get_db
from app.food_choices import checklist, review

router = APIRouter(prefix="/api/v1/admin/custom-foods", tags=["admin-custom-foods"], dependencies=[Depends(require_admin)])


class FoodRowOut(BaseModel):
    category: str
    category_label: str
    name: str
    members: int
    status: str                     # pending | approved | declined
    note: str
    decided_by: str | None
    decided_at: datetime | None
    group: str | None               # where it is on the list for everyone
    groups: list[str]               # where it could go


class FoodsOut(BaseModel):
    waiting: list[FoodRowOut]
    reviewed: list[FoodRowOut]


class FoodIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(max_length=32)
    name: str = Field(min_length=1, max_length=checklist.CUSTOM_NAME_MAX)


class DecisionIn(FoodIn):
    approve: bool
    note: str = Field(default="", max_length=200)


class ListIn(FoodIn):
    group: str = Field(max_length=120)


def _foods(db: Session) -> FoodsOut:
    out = []
    for row in review.queue(db):
        found = checklist.category(row.category)
        assert found is not None    # review.queue names no other
        said = row.review
        out.append(FoodRowOut(category=row.category, category_label=found.label, name=row.name, members=row.members, status=said.decision if said else review.PENDING,
                              note=said.note if said else "", decided_by=said.decided_by if said else None, decided_at=said.decided_at if said else None,
                              group=said.group_label if said else None, groups=[group.label for group in found.groups]))
    return FoodsOut(waiting=[row for row in out if row.status == review.PENDING], reviewed=[row for row in out if row.status != review.PENDING])


def _done(db: Session, principal: CurrentPrincipal, action: str, row: review.CustomFoodReview) -> FoodsOut:
    record_audit(db, principal, f"custom_food.{action}", "custom_food", str(row.id), {"food": row.name, "list": row.category, "group": row.group_label or ""})
    db.commit()
    return _foods(db)


def _raise(db: Session, exc: review.ReviewError) -> None:
    db.rollback()
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("", response_model=FoodsOut)
def custom_foods(db: Session = Depends(get_db)) -> FoodsOut:
    return _foods(db)


@router.post("/decide", response_model=FoodsOut)
def decide(payload: DecisionIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> FoodsOut:
    try:
        row = review.decide(db, category=payload.category, name=payload.name, approve=payload.approve, note=payload.note, by=principal.display_name)
    except review.ReviewError as exc:
        _raise(db, exc)
    return _done(db, principal, row.decision, row)


@router.post("/list", response_model=FoodsOut)
def add_for_everyone(payload: ListIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> FoodsOut:
    try:
        row = review.put_on_the_list(db, category=payload.category, name=payload.name, group=payload.group, by=principal.display_name)
    except review.ReviewError as exc:
        _raise(db, exc)
    return _done(db, principal, "listed", row)


@router.post("/unlist", response_model=FoodsOut)
def take_off(payload: FoodIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> FoodsOut:
    try:
        row = review.take_off_the_list(db, category=payload.category, name=payload.name)
    except review.ReviewError as exc:
        _raise(db, exc)
    return _done(db, principal, "unlisted", row)
