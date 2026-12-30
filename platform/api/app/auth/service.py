"""AuthService: sign-up, sign-in, sign-out, email verification and password
reset on top of the development session provider and the notification
foundation. Business rules live here; the HTTP layer only maps them.

One service, two portals: `sign_in(..., portal=)` verifies the same password
the same way and then requires the access that portal needs — a member
profile for the member application, administrator access for the console.
The portal the person chose decides where they land; the account's flags
never redirect them."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import AuthToken, UserAccount
from app.auth.password import hash_password, needs_rehash, verify_password
from app.auth.principal import PORTAL_ADMIN, PORTAL_MEMBER, PORTALS, ROLE_ADMIN, ROLE_MEMBER
from app.auth.provider import DevelopmentSessionAuthProvider, IssuedSession, hash_token, new_token
from app.core.config import Settings
from app.members.models import Member
from app.notifications import templates
from app.notifications.service import QUEUED, NotificationService, deliver_after

if TYPE_CHECKING:
    from fastapi import BackgroundTasks

    from app.core.rate_limit import RateLimiter

log = logging.getLogger("veye.auth")

PURPOSE_VERIFY = "verify_email"
PURPOSE_RESET = "reset_password"
# An invitation to the admin console: administrator access is provisioned by
# someone who already has it, never self-served.
PURPOSE_ADMIN_INVITE = "admin_invite"
# Confirming a new email address. The link goes to the NEW address, so the
# account only moves when the person holding that mailbox uses it.
PURPOSE_EMAIL_CHANGE = "change_email"


class AuthError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class AccountExists(AuthError):
    """The address already has an account (checked, or lost a race for it).
    Sign-up does not say so; other callers of `create_member_account` do."""

    def __init__(self) -> None:
        super().__init__(409, "An account with this email address already exists. Try signing in instead.")


class EmailUnverified(AuthError):
    """The member portal's password was right but the address was never
    proven. No session; the route sends a fresh link (`resend_verification`)."""

    code = "email_unverified"

    def __init__(self, user: UserAccount) -> None:
        super().__init__(403, "Please verify your email address first. We've sent you a new link.")
        self.user = user


@dataclass(frozen=True)
class DeliveryStatus:
    kind: str
    status: str  # queued | sent | retry | failed | skipped
    detail: str | None = None
    # The outbox row, for sending it after the commit. Not part of any answer.
    outbox_id: UUID | None = field(default=None, repr=False, compare=False)

    def public(self) -> dict:
        return {"kind": self.kind, "status": self.status, "detail": self.detail}


@dataclass(frozen=True)
class SignUpInput:
    first_name: str
    last_name: str
    email: str
    password: str
    phone: str | None = None
    postal_code: str | None = None


@lru_cache(maxsize=1)
def _timing_hash() -> str:
    """A hash nobody's password matches, checked when there is no account, so
    an unknown address costs the same argon2 time as a wrong password."""
    return hash_password(new_token())


def normalise_email(value: str) -> str:
    return value.strip().lower()


class AuthService:
    def __init__(self, db: Session, provider: DevelopmentSessionAuthProvider, notifications: NotificationService,
                 settings: Settings) -> None:
        self.db = db
        self.provider = provider
        self.notifications = notifications
        self.settings = settings
        # Messages this service queued in the caller's transaction and has not
        # sent yet. The caller commits, then `deliver_now` or `deliver_later`.
        self._unsent: list[UUID] = []

    # ---- accounts -------------------------------------------------------------------
    def find_by_email(self, email: str) -> UserAccount | None:
        return self.db.query(UserAccount).filter(UserAccount.email == normalise_email(email)).one_or_none()

    def create_member_account(self, data: SignUpInput, *, synthetic: bool = False,
                              email_verified: bool = False, admin_access: bool = False) -> UserAccount:
        email = normalise_email(data.email)
        if self.find_by_email(email) is not None:
            raise AccountExists()
        self.check_password(data.password)
        password_hash = hash_password(data.password)
        member = Member(email=email, display_name=f"{data.first_name.strip()} {data.last_name.strip()}".strip())
        user = UserAccount(
            email=email, password_hash=password_hash, role=ROLE_MEMBER,
            first_name=data.first_name.strip(), last_name=data.last_name.strip(),
            phone=(data.phone or "").strip() or None, postal_code=(data.postal_code or "").strip() or None,
            is_synthetic=synthetic, admin_access=admin_access,
            email_verified_at=datetime.now(timezone.utc) if email_verified else None,
        )
        # Two sign-ups for one address at the same moment both pass the check
        # above; the unique constraints decide, and the loser is told what the
        # check would have told it rather than getting a 500.
        try:
            with self.db.begin_nested():
                self.db.add(member)
                self.db.flush()
                user.member_id = member.id
                self.db.add(user)
                self.db.flush()
        except IntegrityError as exc:
            raise AccountExists() from exc
        return user

    def create_admin_account(self, *, first_name: str, last_name: str, email: str, password: str,
                             synthetic: bool = False) -> UserAccount:
        email = normalise_email(email)
        if self.find_by_email(email) is not None:
            raise AuthError(409, "An account with this email address already exists.")
        self.check_password(password)
        user = UserAccount(
            email=email, password_hash=hash_password(password), role=ROLE_ADMIN, admin_access=True,
            first_name=first_name, last_name=last_name, member_id=None, is_synthetic=synthetic,
            email_verified_at=datetime.now(timezone.utc),
        )
        self.db.add(user)
        self.db.flush()
        return user

    def grant_admin_access(self, user: UserAccount) -> UserAccount:
        """Administrator access is provisioned by the system, never self-served.
        The account keeps its member profile: the same person may use both."""
        user.admin_access = True
        self.db.flush()
        return user

    def sign_up(self, data: SignUpInput, *, limiter: "RateLimiter | None" = None) -> UserAccount | None:
        """Member sign-up only; there is no admin self-registration. Returns
        the new account, or None when the address already had one.

        Nobody is signed in by it (owner, 24 Dec 2026): a member signs in
        once the address is proven. And it never says whether the address had
        an account. All three cases check the password the same way, do the
        same argon2 work and queue one email, which the caller sends after the
        answer:
          * a new address: the account and member profile, and the
            verification link (the welcome follows verification);
          * an account never verified: a fresh verification link, at most so
            many an hour. With another password than the first time the first
            one stays as it is until the link is opened (UAT, 30 Dec 2026: two
            sign-ups left nobody able to sign in). It is then dropped: one of
            the two may not own the address, so whoever opens the link chooses
            a new one (`password_to_choose`);
          * a verified account: its owner is told somebody tried, at most so
            many an hour."""
        self.check_password(data.password)
        existing = self.find_by_email(data.email)
        if existing is None:
            try:
                user = self.create_member_account(data)
            except AccountExists:
                # Lost a race for the address: that sign-up stands, and this
                # one is answered as an existing address is.
                existing = self.find_by_email(data.email)
                if existing is None:
                    raise
            else:
                self.send_verification(user)
                return user
        elif existing.email_verified_at is None and existing.password_hash and not existing.admin_access:
            # One piece of argon2 work, as in the other cases.
            if not verify_password(existing.password_hash, data.password):
                existing.password_contested = True
                self.db.flush()
        else:
            hash_password(data.password)  # the hashing a new account costs, so both take as long
        if existing.is_active and existing.email_verified_at is None and existing.member_id is not None:
            self.resend_verification(existing, limiter)
        elif existing.is_active and existing.email_verified_at is not None:
            self._tell_owner_of_attempt(existing, limiter)
        return None

    def resend_verification(self, user: UserAccount, limiter: "RateLimiter | None") -> DeliveryStatus | None:
        """A fresh verification link for an account that has not proven its
        address, at most so many an hour per account whoever asks (sign-up,
        a refused sign-in, the resend button). None when over that or when
        there is nothing to send."""
        if user.email_verified_at is not None or not user.is_active:
            return None
        if limiter is not None:
            subject = str(user.id)  # the same counter as the signed-in resend button
            if limiter.check("resend_verification", subject=subject) is not None:
                return None
            limiter.record("resend_verification", subject=subject)
        return self.send_verification(user)

    def _tell_owner_of_attempt(self, user: UserAccount, limiter: "RateLimiter | None") -> DeliveryStatus | None:
        if limiter is not None:
            subject = f"account-exists:{user.id}"
            if limiter.check("resend_verification", subject=subject) is not None:
                return None
            limiter.record("resend_verification", subject=subject)
        rendered = templates.account_exists(user.first_name, self.settings.web_base_url, self._support_email())
        return self._notify(user, "account_exists", rendered)

    def sign_in(self, email: str, password: str, *, portal: str, remember: bool) -> tuple[UserAccount, IssuedSession]:
        if portal not in PORTALS:
            raise AuthError(400, "Unknown sign-in portal.")
        user = self.find_by_email(email)
        # Same failure for an unknown address and a wrong password, in the same
        # time: without a hash to check, an unknown address answered at once
        # and the delay alone said which addresses have an account.
        if user is None or not user.password_hash:
            verify_password(_timing_hash(), password)
            raise AuthError(401, "That email address and password do not match.")
        # The password is checked first, always: answering a deactivated
        # account before the hash would make it the fast one, and the delay
        # would say which addresses those are (security review, 22 Dec 2026).
        password_ok = verify_password(user.password_hash, password)
        if not password_ok or not user.is_active:
            raise AuthError(401, "That email address and password do not match.")
        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        # The password is right; now the portal's own access requirement.
        if portal == PORTAL_MEMBER and not user.member_access:
            raise AuthError(403, "This account does not have a Veye member profile. Administrators sign in through the admin console.")
        if portal == PORTAL_MEMBER and user.member_archived:
            raise AuthError(403, "This member account is archived. Write to the Veye team to have it restored.")
        # A member signs in only with a proven address (owner, 24 Dec 2026);
        # the password is right, so this says so and the route sends a link.
        # The console is unchanged: an administrator's address is proven by
        # accepting the invitation it was sent to.
        if portal == PORTAL_MEMBER and user.email_verified_at is None:
            raise EmailUnverified(user)
        if portal == PORTAL_ADMIN and not user.admin_access:
            raise AuthError(403, "This account does not have administrator access to the Veye console.")
        issued = self.provider.issue(self.db, user, portal=portal, remember=remember)
        return user, issued

    def sign_in_with_identity(self, id_token: str, *, portal: str, remember: bool,
                              verifier, mfa_required: bool, accepted_factors) -> tuple[UserAccount, IssuedSession]:
        """Sign in with a Google Identity Platform ID token.

        Authentication is Google's; everything after it is unchanged. The same
        portal rules, the same account state checks and the same VEYE session
        as a password sign-in — a token proves who, never what.

        A token never creates an account. Members sign up through VEYE and
        administrator access is provisioned, so an identity nobody has an
        account for is simply refused.
        """
        from app.auth.identity import IdentityError, second_factor_accepted

        if portal not in PORTALS:
            raise AuthError(400, "Unknown sign-in portal.")
        if verifier is None:
            raise AuthError(409, "This deployment does not accept identity provider sign-in.")
        try:
            identity = verifier.verify(id_token)
        except IdentityError as exc:
            # One wording for every verification failure: expiry, a forged
            # signature, the wrong tenant and the wrong audience must not be
            # distinguishable from outside.
            log.info("identity sign-in refused: %s", exc)
            raise AuthError(401, "That sign-in could not be verified. Please sign in again.") from exc

        # The console is the higher-value portal, so its second-factor rule is
        # applied before the account is even looked up.
        if portal == PORTAL_ADMIN and not second_factor_accepted(identity, required=mfa_required,
                                                                 accepted=accepted_factors):
            raise AuthError(403, "The Veye console requires a second factor on your account.")

        user = self.db.query(UserAccount).filter(UserAccount.identity_subject == identity.subject).one_or_none()
        if user is None:
            user = self._link_identity(identity)
        if user is None or not user.is_active:
            raise AuthError(401, "That sign-in could not be verified. Please sign in again.")

        # Exactly the checks a password sign-in makes, in the same order.
        if portal == PORTAL_MEMBER and not user.member_access:
            raise AuthError(403, "This account does not have a Veye member profile. Administrators sign in through the admin console.")
        if portal == PORTAL_MEMBER and user.member_archived:
            raise AuthError(403, "This member account is archived. Write to the Veye team to have it restored.")
        if portal == PORTAL_ADMIN and not user.admin_access:
            raise AuthError(403, "This account does not have administrator access to the Veye console.")

        issued = self.provider.issue(self.db, user, portal=portal, remember=remember)
        return user, issued

    def _link_identity(self, identity) -> UserAccount | None:
        """First sign-in: attach the Google subject to the account that already
        holds that address.

        Only a verified address links, and only to an account that is not
        already linked to someone else. Controlling the mailbox already means
        controlling the account — that is what the reset link does — so this
        adds no reach that an attacker did not have. It adds no account and no
        access: an address VEYE has never seen is refused.
        """
        if not self.settings.identity_link_by_verified_email:
            return None
        if not identity.email or not identity.email_verified:
            return None
        user = self.find_by_email(identity.email)
        if user is None or user.identity_subject:
            return None
        user.identity_subject = identity.subject
        user.identity_linked_at = datetime.now(timezone.utc)
        # The address is proven by the provider now, so the account's own
        # verification is settled too.
        if user.email_verified_at is None:
            # Never verified means whoever registered it never proved the
            # mailbox. If that was somebody else, they still hold its password
            # and a "remember me" session; the person who does own the address
            # must not inherit an account a stranger can keep reading. Same
            # rule as an invitation accepted over an unverified registration.
            user.password_hash = hash_password(new_token())
            user.pending_email = None
            self.provider.revoke_all(self.db, user.id)
            user.email_verified_at = user.identity_linked_at
        self.db.flush()
        return user

    def sign_out(self, session_id: UUID | None) -> None:
        if session_id is not None:
            self.provider.revoke(self.db, session_id)

    # ---- email verification --------------------------------------------------------
    def send_verification(self, user: UserAccount) -> DeliveryStatus:
        raw = self._issue_token(user, PURPOSE_VERIFY, timedelta(hours=self.settings.email_verification_hours))
        link = f"{self.settings.web_base_url}/verify-email?token={raw}"
        rendered = templates.email_verification(user.first_name, link, self.settings.email_verification_hours)
        return self._notify(user, "email_verification", rendered)

    def send_welcome(self, user: UserAccount) -> DeliveryStatus:
        rendered = templates.welcome(user.first_name, self.settings.web_base_url)
        return self._notify(user, "welcome", rendered)

    def verify_email(self, raw_token: str) -> UserAccount:
        token = self._consume_token(raw_token, PURPOSE_VERIFY)
        user = token.user
        if user.email_verified_at is None:
            user.email_verified_at = datetime.now(timezone.utc)
            if user.password_contested:
                user.password_hash, user.password_contested = "", False
            # The welcome that sign-up used to send: once the address is real.
            if user.member_id is not None:
                self.send_welcome(user)
        self.db.flush()
        return user

    def password_to_choose(self, user: UserAccount) -> str | None:
        """For whoever has just proved the address of an account that two people
        signed up for: a key to the ordinary screen for a new password. None
        when the account has its own password, as nearly always."""
        if user.password_hash:
            return None
        self._invalidate_tokens(user, PURPOSE_RESET)
        return self._issue_token(user, PURPOSE_RESET, timedelta(minutes=self.settings.password_reset_minutes))

    # ---- password reset ---------------------------------------------------------------
    def request_password_reset(self, email: str, *, portal: str = PORTAL_MEMBER,
                               limiter: "RateLimiter | None" = None) -> DeliveryStatus | None:
        """Always safe to call: returns None for an unknown address so the API
        can answer identically either way. `portal` only decides which sign-in
        screen the person is returned to afterwards — the token grants nothing
        portal-specific and the reset itself is identical.

        With a `limiter`, one account is sent only so many links in the window
        whoever asks and from wherever: counted on the account's id, never on
        the address typed, and an account over it answers exactly as an
        unknown address does (None) so the cap says nothing either."""
        if portal not in PORTALS:
            portal = PORTAL_MEMBER
        user = self.find_by_email(email)
        if user is None or not user.is_active:
            return None
        if limiter is not None:
            subject = f"account:{user.id}"
            if limiter.check("forgot_password", subject=subject) is not None:
                return None
            limiter.record("forgot_password", subject=subject)
        # Only the newest link works: an older one still sitting in a mailbox
        # is one more way in.
        self._invalidate_tokens(user, PURPOSE_RESET)
        raw = self._issue_token(user, PURPOSE_RESET, timedelta(minutes=self.settings.password_reset_minutes))
        link = f"{self.settings.web_base_url}/reset-password?token={raw}"
        if portal == PORTAL_ADMIN:
            link += "&portal=admin"
        rendered = templates.password_reset(user.first_name, link, self.settings.password_reset_minutes)
        return self._notify(user, "password_reset", rendered)

    def reset_password(self, raw_token: str, new_password: str) -> UserAccount:
        self.check_password(new_password)
        token = self._consume_token(raw_token, PURPOSE_RESET)
        user = token.user
        user.password_hash, user.password_contested = hash_password(new_password), False
        # Every existing session ends: whoever held the old password is out,
        # and so does every other reset link issued before this one.
        self.provider.revoke_all(self.db, user.id)
        self._invalidate_tokens(user, PURPOSE_RESET)
        self.db.flush()
        # A failed send must not undo a change made correctly: recorded, not raised.
        self._notify(user, "password_changed", templates.password_changed_notice(user.first_name, self._support_email()))
        return user

    # ---- administrator invitations ----------------------------------------------------
    def invite_administrator(self, *, email: str, first_name: str, last_name: str,
                             invited_by: UserAccount | None) -> tuple[UserAccount, DeliveryStatus, bool]:
        """Create (or upgrade) an account that may use the console and email it
        a single-use activation link. Returns (account, delivery, created).

        An existing member can be invited: the same person then holds a member
        profile and administrator access, and the portal they sign in through
        still decides where they land. Nothing here grants a level of access —
        every administrator has exactly the same one.

        The invitation itself grants nothing. Anyone can register an address
        they do not own, so access that started at the invitation would hand
        the console to whoever registered it first; it starts when the link
        sent to that mailbox is used (`accept_admin_invitation`).

        `invited_by` is None only for the system's own provisioning (the
        `create-administrator` job), when there is nobody in the console yet."""
        email = normalise_email(email)
        first_name, last_name = first_name.strip(), last_name.strip()
        if not first_name:
            raise AuthError(422, "An administrator needs a first name.")
        existing = self.find_by_email(email)
        created = False
        if existing is None:
            # No usable password until the invitation is accepted: the account
            # cannot be signed into, only activated through the link.
            user = UserAccount(
                email=email, password_hash=hash_password(new_token()), role=ROLE_ADMIN, admin_access=False,
                first_name=first_name, last_name=last_name, member_id=None,
            )
            self.db.add(user)
            created = True
        else:
            user = existing
            if user.admin_access:
                raise AuthError(409, "That person already has administrator access.")
            if not user.is_active:
                raise AuthError(409, "That account is deactivated. Reactivate it before inviting them again.")
        user.invited_at = datetime.now(timezone.utc)
        user.invited_by_user_id = invited_by.id if invited_by is not None else None
        user.invitation_accepted_at = None
        self.db.flush()
        delivery = self._send_admin_invitation(user, invited_by)
        return user, delivery, created

    def resend_admin_invitation(self, user: UserAccount, invited_by: UserAccount) -> DeliveryStatus:
        if user.invitation_accepted_at is not None:
            raise AuthError(409, "That invitation has already been accepted.")
        if not user.is_active:
            raise AuthError(409, "That account is deactivated.")
        user.invited_at = datetime.now(timezone.utc)
        self.db.flush()
        return self._send_admin_invitation(user, invited_by)

    def revoke_admin_invitation(self, user: UserAccount) -> None:
        """Withdraw an invitation nobody has accepted yet. An invited-only
        account (no member profile) is switched off as well, so a stale row
        can never become a way in."""
        if user.invitation_accepted_at is not None:
            raise AuthError(409, "That invitation has already been accepted. Deactivate the account instead.")
        self._invalidate_tokens(user, PURPOSE_ADMIN_INVITE)
        user.admin_access = False
        user.invited_at = None
        if user.member_id is None:
            user.is_active = False
            user.deactivated_at = datetime.now(timezone.utc)
            self.provider.revoke_all(self.db, user.id)
        self.db.flush()

    def invitation_for(self, raw_token: str) -> UserAccount:
        """The account an unused invitation belongs to, for the activation
        screen. Reading it consumes nothing."""
        # A spent link that was never accepted was withdrawn, or replaced by a
        # newer invitation: say that, not "already used" (human test, 26 Dec 2026).
        token = self.db.query(AuthToken).filter(AuthToken.token_hash == hash_token(raw_token or "")).one_or_none()
        if (token is not None and token.purpose == PURPOSE_ADMIN_INVITE and token.used_at is not None
                and token.user is not None and token.user.invitation_accepted_at is None):
            raise AuthError(400, "This invitation was withdrawn or replaced by a newer one.")
        if (token is not None and token.purpose == PURPOSE_ADMIN_INVITE and token.used_at is not None
                and token.user is not None and token.user.invitation_accepted_at is not None):
            raise AuthError(400, "This invitation has already been accepted. Sign in to the console instead.")
        token = self._peek_token(raw_token, PURPOSE_ADMIN_INVITE)
        return token.user

    def accept_admin_invitation(self, raw_token: str, password: str) -> UserAccount:
        self.check_password(password)
        token = self._consume_token(raw_token, PURPOSE_ADMIN_INVITE)
        user = token.user
        if not user.is_active:
            raise AuthError(409, "That account is deactivated. Ask another administrator to reactivate it.")
        user.password_hash = hash_password(password)
        user.admin_access = True
        user.invitation_accepted_at = datetime.now(timezone.utc)
        if user.email_verified_at is None:
            user.email_verified_at = datetime.now(timezone.utc)
        # Anything issued before the password existed is worthless now.
        self.provider.revoke_all(self.db, user.id)
        self.db.flush()
        return user

    def _send_admin_invitation(self, user: UserAccount, invited_by: UserAccount | None) -> DeliveryStatus:
        self._invalidate_tokens(user, PURPOSE_ADMIN_INVITE)
        raw = self._issue_token(user, PURPOSE_ADMIN_INVITE, timedelta(hours=self.settings.admin_invitation_hours))
        link = f"{self.settings.web_base_url}/admin/accept-invitation?token={raw}"
        rendered = templates.admin_invitation(user.first_name, link, self.settings.admin_invitation_hours,
                                              (invited_by.display_name if invited_by else None) or "A Veye administrator")
        return self._notify(user, "admin_invitation", rendered)

    # ---- account state --------------------------------------------------------------------
    def set_account_active(self, user: UserAccount, *, active: bool, notify: bool = True) -> DeliveryStatus | None:
        """Switch an account on or off. Deactivating ends every live session at
        once — access is withdrawn now, not when the cookie happens to expire."""
        if user.is_active == active:
            return None
        user.is_active = active
        user.deactivated_at = None if active else datetime.now(timezone.utc)
        delivery = None
        if not active:
            self.provider.revoke_all(self.db, user.id)
            if notify:
                delivery = self._notify(user, "account_deactivated",
                                        templates.account_deactivated(user.first_name, self._support_email()))
        self.db.flush()
        return delivery

    # ---- the member's own credentials -------------------------------------------------------
    def change_password(self, user: UserAccount, *, current_password: str, new_password: str,
                        keep_session_id: UUID | None) -> int:
        """Change a password from inside the application. The person stays
        signed in where they are; every other session ends."""
        if not verify_password(user.password_hash, current_password):
            raise AuthError(403, "That current password is not right.")
        self.check_password(new_password)
        if verify_password(user.password_hash, new_password):
            raise AuthError(422, "Choose a password you have not used here before.")
        user.password_hash = hash_password(new_password)
        ended = self.provider.revoke_others(self.db, user.id, keep_session_id=keep_session_id)
        # A reset link asked for before the change would undo it.
        self._invalidate_tokens(user, PURPOSE_RESET)
        self.db.flush()
        self._notify(user, "password_changed", templates.password_changed_notice(user.first_name, self._support_email()))
        return ended

    def request_email_change(self, user: UserAccount, *, new_email: str, password: str) -> DeliveryStatus:
        """Ask to move the account to another address. Nothing changes until
        the link sent to that address is used."""
        if not verify_password(user.password_hash, password):
            raise AuthError(403, "That password is not right.")
        email = normalise_email(new_email)
        if email == user.email:
            raise AuthError(422, "That is already the address on this account.")
        if self.find_by_email(email) is not None:
            raise AuthError(409, "That email address is already in use.")
        self._invalidate_tokens(user, PURPOSE_EMAIL_CHANGE)
        user.pending_email = email
        self.db.flush()
        raw = self._issue_token(user, PURPOSE_EMAIL_CHANGE, timedelta(hours=self.settings.email_change_hours))
        link = f"{self.settings.web_base_url}/confirm-email?token={raw}"
        rendered = templates.email_change(user.first_name, link, self.settings.email_change_hours, email)
        # Deliberately sent to the NEW address, not the current one.
        return self._notify(user, "email_change", rendered, to_email=email)

    def cancel_email_change(self, user: UserAccount) -> None:
        self._invalidate_tokens(user, PURPOSE_EMAIL_CHANGE)
        user.pending_email = None
        self.db.flush()

    def confirm_email_change(self, raw_token: str) -> UserAccount:
        token = self._peek_token(raw_token, PURPOSE_EMAIL_CHANGE)
        user = token.user
        pending = user.pending_email
        if not pending:
            raise AuthError(400, "There is no pending email change for this account.")
        if self.find_by_email(pending) is not None:
            raise AuthError(409, "That email address has been taken since the change was requested.")
        self._consume_token(raw_token, PURPOSE_EMAIL_CHANGE)
        previous = user.email
        user.email = pending
        user.pending_email = None
        user.email_verified_at = datetime.now(timezone.utc)
        if user.member is not None:
            user.member.email = pending
        # The identity on the account moved: everyone signs in again, and a
        # reset link sent to the old mailbox no longer opens the account.
        self.provider.revoke_all(self.db, user.id)
        self._invalidate_tokens(user, PURPOSE_RESET)
        self.db.flush()
        # Only the new address was ever asked to confirm. The old one is told
        # afterwards, so an address change nobody authorised is visible to the
        # person who still holds that mailbox. A failed send must not undo a
        # change the member completed correctly, so it is recorded, not raised.
        if previous and previous.lower() != pending.lower():
            self._notify(user, "email_changed",
                         templates.email_changed_notice(user.first_name, previous, pending, self._support_email()),
                         to_email=previous)
        return user

    def _support_email(self) -> str | None:
        """The address the console maintains, for messages that go to people
        who cannot open the application — a deactivated account, or a mailbox
        that no longer signs in anywhere.

        Imported here rather than at module scope: product settings reach back
        into auth for the admin guard on their own routes."""
        try:
            from app.product_settings.routes import read_support

            return read_support(self.db).support_email or None
        except Exception:  # settings are a convenience here, never a blocker
            return None

    # ---- internals ----------------------------------------------------------------------
    def _invalidate_tokens(self, user: UserAccount, purpose: str) -> None:
        """Burn every unused token of this kind, so only the newest link works."""
        now = datetime.now(timezone.utc)
        rows = (self.db.query(AuthToken)
                .filter(AuthToken.user_id == user.id, AuthToken.purpose == purpose, AuthToken.used_at.is_(None))
                .all())
        for row in rows:
            row.used_at = now
        self.db.flush()

    def _peek_token(self, raw_token: str, purpose: str) -> AuthToken:
        """Validate a token without spending it."""
        token = self.db.query(AuthToken).filter(AuthToken.token_hash == hash_token(raw_token or "")).one_or_none()
        if token is None or token.purpose != purpose:
            raise AuthError(400, "This link is not valid. Request a new one.")
        if token.used_at is not None:
            raise AuthError(400, "This link has already been used. Request a new one.")
        expires_at = token.expires_at if token.expires_at.tzinfo else token.expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise AuthError(400, "This link has expired. Request a new one.")
        return token

    def check_password(self, password: str) -> None:
        if len(password) < self.settings.password_min_length:
            raise AuthError(422, f"Choose a password of at least {self.settings.password_min_length} characters.")
        # Length alone let twelve spaces, or one letter twelve times, through
        # (UAT 22 Dec 2026). These are refused; anything with some variety is
        # still the person's choice.
        if not password.strip():
            raise AuthError(422, "A password cannot be only spaces.")
        if len(set(password)) < 5:
            raise AuthError(422, "Choose a password with at least 5 different characters, not one character repeated.")
        if len(password) > 256:
            raise AuthError(422, "That password is too long.")

    def _issue_token(self, user: UserAccount, purpose: str, lifetime: timedelta) -> str:
        raw = new_token()
        self.db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=hash_token(raw),
                              expires_at=datetime.now(timezone.utc) + lifetime))
        self.db.flush()
        return raw

    def _consume_token(self, raw_token: str, purpose: str) -> AuthToken:
        # Locked and re-read: two requests presenting the same link at once
        # must not both find it unused. The second waits for the first to
        # commit and then sees `used_at`.
        token = (self.db.query(AuthToken).filter(AuthToken.token_hash == hash_token(raw_token or ""))
                 .with_for_update().populate_existing().one_or_none())
        if token is None or token.purpose != purpose:
            raise AuthError(400, "This link is not valid. Request a new one.")
        if token.used_at is not None:
            raise AuthError(400, "This link has already been used. Request a new one.")
        expires_at = token.expires_at if token.expires_at.tzinfo else token.expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise AuthError(400, "This link has expired. Request a new one.")
        token.used_at = datetime.now(timezone.utc)
        self.db.flush()
        return token

    def _notify(self, user: UserAccount, kind: str, rendered: templates.Rendered,
                *, to_email: str | None = None) -> DeliveryStatus:
        """Queue the message in the caller's transaction; nothing is sent here.
        The caller commits and then calls `deliver_now` (when the screen says
        whether it went) or `deliver_later` (when it does not). Whatever is not
        sent either way is picked up by the scheduled delivery."""
        outbox = self.notifications.queue(kind, to_email=to_email or user.email, subject=rendered.subject,
                                          text=rendered.text, html=rendered.html, user=user)
        if outbox.status == QUEUED:
            self._unsent.append(outbox.id)
        return DeliveryStatus(kind=kind, status=outbox.status, detail=outbox.last_error, outbox_id=outbox.id)

    # ---- after the commit ---------------------------------------------------------------
    def deliver_now(self, *deliveries: DeliveryStatus | None) -> list[DeliveryStatus | None]:
        """Send these queued messages and say what became of each. Call only
        after the commit: the mail server is asked with no transaction open."""
        out: list[DeliveryStatus | None] = []
        for delivery in deliveries:
            if delivery is None or delivery.outbox_id is None or delivery.outbox_id not in self._unsent:
                out.append(delivery)
                continue
            self._unsent.remove(delivery.outbox_id)
            outbox = self.notifications.dispatch(delivery.outbox_id)
            if outbox is None:
                out.append(DeliveryStatus(kind=delivery.kind, status="failed", detail="The message was not found."))
            else:
                out.append(DeliveryStatus(kind=delivery.kind, status=outbox.status, detail=outbox.last_error,
                                          outbox_id=outbox.id))
        return out

    def deliver_later(self, background: "BackgroundTasks") -> None:
        """Hand everything still unsent to a background task, after the answer
        has gone: nobody waits for a mail server, and an answer that comes
        back at the same moment whether or not a message was queued says
        nothing about the address. Call only after the commit."""
        if self._unsent:
            background.add_task(deliver_after, list(self._unsent))
            self._unsent.clear()
