"""The Daily Health tip: who writes it, and the model's part when it is a model.

One switch (Settings -> Product settings) decides:

  team        the team writes it in Content -> Member copy, as before
  ai_review   a model writes one a day as a draft; it reaches members only
              when an administrator publishes it
  ai_auto     a model writes and publishes one a day

The tip is one sentence for every member at once. It never carries anybody's
data (it is classified GENERAL), and it passes the same filter as the Personal
tip (no condition, supplement, dose, medicine or test) plus a shape check, or
it is not kept. Members always read the Member copy entry `daily_health_tip`;
publishing a written tip copies it there, so nothing on the dashboard changes.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.companion.personal_tip import is_safe
from app.companion.providers.llm import DataClassification, LLMMessage, LLMRequest
from app.content.models import STATUS_PUBLISHED, ContentEntry
from app.daily_tip.models import (ORIGIN_DAILY, ORIGIN_MANUAL, STATUS_DISCARDED, STATUS_DRAFT, STATUS_FAILED,
                                  STATUS_PUBLISHED as TIP_PUBLISHED, STATUS_WRITING, DailyTip)
from app.product_settings.models import ProductSetting
from app.usage import meter

log = logging.getLogger("veye.daily_tip")

MODE_KEY = "daily_tip_mode"
MODE_TEAM, MODE_REVIEW, MODE_AUTO = "team", "ai_review", "ai_auto"
MODES = (MODE_TEAM, MODE_REVIEW, MODE_AUTO)
MODE_LABELS = {MODE_TEAM: "The team writes it", MODE_REVIEW: "AI drafts, the team publishes",
               MODE_AUTO: "AI writes and publishes"}

ENTRY_GROUP, ENTRY_KEY = "member_copy", "daily_health_tip"
ENTRY_TITLE = "Daily health tip"

# Bump with any change to the prompt or the checks below.
PROMPT_VERSION = "daily-tip-2026-12-22-v3"
RECENT = 14                     # tips the model is shown so it does not repeat itself
RETRY_AFTER = timedelta(hours=1)  # a failed day's tip is asked for again after this
MAX_WORDS = 45

# One theme a tip, in turn, so a week of tips covers the whole of a day
# rather than seven ways to season a bowl of grains (the first live run).
THEMES = (
    "balanced plates: vegetables, protein and whole foods at a meal",
    "drinking water through the day",
    "everyday movement: walking, stretching, standing up from a desk",
    "winding down for sleep and a regular bedtime",
    "a calm moment: breathing, a pause, time outdoors",
    "mindful eating: slowing down, no screens, noticing fullness",
    "planning ahead: shopping, packing a lunch, a prepared snack",
    "eating with others and staying connected",
)

SYSTEM = """You write the Daily Health tip on the Veye member dashboard. Veye is a nutrition-first \
wellbeing programme: whole foods, balanced plates, steady energy, good sleep, everyday movement, calm and \
mindful eating.

Today's theme: {theme}.

Write ONE small habit on that theme that an adult can do today: a habit, not a recipe or a cooking idea. \
Say what to do and when, then, in a few words, why it is pleasant or useful. Vary how you say why: not \
always "so ... feels ...", and not the same feeling words as the recent tips (steady, calm, refreshed). One or \
two short sentences, at most 30 words, plain and warm, second person ("you").

Every member reads the same tip, whatever their health, so it must suit almost anyone:
- no medical advice, and no condition, symptom, diagnosis, medicine, supplement, dose or test
- no numbers of calories, grams, milligrams, kilos, pounds or percentages
- no weight-loss promises, fasting, cutting out a food group, or hard exercise
- never say a food or habit prevents, treats, cures or fixes anything
- no greeting, question, emoji, hashtag, exclamation mark or quotation marks

Be concrete: one small thing to do, and when or how. Choose a different theme and different wording from \
these recent tips:
{recent}

