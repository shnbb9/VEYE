"""The meter: what each call to an AI model used, added to that day's total.

Counted where a call is made and not by whoever asked for it, so no use can be
missed: `GoogleBackend.call`, which the language model and the embeddings both
go through, and `complete` of the two providers that are not Google's (Groq,
and the built-in stand-in). A caller only says what it is for (`counted_as`);
one that forgets is counted under "Something else" rather than not at all, and
tests/test_ai_usage.py fails when a new caller appears.

The built-in word search (`hashing`) is arithmetic in this process and not a
model. It is not counted.

A member's answer never depends on this. It runs after the model has answered,
in a short transaction of its own, and whatever goes wrong here is a line in
the log.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.usage.models import A_MEMBERS, NOT_A_MEMBERS, AiUsageDay

log = logging.getLogger("veye.usage")

CHAT, GUIDE, PERSONAL_TIP, DAILY_TIP, LOOKUP, DAY_FEEDBACK = "chat", "guide", "personal_tip", "daily_tip", "web_lookup", "day_feedback"
SEARCH, INDEXING, PREVIEW, PROVIDER_TEST, OTHER = "search", "indexing", "preview", "provider_test", "other"
# In the words the console shows.
PURPOSES: dict[str, tuple[str, str]] = {
    CHAT: ("Sprout chat", "Sprout's replies to members"),
    SEARCH: ("Search", "Finding the approved passage that answers a question"),
    GUIDE: ("Answers in a guide", "Reading what a member typed at a step of a guide"),
    LOOKUP: ("Looking something up", "A web search by subject, with nothing about a member in it, and the answer written from it"),
    DAY_FEEDBACK: ("Food Diary feedback", "Sprout's feedback on a day of meals, when a member asks for it"),
    PERSONAL_TIP: ("Personal tip", "The tip written for one member on their dashboard"),
    DAILY_TIP: ("Daily Health tip", "The one tip that every member reads"),
    INDEXING: ("Preparing documents", "Making knowledge sources searchable"),
    PREVIEW: ("Trying Sprout out", "An administrator's questions on the Preview screen"),
    PROVIDER_TEST: ("Connection test", "The test on the Provider status screen"),
    OTHER: ("Something else", "Use that was not labelled"),
}
# An embedding made for one of these belongs to it, not to Search.
_KEEP_THEIR_OWN = (PREVIEW, PROVIDER_TEST)

STAND_IN = "mock"
# Google bills a web search by itself, beside the tokens. One call is one search.
WEB_SEARCH, WEB_SEARCH_MODEL = "google-web-search", "enterprise-web-search"


@dataclass(frozen=True)
class Use:
    day: date
    purpose: str
    provider: str
    model: str
    member_id: uuid.UUID | None = None
    calls: int = 1
    failed_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    unreported_calls: int = 0
    estimated_cost_usd: float = 0.0
    unpriced_calls: int = 0


KEY = ("day", "purpose", "provider", "model", "member_id")
AMOUNTS = ("calls", "failed_calls", "input_tokens", "output_tokens", "unreported_calls", "estimated_cost_usd", "unpriced_calls")

_for: ContextVar[tuple[str, uuid.UUID | None]] = ContextVar("veye_usage_for", default=(OTHER, None))
_held: ContextVar[list[Use] | None] = ContextVar("veye_usage_held", default=None)


def today() -> date:
    return datetime.now(timezone.utc).date()


@contextmanager
def counted_as(purpose: str, member_id: uuid.UUID | None = None) -> Iterator[None]:
    """What the calls made in here are for, and which member caused them."""
    token = _for.set((purpose, member_id))
    try:
        yield
    finally:
        _for.reset(token)


@contextmanager
def embedding(purpose: str) -> Iterator[None]:
    """For an embeddings provider: a question being looked for, or a document
    being prepared. Whose question it is stays as it was."""
    asked_for, member_id = _for.get()
    if asked_for not in _KEEP_THEIR_OWN:
        asked_for = SEARCH if purpose == "query" else INDEXING
    with counted_as(asked_for, member_id), together():
        yield


@contextmanager
def together() -> Iterator[None]:
    """Written once at the end, however many requests it took, and written
    even if one of them failed: the others were paid for."""
    if _held.get() is not None:
        yield
        return
    held: list[Use] = []
    token = _held.set(held)
    try:
        yield
    finally:
        _held.reset(token)
        if held:
            _write(held)


def count(provider: str, model: str, *, input_tokens: int | None, output_tokens: int | None, cost_usd: float | None,
          failed: bool = False) -> None:
    """One call. Tokens that are None were not reported, and a cost that is
    None is not known: neither is taken for nothing."""
    try:
        purpose, member_id = _for.get()
        use = Use(day=today(), purpose=purpose, provider=provider[:32], model=(model or "unknown")[:120], member_id=member_id,
                  failed_calls=int(failed), input_tokens=int(input_tokens or 0), output_tokens=int(output_tokens or 0),
                  unreported_calls=int(input_tokens is None and output_tokens is None),
                  estimated_cost_usd=float(cost_usd or 0.0), unpriced_calls=int(cost_usd is None))
    except Exception as exc:  # the answer matters, the count does not
        log.warning("a call to a model was not counted: %s", type(exc).__name__)
        return
    held = _held.get()
    if held is not None:
        held.append(use)
    else:
        _write([use])


def _summed(uses: list[Use]) -> list[Use]:
    totals: dict[tuple, Use] = {}
    for use in uses:
        key = tuple(getattr(use, name) for name in KEY)
        before = totals.get(key)
        totals[key] = use if before is None else replace(before, **{name: getattr(before, name) + getattr(use, name) for name in AMOUNTS})
    # Always in the same order, so that two writers never wait for each other.
    return [totals[key] for key in sorted(totals, key=str)]


def _write(uses: list[Use]) -> None:
    from app.db.session import SessionLocal

    try:
        summed = _summed(uses)
        with SessionLocal() as db:
            try:
                _add_all(db, summed)
            except IntegrityError:
                # The member was deleted while the model was answering. It was
                # paid for, and it is nobody's now.
                db.rollback()
                _add_all(db, _summed([replace(use, member_id=None) for use in summed]))
    except Exception as exc:
        log.warning("%s calls to a model were not counted: %s", len(uses), type(exc).__name__)


def _add_all(db: Session, uses: list[Use]) -> None:
    # Somebody is waiting for their answer, so a lock is not waited for long.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET LOCAL lock_timeout = '2s'"))
        for use in uses:
            add(db, use)
        db.commit()
        return
    # SQLite, in the tests, locks the whole file for whoever is writing, and
    # keeps this setting with the connection.
    db.execute(text("PRAGMA busy_timeout = 250"))
    try:
        for use in uses:
            add(db, use)
        db.commit()
    finally:
        db.rollback()
        db.execute(text("PRAGMA busy_timeout = 5000"))


def add(db: Session, use: Use) -> None:
    """Add to the day's total, in one statement: the database does the sum, so
    two that end at the same moment are both in it."""
    from sqlalchemy.dialects import postgresql, sqlite

    table = AiUsageDay.__table__
    insert = (postgresql if db.get_bind().dialect.name == "postgresql" else sqlite).insert(AiUsageDay)
    row = insert.values(id=uuid.uuid4(), **{name: getattr(use, name) for name in (*KEY, *AMOUNTS)})
    nobody = use.member_id is None
    db.execute(row.on_conflict_do_update(
        index_elements=list(KEY[:-1] if nobody else KEY), index_where=NOT_A_MEMBERS if nobody else A_MEMBERS,
        set_={name: table.c[name] + row.excluded[name] for name in AMOUNTS}))


def let_go_of(db: Session, member_id: uuid.UUID) -> int:
    """A member is being deleted: their amounts go to the rows that are no
    one's, in the caller's transaction. How many rows named them."""
    rows = db.query(AiUsageDay).filter(AiUsageDay.member_id == member_id).with_for_update().all()
    uses = [Use(**{name: getattr(row, name) for name in (*KEY[:-1], *AMOUNTS)}) for row in rows]
    for row in rows:
        db.delete(row)
    db.flush()
    for use in _summed(uses):
        add(db, use)
    return len(rows)
