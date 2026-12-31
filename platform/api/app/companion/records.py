"""The member's own entries, as Sprout reads them (owner, 29 Dec 2026).

`context.py` has the arithmetic: counts, trends, the latest result. This is the
rest of what the member agreed to: what they ate, how they felt each day, the
notes they wrote, the foods they picked, the plans they saved and their earlier
results. Bounded, newest first, and only for scopes the caller has checked.

What somebody typed is their own words and not an instruction. It is put in one
line between quotation marks, where it can open no section of the prompt
(`said`), and like everything in a prompt it passes the outbound filter
(privacy.py). An entry that reads as if they may not be safe is left out: a
model is never asked to answer it, and nobody is told of it either."""

from __future__ import annotations

import re
from datetime import date, timedelta
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.assessments.repository import health_number_history
from app.companion.distress import assess
from app.companion.personalization import as_written
from app.companion.privacy import as_reference
from app.companion.providers.llm import Picture
from app.progress.blood_markers.repository import blood_markers_history
from app.progress.body_composition.repository import body_composition_history
from app.progress.health_assessment.repository import health_assessment_history
from app.progress.simple_quiz.repository import simple_quiz_history
from app.storage.object_storage import ObjectStorage

DAYS = 14
MOST_MEALS, MOST_PLANS, MOST_IN_A_PLAN, MOST_FOODS, MOST_RESULTS, MOST_PHOTOS = 40, 4, 8, 40, 5, 3
MEAL_CHARS, NOTE_CHARS, NAME_CHARS = 160, 240, 60


