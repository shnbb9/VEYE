"""Brute-force protection for sign-in.

Guessing a password is the one attack every deployment gets for free, and the
development provider holds the passwords itself, so the limit belongs here
rather than in a proxy nobody has configured yet.

Two counters over the same rolling window:

  * per **identity** — the address that was typed, whether or not an account
    exists for it, so probing a real account is no cheaper than probing a
    made-up one. A successful sign-in clears the failures from the address it
    came from: the person who knows the password is never locked out by their
    own typos, and does not wipe what somebody elsewhere has been trying.
  * per **client address** — a higher limit that catches one source spraying
    many accounts. Success never clears this one, or spraying would reset it
    by hitting any correct password.

The refusal is deliberately identical for a locked identity and a wrong
password beyond saying to wait: it must not become a way to discover which
addresses exist.

**An attempt is counted before its password is checked** (`begin`). Counted
afterwards, a burst sent in parallel all read the counter before any of them
had written to it, and every one of them was checked: twenty guesses at once
against a limit of five. Each attempt is written and committed as a failure
first, the lockout is read with everyone else's attempts in it, and only a
correct password turns its own row into a success.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import Index, Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import Settings
from app.db.base import Base
from app.core.rate_limit import client_address  # noqa: F401 - the one place an address is read


class SignInAttempt(Base):
    __tablename__ = "auth_sign_in_attempts"
    __table_args__ = (Index("ix_auth_sign_in_attempts_created_at", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    client_ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    portal: Mapped[str] = mapped_column(String(16), nullable=False)
    succeeded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 default=lambda: datetime.now(timezone.utc))


# Many client addresses together may fail this many times the per-address
# identity limit before the identity is locked for everyone.
IDENTITY_CEILING_FACTOR = 10


@dataclass(frozen=True)
class Lockout:
    """Why a sign-in was refused before the password was even checked."""

    scope: str          # identity | address
    retry_after: int    # whole seconds


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


class SignInThrottle:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    @property
    def _window(self) -> timedelta:
        return timedelta(minutes=self.settings.sign_in_window_minutes)

    def begin(self, *, email: str | None, client_ip: str, portal: str) -> uuid.UUID:
        """Write this attempt as a failure before anything is checked. The
        caller commits it, so a parallel attempt sees it, and then asks
        `locked(..., exclude=<this id>)`."""
        row = SignInAttempt(email=(email or "").strip().lower(), client_ip=client_ip or "", portal=portal,
                            succeeded=False)
        self.db.add(row)
        self.db.flush()
        return row.id

    def withdraw(self, attempt_id: uuid.UUID) -> None:
        """A refused-by-lockout attempt never reached the password, so it is
        not kept as one: a lockout must not extend itself."""
        self.db.query(SignInAttempt).filter(SignInAttempt.id == attempt_id).delete(synchronize_session=False)
        self.db.flush()

    def succeeded(self, attempt_id: uuid.UUID, *, email: str | None, client_ip: str) -> None:
        """The password was right: this attempt becomes a success, and this
        identity's failures FROM THIS ADDRESS stop counting. Failures from
        other addresses, and the address counter, are left alone on purpose."""
        identity = (email or "").strip().lower()
        self.db.query(SignInAttempt).filter(SignInAttempt.id == attempt_id).update(
            {"succeeded": True, "email": identity}, synchronize_session=False)
        if identity:
            self._clear_identity(identity, client_ip or "")
        self.db.flush()

    def locked(self, email: str | None, client_ip: str, *, exclude: uuid.UUID | None = None) -> Lockout | None:
        """The lockout in force for this attempt, if any. Called before the
        password is looked at, so a locked identity costs the attacker a
        request and tells them nothing.

        `email` is None when the caller named no identity — a token sign-in
        presents a credential, not an address. Then there is no identity
        counter to consult and only the address one applies: counting every
        failure in the window instead would lock out everybody at once.

        `exclude` is the caller's own attempt from `begin`, so the limits mean
        what they meant before attempts were written first."""
        if self.settings.sign_in_max_failures <= 0:
            return None
        since = datetime.now(timezone.utc) - self._window
        if email:
            # The tight limit counts an identity FROM ONE ADDRESS. Counted on
            # the email alone, anybody who knew an administrator's address
            # could keep that administrator locked out indefinitely with ten
            # requests every quarter of an hour. Many addresses guessing one
            # identity still meet a ceiling, ten times higher.
            count, oldest = self._failures(since, email=email, client_ip=client_ip if client_ip else None,
                                           exclude=exclude)
            if count >= self.settings.sign_in_max_failures:
                return Lockout(scope="identity", retry_after=self._retry_after(oldest))
            if client_ip:
                count, oldest = self._failures(since, email=email, exclude=exclude)
                if count >= self.settings.sign_in_max_failures * IDENTITY_CEILING_FACTOR:
                    return Lockout(scope="identity", retry_after=self._retry_after(oldest))
        if client_ip:
            count, oldest = self._failures(since, client_ip=client_ip, exclude=exclude)
            if count >= self.settings.sign_in_max_failures_per_address:
                return Lockout(scope="address", retry_after=self._retry_after(oldest))
        return None

    def record(self, *, email: str | None, client_ip: str, portal: str, succeeded: bool) -> None:
        # An attempt that named no identity is stored under the empty address:
        # it still counts against the client address, which is the only counter
        # that can see it.
        identity = (email or "").strip().lower()
        self.db.add(SignInAttempt(email=identity, client_ip=client_ip or "",
                                  portal=portal, succeeded=succeeded))
        if succeeded and identity:
            # The person proved they know the password: their own failures
            # from this address stop counting. The address counter is left
            # alone on purpose.
            self._clear_identity(identity, client_ip or "")
        self.db.flush()

    # ---- internals ------------------------------------------------------------------
    def _failures(self, since: datetime, *, email: str | None = None, client_ip: str | None = None,
                  exclude: uuid.UUID | None = None) -> tuple[int, datetime | None]:
        """How many failures match, and the oldest of them: one aggregate row,
        not every attempt loaded on every sign-in."""
        query = (self.db.query(func.count(SignInAttempt.id), func.min(SignInAttempt.created_at))
                 .filter(SignInAttempt.succeeded.is_(False), SignInAttempt.created_at >= since))
        if email is not None:
            query = query.filter(SignInAttempt.email == email.strip().lower())
        if client_ip is not None:
            query = query.filter(SignInAttempt.client_ip == client_ip)
        if exclude is not None:
            query = query.filter(SignInAttempt.id != exclude)
        count, oldest = query.one()
        return int(count or 0), oldest

    def _retry_after(self, oldest_at: datetime | None) -> int:
        """When the oldest failure leaves the window, the attempt that follows
        it is allowed again."""
        if oldest_at is None:
            return 1
        oldest = _aware(oldest_at)
        seconds = (oldest + self._window - datetime.now(timezone.utc)).total_seconds()
        return max(1, int(seconds) + 1)

    def _clear_identity(self, email: str, client_ip: str) -> None:
        (self.db.query(SignInAttempt)
         .filter(SignInAttempt.email == email.strip().lower(), SignInAttempt.client_ip == client_ip,
                 SignInAttempt.succeeded.is_(False))
         .delete(synchronize_session=False))
