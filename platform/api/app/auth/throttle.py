"""Brute-force protection for sign-in.

Guessing a password is the one attack every deployment gets for free, and the
development provider holds the passwords itself, so the limit belongs here
rather than in a proxy nobody has configured yet.

Two counters over the same rolling window:

  * per **identity** — the address that was typed, whether or not an account
    exists for it, so probing a real account is no cheaper than probing a
    made-up one. A successful sign-in clears it: the person who knows the
    password is never locked out by their own typos.
  * per **client address** — a higher limit that catches one source spraying
    many accounts. Success never clears this one, or spraying would reset it
    by hitting any correct password.

The refusal is deliberately identical for a locked identity and a wrong
password beyond saying to wait: it must not become a way to discover which
addresses exist.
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

    def locked(self, email: str | None, client_ip: str) -> Lockout | None:
        """The lockout in force for this attempt, if any. Called before the
        password is looked at, so a locked identity costs the attacker a
        request and tells them nothing.

        `email` is None when the caller named no identity — a token sign-in
        presents a credential, not an address. Then there is no identity
        counter to consult and only the address one applies: counting every
        failure in the window instead would lock out everybody at once."""
        if self.settings.sign_in_max_failures <= 0:
            return None
        since = datetime.now(timezone.utc) - self._window
        if email:
            # The tight limit counts an identity FROM ONE ADDRESS. Counted on
            # the email alone, anybody who knew an administrator's address
            # could keep that administrator locked out indefinitely with ten
            # requests every quarter of an hour. Many addresses guessing one
            # identity still meet a ceiling, ten times higher.
            count, oldest = self._failures(since, email=email, client_ip=client_ip if client_ip else None)
            if count >= self.settings.sign_in_max_failures:
                return Lockout(scope="identity", retry_after=self._retry_after(oldest))
            if client_ip:
                count, oldest = self._failures(since, email=email)
                if count >= self.settings.sign_in_max_failures * IDENTITY_CEILING_FACTOR:
                    return Lockout(scope="identity", retry_after=self._retry_after(oldest))
        if client_ip:
            count, oldest = self._failures(since, client_ip=client_ip)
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
            # The person proved they know the password: their own failures stop
            # counting. The address counter is left alone on purpose.
            self._clear_identity(identity)
        self.db.flush()

    # ---- internals ------------------------------------------------------------------
    def _failures(self, since: datetime, *, email: str | None = None,
                  client_ip: str | None = None) -> tuple[int, datetime | None]:
        """How many failures match, and the oldest of them: one aggregate row,
        not every attempt loaded on every sign-in."""
        query = (self.db.query(func.count(SignInAttempt.id), func.min(SignInAttempt.created_at))
                 .filter(SignInAttempt.succeeded.is_(False), SignInAttempt.created_at >= since))
        if email is not None:
            query = query.filter(SignInAttempt.email == email.strip().lower())
        if client_ip is not None:
            query = query.filter(SignInAttempt.client_ip == client_ip)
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

    def _clear_identity(self, email: str) -> None:
        (self.db.query(SignInAttempt)
         .filter(SignInAttempt.email == email.strip().lower(), SignInAttempt.succeeded.is_(False))
         .delete(synchronize_session=False))