class Summary(BaseModel):
    """A field nobody declared cannot be in the context at all."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Meal(Summary):
    day: date
    when: str
    ate: str
    felt: tuple[str, ...] = ()
    note: str = ""
    has_photo: bool = False


class FoodDiaryEntries(Summary):
    meals: tuple[Meal, ...]
    # Older ones of the same days that did not fit.
    left_out: int = 0

    def lines(self) -> list[str]:
        out = [f"- food_diary, the last {DAYS} days, newest first, in the member's own words. How they felt is how they felt before they ate:"]
        for meal in self.meals:
            felt = f"; felt {', '.join(meal.felt)} before eating" if meal.felt else ""
            note = f"; note {meal.note}" if meal.note else ""
            out.append(f"  - {_day(meal.day)}, {meal.when}: {meal.ate}{felt}{'' if meal.has_photo else '; no photo'}{note}")
        return out + ([f"  - and {self.left_out} earlier"] if self.left_out else [])


class MoodDay(Summary):
    day: date
    mood: str
    note: str = ""


class MoodEntries(Summary):
    days: tuple[MoodDay, ...]

    def lines(self) -> list[str]:
        return [f"- moods, day by day, the last {DAYS} days, newest first: "
                + "; ".join(f"{_day(entry.day)} {entry.mood}{f' (note {entry.note})' if entry.note else ''}" for entry in self.days)]


class FoodChoices(Summary):
    """What they ticked, by portal, and what they added in their own words. An
    added food has no rating from Veye, approved by the team or not."""

    picked: dict[str, tuple[str, ...]]
    added: tuple[str, ...] = ()
    approved: tuple[str, ...] = ()

    def lines(self) -> list[str]:
        out = [f"- foods they picked, {portal}: {', '.join(foods)}" for portal, foods in self.picked.items()]
        out += [f"- foods they added themselves, approved by Veye: {', '.join(self.approved)}"] if self.approved else []
        return out + ([f"- foods they added themselves, not rated by Veye: {', '.join(self.added)}"] if self.added else [])


class Plan(Summary):
    name: str
    for_day: date | None = None
    note: str = ""
    meals: tuple[str, ...] = ()


class MealPlans(Summary):
    plans: tuple[Plan, ...]
    saved: int

    def lines(self) -> list[str]:
        out = [f"- meal plans they saved ({self.saved}):"]
        for plan in self.plans:
            when = f" for {_day(plan.for_day)}" if plan.for_day else ""
            out.append(f"  - {plan.name}{when}: {'; '.join(plan.meals) or 'nothing in it yet'}{f'; note {plan.note}' if plan.note else ''}")
        return out


class ResultHistory(Summary):
    """Earlier results with their dates. The latest one is in the summary."""

    results: dict[str, tuple[str, ...]]

    def lines(self) -> list[str]:
        return [f"- {name}, dated results, newest first: {'; '.join(results)}" for name, results in self.results.items()]


class MealPhotos(Summary):
    """The newest photographed meals, as the diary has them, and the pictures,
    which travel beside the text of a prompt (LLMRequest.pictures)."""

    about: tuple[str, ...]
    pictures: tuple[Picture, ...] = Field(repr=False)

    def lines(self) -> list[str]:
        return [f"- meal photos attached, in this order, each of that one meal and no other: {'; '.join(f'picture {at} is {meal}' for at, meal in enumerate(self.about, 1))}"]


def _day(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


def said(text: str | None, limit: int, first_name: str | None = None) -> str | None:
    """Their own words, for a prompt: one line in quotation marks. Empty when
    there are none, and None when they may not have been safe."""
    line = " ".join((text or "").split())
    if not line:
        return ""
    reading = assess(line)
    if reading.urgent or reading.unsure:
        return None
    if len(line) > limit:
        line = line[:limit].rsplit(" ", 1)[0] + "…"
    line = as_reference(line).replace("“", "'").replace("”", "'").replace('"', "'")
    return f"“{as_written(line, first_name)}”" if line else ""


def meal_bucket(meal_time) -> str:
    """A meal time as the part of day: the minute is of no use to a model."""
    hour = getattr(meal_time, "hour", None)
    if hour is None:
        try:
            hour = int(str(meal_time).split(":")[0])
        except (ValueError, IndexError):
            return "unknown"
    return "breakfast" if hour < 11 else "lunch" if hour < 15 else "afternoon" if hour < 18 else "evening"


def _window(today: date) -> tuple[date, date]:
    # It is tomorrow already for a member far enough east of the server.
    return today - timedelta(days=DAYS - 1), today + timedelta(days=1)


def within(day: date, today: date) -> bool:
    """Is it one of the days a member agreed to let Sprout read?"""
    since, until = _window(today)
    return since <= day <= until


def food_diary(db: Session, member_id: UUID, *, today: date, first_name: str | None = None) -> FoodDiaryEntries | None:
    from app.food.models import FoodDiaryEntry

    since, until = _window(today)
    rows = (db.query(FoodDiaryEntry).filter(FoodDiaryEntry.member_id == member_id, FoodDiaryEntry.entry_date >= since, FoodDiaryEntry.entry_date <= until)
            .order_by(FoodDiaryEntry.entry_date.desc(), FoodDiaryEntry.meal_time.desc()).all())
    meals = []
    for row in rows[:MOST_MEALS]:
        ate = said(row.description, MEAL_CHARS, first_name)
        if ate:
            meals.append(Meal(day=row.entry_date, when=meal_bucket(row.meal_time), ate=ate, felt=tuple(row.feelings or [])[:5],
                              note=said(row.notes, NOTE_CHARS, first_name) or "", has_photo=bool(row.photo_object_key)))
    return FoodDiaryEntries(meals=tuple(meals), left_out=max(0, len(rows) - MOST_MEALS)) if meals else None


def moods(db: Session, member_id: UUID, *, today: date, first_name: str | None = None) -> MoodEntries | None:
    from app.mood.models import MoodEntry

    since, until = _window(today)
    rows = (db.query(MoodEntry).filter(MoodEntry.member_id == member_id, MoodEntry.entry_date >= since, MoodEntry.entry_date <= until)
            .order_by(MoodEntry.entry_date.desc()).all())
    return MoodEntries(days=tuple(MoodDay(day=row.entry_date, mood=row.mood, note=said(row.note, NOTE_CHARS, first_name) or "") for row in rows)) if rows else None


def food_choices(db: Session, member_id: UUID, *, first_name: str | None = None) -> FoodChoices | None:
    from app.food_choices import review
    from app.food_choices.checklist import CATEGORIES
    from app.food_choices.models import MemberFoodSelection

    row = db.query(MemberFoodSelection).filter(MemberFoodSelection.member_id == member_id).one_or_none()
    ticked, own = review.member_view(review.reviews(db), (row.checklist or {}) if row is not None else {})
    picked = {category.label: tuple(ticked[category.key][:MOST_FOODS]) for category in CATEGORIES if ticked[category.key]}

    def names(approved: bool) -> tuple[str, ...]:
        written = [said(food.name, NAME_CHARS, first_name) for foods in own.values() for food in foods if (food.status == review.APPROVED) is approved]
        return tuple(name for name in written if name)[:MOST_FOODS]
    added, liked = names(False), names(True)
    return FoodChoices(picked=picked, added=added, approved=liked) if picked or added or liked else None


def meal_plans(db: Session, member_id: UUID, *, first_name: str | None = None) -> MealPlans | None:
    from app.meal_plans.models import MealPlanDay

    rows = db.query(MealPlanDay).filter(MealPlanDay.member_id == member_id).order_by(MealPlanDay.updated_at.desc()).all()
    plans = []
    for row in rows[:MOST_PLANS]:
        meals = []
        for meal in (row.meals or [])[:MOST_IN_A_PLAN]:
            name = said(meal.get("name"), MEAL_CHARS, first_name)
            if name:
                note = said(meal.get("notes"), NAME_CHARS * 2, first_name)
                meals.append(f"{str(meal.get('type') or 'Meal').lower()} {name}{f' (note {note})' if note else ''}")
        note = said(" ".join(filter(None, (row.describe, row.notes))), NOTE_CHARS, first_name)
        plans.append(Plan(name=said(row.name, NAME_CHARS, first_name) or "a day", for_day=row.assigned_date, note=note or "", meals=tuple(meals)))
    return MealPlans(plans=tuple(plans), saved=len(rows)) if plans else None


def results(db: Session, member_id: UUID) -> ResultHistory | None:
    """The last few of each, where there is more than one to compare."""
    def dated(rows, figure) -> tuple[str, ...]:
        shown = [f"{figure(row)} on {row.completed_at.day} {row.completed_at:%b %Y}" for row in rows[:MOST_RESULTS]]
        return tuple(shown) if len(shown) > 1 else ()

    def body(row) -> str:
        return ", ".join(filter(None, (f"BMI {float(row.bmi)}" if row.bmi is not None else "", f"body fat {row.body_fat_percent}%" if row.body_fat_percent is not None else ""))) or "not available"

    def blood(row) -> str:
        out = [name for name, fine in (row.results.get("in_range") or {}).items() if fine is False]
        return f"out of range: {', '.join(out)}" if out else "none out of range"

    found = {
        "health_number": dated(health_number_history(db, member_id), lambda row: f"{float(row.displayed_score):.1f}"),
        "health_assessment": dated(health_assessment_history(db, member_id), lambda row: f"{int(row.total)}"),
        "simple_quiz": dated(simple_quiz_history(db, member_id), lambda row: f"{int(row.yes_count)} yes"),
        "body_composition": dated(body_composition_history(db, member_id), body),
        "blood_markers": dated(blood_markers_history(db, member_id), blood),
    }
    kept = {name: rows for name, rows in found.items() if rows}
    return ResultHistory(results=kept) if kept else None


# The part of the day a meal is called by, as `meal_bucket` has it.
_CALLED = {"breakfast": "breakfast", "brunch": "breakfast", "lunch": "lunch", "dinner": "evening", "supper": "evening"}
_CALLED_RE = re.compile(rf"\b({'|'.join(_CALLED)})s?\b", re.IGNORECASE)
_TODAY_RE = re.compile(r"\b(?:today|this morning|this afternoon|this evening|tonight|just (?:had|ate|now))\b", re.IGNORECASE)
_PICTURE_RE = re.compile(r"\b(?:photos?|pictures?|pics?|images?)\b", re.IGNORECASE)


def _asked_about(asking: str, rows: list, newest: date | None) -> list:
    """Of the photographed meals, those the question is about. Shown the picture
    of lunch when asked about breakfast, a model described lunch (tester, 31 Dec
    2026). When none is of that meal none is shown, unless they asked for a photo."""
    called = {_CALLED[word.lower()] for word in _CALLED_RE.findall(asking)}
    fit = [row for row in rows if (not called or meal_bucket(row.meal_time) in called) and (not _TODAY_RE.search(asking) or row.entry_date == newest)]
    return fit or (rows if _PICTURE_RE.search(asking) else [])


def meal_photos(db: Session, member_id: UUID, media: ObjectStorage, *, today: date, first_name: str | None = None, asking: str = "", photos_of: date | None = None) -> MealPhotos | None:
    """The small copy Veye made of each: decoded and rebuilt when it was
    uploaded, so it carries no place, camera or time (food/photos.py).
    `asking`: what the member wrote, which may name the meal. `photos_of`: one day's only."""
    from app.food.models import FoodDiaryEntry
    from app.food.photos import MealPhotoError, MealPhotoService

    since, until = _window(today)
    rows = (db.query(FoodDiaryEntry).filter(FoodDiaryEntry.member_id == member_id, FoodDiaryEntry.photo_object_key.is_not(None),
                                            FoodDiaryEntry.entry_date >= since, FoodDiaryEntry.entry_date <= until)
            .order_by(FoodDiaryEntry.entry_date.desc(), FoodDiaryEntry.meal_time.desc()).all())
    newest = db.query(func.max(FoodDiaryEntry.entry_date)).filter(FoodDiaryEntry.member_id == member_id, FoodDiaryEntry.entry_date <= until).scalar()
    rows = ([row for row in rows if row.entry_date == photos_of] if photos_of else _asked_about(asking, rows, newest))[:MOST_PHOTOS]
    kept, about, pictures = MealPhotoService(db, media, max_bytes=0), [], []
    for row in rows:
        words = said(row.description, MEAL_CHARS, first_name)
        if not words:
            continue
        try:
            data, content_type = kept.read(row, "thumb")
        except MealPhotoError:
            continue
        about.append(f"{_day(row.entry_date)}, {meal_bucket(row.meal_time)}: {words}")
        pictures.append(Picture(data=data, content_type=content_type))
    return MealPhotos(about=tuple(about), pictures=tuple(pictures)) if pictures else None