Reply with the tip and nothing else."""

GREETING = re.compile(r"^\s*(hi|hey|hello|good (morning|afternoon|evening)|happy)\b", re.I)
NUMBER_WITH_UNIT = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:k?cal(?:orie)?s?|kg|kilos?|lbs?|pounds?|%|percent)\b", re.I)
PROMISE = re.compile(r"\b(prevent\w*|cure\w*|heal\w*|fix(?:es)?|boost\w* (?:your )?immun\w*|detox\w*|burn\w* fat|lose weight|weight loss)\b", re.I)


def read_mode(db: Session) -> tuple[str, datetime | None, str | None]:
    row = db.get(ProductSetting, MODE_KEY)
    if row is None:
        return MODE_TEAM, None, None
    mode = str((row.value or {}).get("value") or MODE_TEAM)
    return (mode if mode in MODES else MODE_TEAM), row.updated_at, row.updated_by


def write_mode(db: Session, mode: str, *, by: str) -> None:
    if mode not in MODES:
        raise ValueError(f"Unknown daily tip mode: {mode}")
    row = db.get(ProductSetting, MODE_KEY)
    if row is None:
        db.add(ProductSetting(key=MODE_KEY, value={"value": mode}, updated_by=by))
    else:
        row.value = {"value": mode}
        row.updated_by = by
    db.flush()


def clean(text: str) -> str:
    text = " ".join((text or "").split()).strip().strip('"\u201c\u201d\'').strip()
    return text


def rejection(text: str, recent: list[str]) -> str | None:
    """Why this cannot be the tip, or None. Applied to every tip on the way in
    and again before one is published."""
    if not text:
        return "nothing came back"
    if not is_safe(text):
        return "mentions a condition, supplement, medicine, dose or test"
    if NUMBER_WITH_UNIT.search(text):
        return "states an amount"
    if PROMISE.search(text):
        return "promises a health outcome"
    if "{{" in text or "}}" in text or "?" in text or "!" in text or "#" in text:
        return "not in the shape of a tip"
    if GREETING.match(text):
        return "starts with a greeting"
    if len(text.split()) > MAX_WORDS:
        return "too long"
    if len(text.split()) < 6:
        return "too short"
    flat = re.sub(r"\W+", " ", text.lower()).strip()
    if any(re.sub(r"\W+", " ", r.lower()).strip() == flat for r in recent):
        return "repeats a recent tip"
    return None


def recent_tips(db: Session, limit: int = RECENT) -> list[str]:
    rows = (db.query(DailyTip.body).filter(DailyTip.status.in_((STATUS_DRAFT, TIP_PUBLISHED, STATUS_DISCARDED)), DailyTip.body != "")
            .order_by(DailyTip.created_at.desc()).limit(limit).all())
    bodies = [b for (b,) in rows]
    entry = _entry(db)
    if entry is not None and entry.body and entry.body not in bodies:
        bodies.insert(0, entry.body)
    return bodies


def _entry(db: Session) -> ContentEntry | None:
    return db.query(ContentEntry).filter(ContentEntry.group == ENTRY_GROUP, ContentEntry.key == ENTRY_KEY).one_or_none()


def theme_for(index: int) -> str:
    return THEMES[index % len(THEMES)]


def ask_model(llm, recent: list[str], theme: str = THEMES[0]) -> tuple[str | None, str]:
    """(tip, why not). One model call; nothing here touches the database."""
    # Every tip the repeat check will refuse is shown, the published one included:
    # cutting the list at RECENT hid the oldest, which could then be written again
    # and refused as a repeat (found by the browser suite, 26 Dec 2026).
    listed = "\n".join(f"- {t}" for t in recent) or "- (none yet)"
    request = LLMRequest(
        system=SYSTEM.format(recent=listed, theme=theme),
        messages=(LLMMessage(role="user", content="Write today's Daily Health tip."),),
        max_tokens=1024, temperature=0.9,
        metadata={"topic": "daily_tip", "prompt_version": PROMPT_VERSION},
        client_content=False, classification=DataClassification.GENERAL,
    )
    try:
        with meter.counted_as(meter.DAILY_TIP):
            response = llm.complete(request)
    except Exception as exc:  # a tip is never worth an error page
        log.warning("daily tip not written: %s: %s", type(exc).__name__, str(exc)[:200])
        return None, f"the model did not answer ({type(exc).__name__})"
    text = clean(response.text)
    why = rejection(text, recent)
    if why is not None:
        log.info("daily tip dropped: %s", why)
        return None, why
    return text, ""


class DailyTipService:
    def __init__(self, db: Session, llm) -> None:
        self.db = db
        self.llm = llm

    # ---- writing ---------------------------------------------------------------
    def write(self, *, origin: str = ORIGIN_MANUAL, by: str | None = None, today: date | None = None,
              attempts: int = 2) -> DailyTip | None:
        """Ask the model for a tip and keep it as a draft (or publish it, in
        ai_auto). Returns the row, or None when the day's tip is already
        claimed by someone else. The claim is committed before the model is
        asked, so no database connection is held while it thinks."""
        today = today or datetime.now(timezone.utc).date()
        row = self._claim(origin, today, by)
        if row is None:
            return None
        recent = recent_tips(self.db)
        theme = theme_for(self.db.query(DailyTip).filter(DailyTip.body != "").count())
        self.db.commit()
        text, why = None, ""
        for _ in range(max(1, attempts)):
            text, why = ask_model(self.llm, recent, theme)
            if text is not None:
                break
        row = self.db.get(DailyTip, row.id)
        row.provider = getattr(self.llm, "name", None)
        row.model = getattr(self.llm, "model", None)
        if text is None:
            row.status, row.note = STATUS_FAILED, why[:300]
            self.db.commit()
            return row
        row.body, row.status, row.note = text, STATUS_DRAFT, ""
        mode, _, _ = read_mode(self.db)
        if mode == MODE_AUTO:
            self.publish(row, by="Daily tip (automatic)")
        self.db.commit()
        return row

    def ensure_today(self, today: date | None = None) -> DailyTip | None:
        """The once-a-day tip, when the switch says a model writes it."""
        mode, _, _ = read_mode(self.db)
        if mode == MODE_TEAM:
            return None
        return self.write(origin=ORIGIN_DAILY, by=None, today=today)

    def _claim(self, origin: str, today: date, by: str | None) -> DailyTip | None:
        if origin == ORIGIN_DAILY:
            existing = (self.db.query(DailyTip).filter(DailyTip.written_for == today, DailyTip.origin == ORIGIN_DAILY)
                        .with_for_update().one_or_none())
            if existing is not None:
                stale = existing.updated_at if existing.updated_at.tzinfo else existing.updated_at.replace(tzinfo=timezone.utc)
                if existing.status in (STATUS_FAILED, STATUS_WRITING) and stale < datetime.now(timezone.utc) - RETRY_AFTER:
                    # Stamped by hand: a row already "writing" with no note
                    # would otherwise be an UPDATE of nothing, keep its old
                    # time, and look stale to every request while the model
                    # thinks (security review, 22 Dec 2026).
                    existing.status, existing.note = STATUS_WRITING, ""
                    existing.updated_at = datetime.now(timezone.utc)
                    self.db.flush()
                    return existing
                self.db.rollback()
                return None
            row = DailyTip(written_for=today, origin=ORIGIN_DAILY, claim="day", status=STATUS_WRITING,
                           prompt_version=PROMPT_VERSION, requested_by=by)
            try:
                with self.db.begin_nested():
                    self.db.add(row)
            except IntegrityError:
                self.db.rollback()
                return None
            return row
        row_id = uuid.uuid4()
        row = DailyTip(id=row_id, written_for=today, origin=ORIGIN_MANUAL, claim=str(row_id), status=STATUS_WRITING,
                       prompt_version=PROMPT_VERSION, requested_by=by)
        self.db.add(row)
        self.db.flush()
        return row

    # ---- the team's decisions ----------------------------------------------------
    def publish(self, row: DailyTip, *, by: str) -> ContentEntry:
        if row.status not in (STATUS_DRAFT, TIP_PUBLISHED):
            raise ValueError("Only a written tip can be published.")
        why = rejection(row.body, [])
        if why is not None:
            raise ValueError(f"This tip can no longer be published: it {why}.")
        now = datetime.now(timezone.utc)
        entry = _entry(self.db)
        source = f"Daily tip written by {row.provider or 'a model'} ({row.model or 'unknown model'}), {PROMPT_VERSION}"
        if entry is None:
            entry = ContentEntry(group=ENTRY_GROUP, key=ENTRY_KEY, title=ENTRY_TITLE, body=row.body, status=STATUS_PUBLISHED,
                                 source=source, updated_by=by, published_at=now, published_by=by)
            self.db.add(entry)
        else:
            entry.body, entry.status, entry.source = row.body, STATUS_PUBLISHED, source[:200]
            entry.updated_by, entry.published_at, entry.published_by = by, now, by
        row.status, row.decided_by, row.decided_at = TIP_PUBLISHED, by, now
        self.db.flush()
        return entry

    def discard(self, row: DailyTip, *, by: str) -> None:
        if row.status != STATUS_DRAFT:
            raise ValueError("Only a draft can be discarded.")
        row.status, row.decided_by, row.decided_at = STATUS_DISCARDED, by, datetime.now(timezone.utc)
        self.db.flush()

    def get(self, tip_id: UUID) -> DailyTip | None:
        return self.db.get(DailyTip, tip_id)

    def history(self, limit: int = 15) -> list[DailyTip]:
        return self.db.query(DailyTip).order_by(DailyTip.created_at.desc()).limit(limit).all()
