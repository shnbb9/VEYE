"""Generic notification foundation: one record per event, one outbox row per
delivery attempt, preferences per kind.

One way to send, commit-first: `queue` writes the outbox row in the same
transaction as the change it reports, the caller commits, and only then does
`dispatch` hand the message to the provider. A message can therefore never
describe a change that was rolled back, a failed send stays visible as `retry`
/ `failed` instead of being mistaken for sent, and `dispatch_due` (the
scheduled job) retries with backoff until it is out of attempts.

No database transaction is open while a mail server is being talked to. An
SMTP relay that takes its 10-second timeout used to do so inside the request's
transaction, holding a pooled connection (and the rows it had written) the
whole time; a slow relay and a busy hour then exhausted the pool for requests
that send nothing. The account messages went that way until 24 Dec 2026."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.auth.models import UserAccount
from app.notifications.email import EmailMessage, EmailProvider
from app.notifications.models import Notification, NotificationOutbox, NotificationPreference

NOTIFICATION_KINDS = ("welcome", "email_verification", "password_reset", "companion_escalation",
                      "admin_invitation", "email_change", "email_changed", "password_changed", "account_deactivated",
                      "prospect_confirmation", "health_sharing_request", "erasure_receipt", "member_invitation",
                      "request_received", "account_exists", "system_alert")
# Security messages are always delivered regardless of preference: nobody may
# switch off the message that activates their console account, confirms a new
# address, tells the old address that the account moved, or tells them their
# account was switched off. ("email_change" is the confirmation sent to the new
# address; "email_changed" is the warning sent to the old one afterwards.)
# The three V2 kinds are service messages about the person's own data — a
# saved result, a request to share, a deletion — not updates anyone opted into.
TRANSACTIONAL_KINDS = frozenset({"email_verification", "password_reset",
                                 "admin_invitation", "email_change", "email_changed", "password_changed", "account_deactivated",
                                 "prospect_confirmation", "health_sharing_request", "erasure_receipt", "member_invitation",
                                 "account_exists"})

# Outbox states for the commit-first path.
QUEUED, SENDING, RETRY, SENT, FAILED, SKIPPED = "queued", "sending", "retry", "sent", "failed", "skipped"
MAX_ATTEMPTS = 5
# Minutes to wait after the 1st, 2nd, 3rd, 4th failed attempt.
BACKOFF_MINUTES = (1, 5, 30, 120)
# A dispatcher that died mid-send leaves a row in `sending`; after this long it
# is handed out again. (A provider that accepted the message but whose answer
# was lost would then be asked twice — the duplicate is the lesser harm than a
# message that silently never goes.)
STALE_SENDING = timedelta(minutes=10)
# One run of the scheduled delivery stops starting new sends after this long,
# so a relay that answers every message at its timeout cannot keep the job
# running into the next one. What is left is still due next time.
DISPATCH_BUDGET_SECONDS = 300.0
# ...and after this many sends in a row that the transport refused: the relay
# is down, and asking it about every row just spends an attempt on each.
MAX_CONSECUTIVE_FAILURES = 5


# The daily cap (settings.email_daily_cap) never holds these: the email that
# tells a person somebody may be at risk now, the notice that tells an
# account's owner its password changed, and the one that says Veye is not well.
CAP_EXEMPT_KINDS = frozenset({"companion_escalation", "password_changed", "system_alert"})
# A message held by the cap is looked at again after this long.
CAP_HOLD = timedelta(hours=1)
CAP_HELD_NOTE = "Held: the daily email cap was reached. It is sent once the last 24 hours allow it."

log = logging.getLogger("veye.notifications")
_cap_logged_at: float | None = None
_cap_log_lock = threading.Lock()


def _log_cap_reached(cap: int) -> None:
    """One ERROR line an hour per process, however many messages are held."""
    global _cap_logged_at
    with _cap_log_lock:
        now = time.monotonic()
        if _cap_logged_at is not None and now - _cap_logged_at < CAP_HOLD.total_seconds():
            return
        _cap_logged_at = now
    log.error("Daily email cap reached: %s messages sent in the last 24 hours. Further messages are held as "
              "retry (security and crisis messages excepted) until the window allows them.", cap)


class DuplicateNotification(Exception):
    """A message with this idempotency key was already queued."""


class NotificationService:
    def __init__(self, db: Session, provider: EmailProvider, *, daily_cap: int | None = None) -> None:
        self.db = db
        self.provider = provider
        if daily_cap is None:
            from app.core.config import settings

            daily_cap = settings.email_daily_cap
        self.daily_cap = max(0, int(daily_cap or 0))

    # ---- preferences --------------------------------------------------------
    def preferences(self, user_id: UUID) -> dict[str, bool]:
        rows = self.db.query(NotificationPreference).filter(NotificationPreference.user_id == user_id).all()
        stored = {row.kind: row.email_enabled for row in rows}
        return {kind: stored.get(kind, True) for kind in NOTIFICATION_KINDS}

    def set_preference(self, user_id: UUID, kind: str, email_enabled: bool) -> None:
        if kind not in NOTIFICATION_KINDS:
            raise ValueError(f"Unknown notification kind '{kind}'")
        row = (
            self.db.query(NotificationPreference)
            .filter(NotificationPreference.user_id == user_id, NotificationPreference.kind == kind)
            .one_or_none()
        )
        if row is None:
            # Two quick taps arrive together: both find no row and both insert.
            # The second meets the unique key, so it updates the row the first
            # wrote instead of answering 500 (human test, 26 Dec 2026).
            from sqlalchemy.exc import IntegrityError

            try:
                with self.db.begin_nested():
                    self.db.add(NotificationPreference(user_id=user_id, kind=kind, email_enabled=email_enabled))
                return
            except IntegrityError:
                row = (
                    self.db.query(NotificationPreference)
                    .filter(NotificationPreference.user_id == user_id, NotificationPreference.kind == kind)
                    .one()
                )
        row.email_enabled = email_enabled
        self.db.flush()

    # ---- reading ----------------------------------------------------------------
    def latest_outbox(self, notification_id: UUID) -> NotificationOutbox | None:
        return (
            self.db.query(NotificationOutbox)
            .filter(NotificationOutbox.notification_id == notification_id)
            .order_by(NotificationOutbox.created_at.desc())
            .first()
        )

    # ---- commit-first delivery ------------------------------------------------
    def queue(self, kind: str, *, to_email: str, subject: str, text: str, html: str | None = None,
              context: dict | None = None, user: UserAccount | None = None,
              idempotency_key: str | None = None) -> NotificationOutbox:
        """Write the message and its outbox row; send nothing. The caller
        commits, then calls `dispatch`. With an `idempotency_key`, a second
        queue of the same message raises DuplicateNotification — the unique
        constraint decides, so two concurrent callers cannot both queue it."""
        if kind not in NOTIFICATION_KINDS:
            raise ValueError(f"Unknown notification kind '{kind}'")
        if idempotency_key is not None:
            existing = (self.db.query(Notification)
                        .filter(Notification.idempotency_key == idempotency_key).one_or_none())
            if existing is not None:
                raise DuplicateNotification(idempotency_key)
        now = datetime.now(timezone.utc)
        notification = Notification(user_id=user.id if user is not None else None, kind=kind, channel="email",
                                    subject=subject, body_text=text, body_html=html, context=context or {},
                                    idempotency_key=idempotency_key)
        self.db.add(notification)
        self.db.flush()
        outbox = NotificationOutbox(notification_id=notification.id, to_email=to_email, provider=self.provider.name,
                                    status=QUEUED, next_attempt_at=now)
        self.db.add(outbox)
        self.db.flush()
        if user is not None and kind not in TRANSACTIONAL_KINDS and not self.preferences(user.id).get(kind, True):
            outbox.status = SKIPPED
            outbox.last_error = "Disabled by the recipient's notification preference."
            outbox.next_attempt_at = None
            self.db.flush()
        return outbox

    def dispatch(self, outbox_id: UUID) -> NotificationOutbox | None:
        """Send one queued row. Call only after the transaction that queued it
        committed. Claims the row with a conditional update first, so two
        dispatchers never send the same row; commits its own outcome."""
        outbox, _ = self._dispatch(outbox_id)
        return outbox

    def _dispatch(self, outbox_id: UUID) -> tuple[NotificationOutbox | None, bool]:
        """(the row afterwards, whether this call sent it).

        Three short transactions: the claim, a read of what to send, the
        outcome. The provider is called between the second and the third, with
        no transaction open and so no pooled connection held by this session.

        Over the daily cap, the row is not claimed: it is left as `retry` for
        an hour later, with no attempt spent and nothing called sent."""
        if self._held_by_cap(outbox_id):
            outbox = self.db.get(NotificationOutbox, outbox_id, populate_existing=True)
            self.db.commit()
            return outbox, False
        claimed = (self.db.query(NotificationOutbox)
                   .filter(NotificationOutbox.id == outbox_id, NotificationOutbox.status.in_((QUEUED, RETRY)))
                   .update({"status": SENDING, "attempts": NotificationOutbox.attempts + 1,
                            "next_attempt_at": datetime.now(timezone.utc)}, synchronize_session=False))
        self.db.commit()
        outbox = self.db.get(NotificationOutbox, outbox_id, populate_existing=True)
        if outbox is None or not claimed:
            self.db.commit()
            return outbox, False
        notification = outbox.notification
        message = EmailMessage(to=outbox.to_email, subject=notification.subject, text=notification.body_text,
                               html=notification.body_html,
                               from_name=(notification.context or {}).get("from_name"))
        fallback_provider = outbox.provider
        self.db.commit()  # nothing is held while the mail server answers
        try:
            result = self.provider.send(message)
            accepted, error, message_id, provider = result.accepted, result.error, result.message_id, result.provider
        except Exception as exc:  # a provider bug must not leave the row "sending" for ever
            accepted, error, message_id, provider = False, f"{type(exc).__name__}: {str(exc)[:300]}", None, fallback_provider
        outbox = self.db.get(NotificationOutbox, outbox_id, populate_existing=True)
        if outbox is None:  # erased while it was being sent
            self.db.commit()
            return None, True
        now = datetime.now(timezone.utc)
        outbox.provider = provider
        if accepted:
            outbox.status = SENT
            outbox.sent_at = now
            outbox.provider_message_id = message_id
            outbox.last_error = None
            outbox.next_attempt_at = None
        else:
            # Not given up on: a relay that is briefly down, or credentials
            # rotated an hour later, must not lose a verification or reset
            # email for good. Marked failed only after MAX_ATTEMPTS.
            outbox.last_error = error
            if outbox.attempts >= MAX_ATTEMPTS:
                outbox.status = FAILED
                outbox.next_attempt_at = None
            else:
                outbox.status = RETRY
                outbox.next_attempt_at = now + timedelta(minutes=BACKOFF_MINUTES[min(outbox.attempts, len(BACKOFF_MINUTES)) - 1])
        self.db.commit()
        return outbox, True

    def _held_by_cap(self, outbox_id: UUID) -> bool:
        """Whether the daily cap holds this message back; if it does, the row
        says so and waits. Exempt kinds are never held."""
        if not self.daily_cap:
            return False
        row = (self.db.query(NotificationOutbox.status, Notification.kind)
               .join(Notification, Notification.id == NotificationOutbox.notification_id)
               .filter(NotificationOutbox.id == outbox_id).one_or_none())
        if row is None or row.status not in (QUEUED, RETRY) or row.kind in CAP_EXEMPT_KINDS:
            return False
        now = datetime.now(timezone.utc)
        sent = (self.db.query(func.count(NotificationOutbox.id))
                .filter(NotificationOutbox.status == SENT, NotificationOutbox.sent_at >= now - timedelta(hours=24))
                .scalar() or 0)
        if sent < self.daily_cap:
            return False
        (self.db.query(NotificationOutbox)
         .filter(NotificationOutbox.id == outbox_id, NotificationOutbox.status.in_((QUEUED, RETRY)))
         .update({"status": RETRY, "next_attempt_at": now + CAP_HOLD, "last_error": CAP_HELD_NOTE},
                 synchronize_session=False))
        self.db.commit()
        _log_cap_reached(self.daily_cap)
        return True

    def dispatch_due(self, *, now: datetime | None = None, limit: int = 100, dry_run: bool = False,
                     budget_seconds: float = DISPATCH_BUDGET_SECONDS,
                     max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
                     clock: Callable[[], float] = time.monotonic) -> dict:
        """The scheduled job: everything queued or due for a retry, plus rows a
        dead dispatcher left in `sending` — at most `limit` of each.

        A run stops starting sends once `budget_seconds` have passed, or after
        `max_consecutive_failures` refusals in a row; either way what is left
        stays due and the counts say why the run stopped."""
        now = now or datetime.now(timezone.utc)
        started = clock()
        stale = (self.db.query(NotificationOutbox)
                 .filter(NotificationOutbox.status == SENDING, NotificationOutbox.next_attempt_at.is_not(None),
                         NotificationOutbox.next_attempt_at <= now - STALE_SENDING)
                 .order_by(NotificationOutbox.next_attempt_at, NotificationOutbox.id).limit(limit).all())
        due = (self.db.query(NotificationOutbox.id)
               .filter(NotificationOutbox.status.in_((QUEUED, RETRY)),
                       or_(NotificationOutbox.next_attempt_at.is_(None), NotificationOutbox.next_attempt_at <= now))
               .order_by(NotificationOutbox.created_at, NotificationOutbox.id).limit(limit).all())
        if dry_run:
            return {"due": len(due), "stale": len(stale), "sent": 0, "failed": 0}
        # Handed back as due, not sent here: the loop below reaches them in
        # turn, and a run that stops early leaves them for the next one.
        for row in stale:
            row.status = RETRY
        self.db.commit()
        ids = [row_id for (row_id,) in due] + [row.id for row in stale]
        sent = failed = in_a_row = 0
        stopped = None
        for outbox_id in dict.fromkeys(ids):
            if clock() - started >= budget_seconds:
                stopped = "time budget"
                break
            if in_a_row >= max_consecutive_failures:
                stopped = "transport failing"
                break
            outcome, attempted = self._dispatch(outbox_id)
            if not attempted or outcome is None:
                continue
            if outcome.status == SENT:
                sent += 1
                in_a_row = 0
            elif outcome.status in (RETRY, FAILED):
                failed += 1
                in_a_row += 1
        counts = {"due": len(due), "stale": len(stale), "sent": sent, "failed": failed}
        if stopped:
            counts["stopped"] = stopped
        return counts


def deliver_after(outbox_ids: list[UUID]) -> None:
    """For a background task, after the person has their answer: a mail server
    that takes its time keeps nobody waiting. Anything not sent here is picked
    up by the scheduled delivery."""
    from app.core.runtime import get_runtime
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        service = NotificationService(db, get_runtime().email)
        for outbox_id in outbox_ids:
            service.dispatch(outbox_id)
