from datetime import datetime
from uuid import UUID

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.assessments.schemas import HealthNumberAnswers

# The approved prototype's own address rule. Synthetic reserved domains
# (.test, .local) must remain valid for the local demo accounts.
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[A-Za-z]{2,}$")


def _email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 320 or not _EMAIL_RE.match(value):
        raise ValueError("Please enter a valid email address.")
    return value


EmailAddress = Annotated[str, AfterValidator(_email)]


class AccountOut(BaseModel):
    id: UUID
    email: str
    # Primary kind for display. Authorization uses the two access facts below.
    role: str
    first_name: str
    last_name: str
    member_id: UUID | None
    member_access: bool
    admin_access: bool
    # Which portal session produced this answer (member | admin); absent on
    # answers that are not tied to a session (verify-email).
    portal: str | None = None
    email_verified: bool
    # An address the member has asked to move to, not yet confirmed from that mailbox.
    pending_email: str | None = None
    is_synthetic: bool
    created_at: datetime
    phone: str | None = None
    postal_code: str | None = None
    # Changes whenever the photo is replaced or removed; None = no photo (the
    # UI shows the member's initial). The bytes come from /members/me/photo.
    photo_version: str | None = None
    # The crop editor's starting point: the original's size and the chosen
    # square (x, y, size). None = nothing to re-crop.
    photo_crop: dict[str, int] | None = None
    # Light, Dark or Match device: one choice per account, both portals.
    appearance: str = "device"


Appearance = Literal["light", "dark", "device"]


class AppearanceUpdate(BaseModel):
    """The signed-in person's own choice; nothing else is accepted."""

    model_config = ConfigDict(extra="forbid")
    appearance: Appearance


# Optional, but a number and a code when given (UAT 22 Dec 2026: "xyz!!" and
# "@@@@" were saved). Lenient on purpose: members are not all in one country.
_PHONE_CHARS = re.compile(r"^\+?[0-9 ().\-/]+$")
_POSTAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]{1,8}[A-Za-z0-9]$")


def _phone(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    digits = sum(ch.isdigit() for ch in value)
    if not _PHONE_CHARS.match(value) or not 7 <= digits <= 15:
        raise ValueError("Enter a phone number with 7 to 15 digits (spaces, +, -, brackets and dots are fine), or leave it empty.")
    return value


def _postal(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if not _POSTAL.match(value) or not any(ch.isdigit() for ch in value):
        raise ValueError("Enter a ZIP or postal code of 3 to 10 letters and numbers, or leave it empty.")
    return value


Phone = Annotated[str | None, Field(max_length=40), AfterValidator(_phone)]
PostalCode = Annotated[str | None, Field(max_length=20), AfterValidator(_postal)]


class ProfileUpdate(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(default="", max_length=120)
    phone: Phone = None
    postal_code: PostalCode = None


class DeliveryOut(BaseModel):
    kind: str
    status: str
    detail: str | None = None


class SignUpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    email: EmailAddress
    password: str = Field(min_length=1, max_length=256)
    confirm_password: str | None = Field(default=None, max_length=256)
    phone: Phone = None
    postal_code: PostalCode = None
    remember: bool = True
    # The approved onboarding runs the assessment before sign-up; the answers
    # are attached here so the saved Health Number is still calculated and
    # stored by the API.
    health_number_answers: HealthNumberAnswers | None = None
    # A visitor who SAVED their result before signing up (architecture V2
    # §2.3) also carries the capability the saving tab was handed. It links
    # the saved record to this new account as pending; nothing joins until
    # the address is proven.
    prospect_claim_token: str | None = Field(default=None, max_length=200)


class SignUpResponse(BaseModel):
    """The whole answer to a sign-up, the same for a new address, an account
    never verified and a verified account: an email is on its way, and
    nobody is signed in."""

    status: Literal["verification_sent"] = "verification_sent"


class ResendVerificationRequest(BaseModel):
    """The signed-out "send the link again": the address is all there is. A
    signed-in caller sends {} (or nothing) and the session decides."""

    model_config = ConfigDict(extra="forbid")
    email: EmailAddress | None = None


class VerificationSentOut(BaseModel):
    status: Literal["verification_sent"] = "verification_sent"


class IdentitySignInRequest(BaseModel):
    """A Google Identity Platform ID token, obtained in the browser.

    No email and no password: the token is the whole credential, and which
    account it belongs to is decided server-side from the subject it carries."""

    id_token: str = Field(min_length=16, max_length=8192)
    remember: bool = False


class SignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailAddress
    password: str = Field(min_length=1, max_length=256)
    remember: bool = True


class SessionResponse(BaseModel):
    account: AccountOut


class VerifyEmailResponse(SessionResponse):
    # Saved results (V2 §2.3) whose link this verification completed.
    saved_results_added: int = 0
    # Somebody else had signed up with the address too, so no password counts
    # yet: the key to choose one with (AuthService.password_to_choose).
    choose_password: str | None = None


class PortalSessionsResponse(BaseModel):
    """Both portals at once: the member application session and the admin
    console session on this browser, either of which may be absent. A
    dual-access person signed into both sees two accounts with the same id."""

    member: AccountOut | None
    admin: AccountOut | None


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=256)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailAddress
    # Which sign-in screen to return the person to afterwards; grants nothing.
    portal: Literal["member", "admin"] = "member"


class ForgotPasswordResponse(BaseModel):
    accepted: bool
    message: str
    # Present outside production only, so the local demo can show whether the
    # message actually reached the development mailbox.
    delivery: DeliveryOut | None = None


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=256)
    password: str = Field(min_length=1, max_length=256)


class InvitationPreviewOut(BaseModel):
    """What an unused administrator invitation says about itself."""
    email: str
    first_name: str
    last_name: str
    invited_by: str | None = None


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class EmailChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_email: EmailAddress
    password: str = Field(min_length=1, max_length=256)


class SessionRow(BaseModel):
    id: UUID
    portal: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    remember: bool
    current: bool


class SessionsOut(BaseModel):
    rows: list[SessionRow]
    current_session_id: UUID | None = None


class OkResponse(BaseModel):
    ok: bool = True
    message: str | None = None


class NotificationPreferencesOut(BaseModel):
    preferences: dict[str, bool]


class NotificationPreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    email_enabled: bool
