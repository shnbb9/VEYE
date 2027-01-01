"""Hearing that Veye itself is not well, before a member says so.

Two ways in. A request that failed unexpectedly is noted as it happens
(`note_failure`). Everything else is looked for by the `watch` job, every fifteen
minutes: a repeated job that failed, email that does not leave, Sprout without an
answer, a deletion that is stuck. What the job finds it also closes again when it
has stopped; a failed request stays until somebody says it is dealt with.

One email lists what is new, and again what still goes on a day later: never one
for each failure. If the database or the whole service is down nothing here can
run: that takes a watcher outside Veye (docs/architecture-and-operations.md)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.alerts.models import SystemAlert
from app.core.runtime import Runtime
from app.db.session import SessionLocal
from app.erasure.models import STATE_PURGE_BLOCKED, ErasureRequest
from app.jobs.models import ScheduledJobRun
from app.notifications import templates
from app.notifications.models import NotificationOutbox
from app.notifications.service import FAILED, RETRY, DuplicateNotification, NotificationService
from app.observability.models import AiTraceEvent
from app.product_settings.models import ProductSetting
from app.product_settings.routes import read_support

log = logging.getLogger("veye.alerts")

REQUEST, JOB, EMAIL, SPROUT, DELETION = "request_failed", "job_failed", "email_stuck", "sprout_silent", "deletion_blocked"
# kind -> (what it is, what to do about it, where in the console)
WORDS = {
    REQUEST: ("Part of Veye failed", "Somebody saw \u201cSomething went wrong\u201d. Send this to your developer with the time.", ""),
    JOB: ("A repeated job failed", "It is tried again every fifteen minutes. If this stays for an hour, send it to your developer.", ""),
    EMAIL: ("Emails are not leaving", "Members may be waiting for a link. Check the mailbox Veye sends from.", ""),
    SPROUT: ("Sprout is not answering", "Members are told it is not available. See which step fails.", "/admin/companion/settings/advanced/provider-status"),
    DELETION: ("An account deletion is stuck", "The member cannot sign in any more, but not everything is deleted yet. Try it again.", "/admin/members/deletions"),
}
FOUND_BY_JOB = (JOB, EMAIL, SPROUT, DELETION)
AGAIN_AFTER = timedelta(hours=24)       # still going on: said once more
SAME_STORY = timedelta(hours=6)         # stopped and back within this: no second email
SPROUT_WINDOW, SPROUT_FAILURES = timedelta(minutes=30), 3
KEEP_SETTLED = timedelta(days=90)
SETTINGS_KEY = "system_alerts"
# No answer for a reason that is not a fault.
NOT_A_FAULT = frozenset({"daily_limit", "privacy_violation", "settings_changed", "source_withdrawn", "no_day", "asked_to_search"})


class Found(NamedTuple):
    kind: str
    place: str
    detail: str
    times: int


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def place_of(method: str, path: str) -> str:
    """The route without what is somebody's: a part that is not plain words is
    an id, a token or a name, and is left out."""
    parts = [part if re.fullmatch(r"[a-z][a-z_-]{0,39}|v\d", part) else "\u2026" for part in path.split("/") if part]
    return f"{method} /{'/'.join(parts)}"[:160]


def _mark(db: Session, found: Found, now: datetime, *, add: bool) -> None:
    """Count it on its open row, or open one."""
    for _ in range(2):
        row = (db.query(SystemAlert).filter(SystemAlert.kind == found.kind, SystemAlert.place == found.place,
                                            SystemAlert.detail == found.detail, SystemAlert.settled_at.is_(None)).one_or_none())
        if row is not None:
            row.times = SystemAlert.times + found.times if add else found.times      # type: ignore[assignment]  # counted by the database
            row.last_at = now
            db.flush()
            return
        told = (db.query(func.max(SystemAlert.told_at)).filter(
            SystemAlert.kind == found.kind, SystemAlert.place == found.place, SystemAlert.detail == found.detail).scalar())
        try:
            with db.begin_nested():
                db.add(SystemAlert(kind=found.kind, place=found.place, detail=found.detail, times=found.times, first_at=now, last_at=now,
                                   told_at=told if told is not None and now - _aware(told) < SAME_STORY else None))
            return
        except IntegrityError:
            continue        # another server opened it a moment ago: count it there


def note_failure(method: str, path: str, error: str) -> None:
    """A request ended in an error nobody foresaw. Its own short transaction;
    never raises: the person still has to get their answer."""
    try:
        with SessionLocal() as db:
            _mark(db, Found(REQUEST, place_of(method, path), error[:80], 1), datetime.now(timezone.utc), add=True)
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("an alert could not be kept")


def look(db: Session, now: datetime) -> list[Found]:
    """What is wrong at this moment."""
    from app.jobs.runner import SCHEDULE, latest_run

    found = []
    for job in SCHEDULE:
        run: ScheduledJobRun | None = latest_run(db, job)
        if run is not None and run.status == "error":
            found.append(Found(JOB, job, (run.error or "error").split(":")[0][:80], 1))
    stuck = (db.query(func.count(NotificationOutbox.id))
             .filter(NotificationOutbox.created_at >= now - timedelta(hours=24),
                     (NotificationOutbox.status == FAILED) | ((NotificationOutbox.status == RETRY) & (NotificationOutbox.attempts >= 3))).scalar() or 0)
    if stuck:
        found.append(Found(EMAIL, "Email", "", stuck))
    silent = (db.query(func.count(AiTraceEvent.id))
              .filter(AiTraceEvent.created_at >= now - SPROUT_WINDOW, AiTraceEvent.error_category.is_not(None),
                      AiTraceEvent.error_category.not_in(NOT_A_FAULT)).scalar() or 0)
    if silent >= SPROUT_FAILURES:
        found.append(Found(SPROUT, "Sprout", "", silent))
    blocked = db.query(func.count(ErasureRequest.id)).filter(ErasureRequest.state == STATE_PURGE_BLOCKED).scalar() or 0
    if blocked:
        found.append(Found(DELETION, "Account deletions", "", blocked))
    return found


def read_settings(db: Session) -> tuple[bool, str]:
    """(whether emails go out, to whom). Until somebody chooses, the support address."""
    row = db.get(ProductSetting, SETTINGS_KEY)
    value = row.value if row is not None else {}
    return bool(value.get("on", True)), str(value.get("email") or read_support(db).support_email)


def write_settings(db: Session, *, on: bool, email: str, by: str) -> None:
    row = db.get(ProductSetting, SETTINGS_KEY)
    value = {"on": on, "email": email.strip().lower()}
    if row is None:
        db.add(ProductSetting(key=SETTINGS_KEY, value=value, updated_by=by))
    else:
        row.value, row.updated_by = value, by
    db.flush()


def _to_tell(db: Session, now: datetime) -> list[SystemAlert]:
    rows = db.query(SystemAlert).filter(SystemAlert.settled_at.is_(None)).order_by(SystemAlert.first_at).with_for_update().all()
    return [row for row in rows if row.told_at is None
            or (now - _aware(row.told_at) >= AGAIN_AFTER and _aware(row.last_at) > _aware(row.told_at))]


def watch(db: Session, runtime: Runtime) -> dict:
    """The job. Sends nothing itself: the email is queued, and the delivery that
    runs after it sends it."""
    now = datetime.now(timezone.utc)
    found = look(db, now)
    for one in found:
        _mark(db, one, now, add=False)
    going_on = {(one.kind, one.place, one.detail) for one in found}
    stopped = 0
    for row in db.query(SystemAlert).filter(SystemAlert.settled_at.is_(None), SystemAlert.kind.in_(FOUND_BY_JOB)).all():
        if (row.kind, row.place, row.detail) not in going_on:
            row.settled_at = now
            stopped += 1
    db.query(SystemAlert).filter(SystemAlert.settled_at < now - KEEP_SETTLED).delete(synchronize_session=False)
    db.flush()
    told = 0
    on, email = read_settings(db)
    rows = _to_tell(db, now) if on else []
    if rows:
        rendered = templates.system_alert([(WORDS[row.kind][0], row.place, row.times) for row in rows],
                                          f"{runtime.settings.web_base_url}/admin/settings?section=alerts")
        try:
            NotificationService(db, runtime.email).queue(
                "system_alert", to_email=email, subject=rendered.subject, text=rendered.text, html=rendered.html,
                idempotency_key=f"system_alert:{rows[0].id}:{rows[0].told_at.isoformat() if rows[0].told_at else 'first'}", context={"alerts": [str(row.id) for row in rows]})
            told = len(rows)
        except DuplicateNotification:
            pass
        for row in rows:
            row.told_at = now
    db.flush()
    return {"found": len(found), "stopped": stopped, "told": told}
