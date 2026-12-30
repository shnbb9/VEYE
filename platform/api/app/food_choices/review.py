"""Foods that members add, and what the Veye team said about them (owner, 30 Dec
2026): a review, not a rating.

A member adds a food in their own words, with their own Best, Fair or Limit, and
uses it at once. The team reads the food, never who added it, and approves it or
does not, with a line for the member if they like. The member's own label is not
touched. One answer holds for everybody who adds that food, now and later.

Joining everybody's list is something else, and has its own step, because the
lists are Cara's: an approved food is put into one of a list's own groups, and can
be taken off again.

Nothing is copied into a member's row. What they stored is their ticks and their
own foods; what the team said is looked up when it is read (`member_view`), so an
answer changed in the console is changed everywhere."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.companion.distress import normalise
from app.food_choices import checklist
from app.food_choices.models import CustomFoodReview, MemberFoodSelection
from app.members.models import Member

APPROVED, DECLINED, PENDING = "approved", "declined", "pending"
# What a group of Veye's list is, in the three words a member labels a food with.
_AS_LABEL = {"super": "best", "very": "best", "best": "best", "fair": "fair"}


class ReviewError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


def key_of(name: str) -> str:
    """The same food however it was typed: "Tempeh ", "tempeh"."""
    return normalise(name).strip(" .,!")[:checklist.CUSTOM_NAME_MAX]


Reviews = dict[tuple[str, str], CustomFoodReview]


def reviews(db: Session) -> Reviews:
    return {(row.category, row.name_key): row for row in db.query(CustomFoodReview).all()}


# ---- Veye's lists, with what the team put on them ------------------------------------------------

def lists(known: Reviews) -> tuple[checklist.Category, ...]:
    """The four lists as members see them: the approved ones, and at the end of
    a group the foods that were added to it for everybody."""
    added: dict[tuple[str, str], list[str]] = {}
    for row in known.values():
        if row.group_label:
            added.setdefault((row.category, row.group_label), []).append(row.name)
    return tuple(
        checklist.Category(key=c.key, label=c.label, info=c.info, tier_info=c.tier_info, groups=tuple(
            checklist.Group(tier=g.tier, label=g.label, items=(*g.items, *sorted(added.get((c.key, g.label), ()), key=str.casefold))) for g in c.groups))
        for c in checklist.CATEGORIES)


def on_the_list(known: Reviews, category: str) -> set[str]:
    return next((set(c.names()) for c in lists(known) if c.key == category), set())


# ---- one member's own ----------------------------------------------------------------------------

@dataclass
class OwnFood:
    name: str
    tier: str
    status: str
    note: str = ""
    added_at: str | None = None
    review: CustomFoodReview | None = field(default=None, repr=False)


def member_view(known: Reviews, data: dict) -> tuple[dict[str, list[str]], dict[str, list[OwnFood]]]:
    """Their ticks and their own foods, by category, as they are now. A food of
    theirs that joined the list is a tick on it; one that was taken off the list
    again is their own food as before."""
    ticks: dict[str, list[str]] = {}
    own: dict[str, list[OwnFood]] = {}
    for category in lists(known):
        names = set(category.names())
        picked: list[str] = []
        foods: list[OwnFood] = []
        for name in (data.get("selections") or {}).get(category.key, []):
            if name in names:
                picked.append(name)
            elif (row := known.get((category.key, key_of(name)))) is not None:
                foods.append(OwnFood(name, row.last_label or "fair", row.decision, row.note, review=row))
        for food in (data.get("custom") or {}).get(category.key, []):
            row = known.get((category.key, key_of(food["name"])))
            if row is not None and row.group_label:
                if row.name not in picked:
                    picked.append(row.name)
                continue
            foods.append(OwnFood(food["name"], food["tier"], row.decision if row else PENDING, row.note if row else "", food.get("added_at"), row))
        ticks[category.key], own[category.key] = picked, foods
    return ticks, own


@dataclass(frozen=True)
class Answer:
    """Something the team said about a food this member added."""
    ref: str
    text: str
    at: datetime


def answers(db: Session, member_id: UUID) -> list[Answer]:
    """For the bell: said after they added the food, not before."""
    row = db.query(MemberFoodSelection.checklist).filter(MemberFoodSelection.member_id == member_id).scalar() or {}
    known = reviews(db) if any((row.get("custom") or {}).values()) else {}
    out = []
    for category, foods in (row.get("custom") or {}).items():
        for food in foods:
            said = known.get((category, key_of(food["name"])))
            if said is None:
                continue
            at = max(filter(None, (said.decided_at, said.listed_at if said.group_label else None)), key=_aware)
            if food.get("added_at") and _aware(at) <= datetime.fromisoformat(food["added_at"]):
                continue
            what = "is on Veye's list for everyone now." if said.group_label else "was approved by the Veye team." if said.decision == APPROVED else "was not approved by the Veye team."
            out.append(Answer(f"{category}:{said.name_key}", " ".join(filter(None, (f"{food['name']} {what}", said.note if said.decision == DECLINED else ""))), _aware(at)))
    return out


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def about(db: Session, text: str) -> list[str]:
    """For Sprout: what the list says about a food that was added to it, when
    the message names one (companion/foods.py has the lists themselves)."""
    said = normalise(text)
    out = []
    for row in db.query(CustomFoodReview).filter(CustomFoodReview.group_label.is_not(None)):
        if re.search(rf"(?<![a-z]){re.escape(row.name_key)}(?:s|es)?(?![a-z])", said):
            category = checklist.category(row.category)
            if category is not None:
                out.append(f"- {row.name}: {row.group_label} ({category.label}).")
    return out


# ---- for the team ---------------------------------------------------------------------------------

@dataclass
class Row:
    category: str
    name: str
    members: int
    review: CustomFoodReview | None


def queue(db: Session) -> list[Row]:
    """Every food that members added, one row for each, and how many of them
    added it. Never who. Somebody archived or leaving is not counted."""
    spelled: dict[tuple[str, str], Counter[str]] = {}
    for (data,) in (db.query(MemberFoodSelection.checklist).join(Member, Member.id == MemberFoodSelection.member_id)
                    .filter(Member.archived_at.is_(None), Member.erasure_requested_at.is_(None))):
        for category, foods in ((data or {}).get("custom") or {}).items():
            for key, name in {key_of(food["name"]): food["name"] for food in foods}.items():
                if key and checklist.category(category) is not None:
                    spelled.setdefault((category, key), Counter())[name] += 1
    known = reviews(db)
    rows = [Row(category, (known[category, key].name if (category, key) in known else names.most_common(1)[0][0]), sum(names.values()), known.get((category, key)))
            for (category, key), names in spelled.items()]
    # Answered foods that nobody has on their own list any more are still answers.
    rows += [Row(row.category, row.name, 0, row) for where, row in known.items() if where not in spelled]
    return sorted(rows, key=lambda row: (-row.members, row.name.casefold()))


def _found(category: str) -> checklist.Category:
    found = checklist.category(category)
    if found is None:
        raise ReviewError(422, "That is not one of the Food Choices lists.")
    return found


def _held(db: Session, category: str, name: str) -> CustomFoodReview | None:
    return (db.query(CustomFoodReview).filter(CustomFoodReview.category == category, CustomFoodReview.name_key == key_of(name)).with_for_update().one_or_none())


def decide(db: Session, *, category: str, name: str, approve: bool, note: str, by: str) -> CustomFoodReview:
    _found(category)
    if not key_of(name):
        raise ReviewError(422, "Which food?")
    row = _held(db, category, name)
    if row is not None and row.group_label and not approve:
        raise ReviewError(409, "This food is on the list for everyone. Take it off the list first.")
    if row is None:
        row = CustomFoodReview(category=category, name_key=key_of(name), name=" ".join(name.split())[:checklist.CUSTOM_NAME_MAX])
        db.add(row)
    row.decision, row.note = APPROVED if approve else DECLINED, "" if approve else " ".join(note.split())
    row.decided_by, row.decided_at = by, datetime.now(timezone.utc)
    db.flush()
    return row


def put_on_the_list(db: Session, *, category: str, name: str, group: str, by: str) -> CustomFoodReview:
    found = _found(category)
    row = _held(db, category, name)
    if row is None or row.decision != APPROVED:
        raise ReviewError(409, "Approve this food first.")
    chosen = next((g for g in found.groups if g.label == group), None)
    if chosen is None:
        raise ReviewError(422, f"Choose one of the groups on the {found.label} list.")
    if any(key_of(item) == row.name_key for item in found.names()):
        raise ReviewError(409, f"This food is already on the {found.label} list.")
    row.group_label, row.last_label = chosen.label, _AS_LABEL.get(chosen.tier, "limit")
    row.listed_by, row.listed_at = by, datetime.now(timezone.utc)
    db.flush()
    return row


def take_off_the_list(db: Session, *, category: str, name: str) -> CustomFoodReview:
    row = _held(db, category, name)
    if row is None or not row.group_label:
        raise ReviewError(409, "This food is not on the list for everyone.")
    row.group_label = row.listed_by = row.listed_at = None
    db.flush()
    return row
