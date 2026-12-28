import hashlib

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.assessments.repository import record_health_number_attempt
from app.auth.dependencies import clear_session_cookie, get_auth_service, get_notification_service, set_session_cookie
from app.auth.models import UserAccount
from app.core.rate_limit import RateLimiter, client_address, network_of
from app.auth.principal import (
    PORTAL_ADMIN,
    PORTAL_MEMBER,
    CurrentPrincipal,
    get_admin_principal,
    get_current_principal,
    get_member_principal,
)
from app.auth.schemas import (
    AccountOut,
    DeliveryOut,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    IdentitySignInRequest,
    InvitationPreviewOut,
    NotificationPreferencesOut,
    NotificationPreferenceUpdate,
    OkResponse,
    PortalSessionsResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SessionResponse,
    SignInRequest,
    SignUpRequest,
    SignUpResponse,
    TokenRequest,
    VerificationSentOut,
    VerifyEmailResponse,
)
from app.auth.service import AuthError, AuthService, EmailUnverified, SignUpInput, normalise_email
from app.auth.housekeeping import after_successful_sign_in
from app.auth.throttle import SignInThrottle
from app.members.service import photo_crop, photo_version
from app.core.runtime import Runtime, get_runtime
from app.human_check.guard import answer_from, confirm_person
from app.db.session import get_db
from app.notifications.service import NotificationService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def account_out(user: UserAccount, portal: str | None = None) -> AccountOut:
    return AccountOut(
        id=user.id, email=user.email, role=user.role, first_name=user.first_name, last_name=user.last_name,
        member_id=user.member_id, member_access=user.member_access, admin_access=user.admin_access, portal=portal,
        email_verified=user.email_verified_at is not None, pending_email=user.pending_email,
        is_synthetic=user.is_synthetic, created_at=user.created_at,
        phone=user.phone, postal_code=user.postal_code, photo_version=photo_version(user), photo_crop=photo_crop(user),
        appearance=user.appearance or "device",
    )


def _raise(exc: AuthError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/sign-up", response_model=SignUpResponse, status_code=status.HTTP_202_ACCEPTED)
def sign_up(
    payload: SignUpRequest, request: Request, background: BackgroundTasks, db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> SignUpResponse:
    """202 {"status": "verification_sent"}, whatever the address: a new one,
    an account never verified, or a verified account. Nobody is signed in;
    the member signs in once the emailed link has proven the address."""
    human = answer_from(request, db, runtime)
    # Unlimited, this endpoint is a way to post mail to strangers.
    limiter = RateLimiter(db)
    limiter.enforce("signup", subject=f"ip:{network_of(client_address(request))}")
    # Counted whatever happens next. Left in the request's transaction, a
    # refused sign-up rolled its own count back, so probing was unlimited.
    db.commit()
    if payload.confirm_password is not None and payload.confirm_password != payload.password:
        raise HTTPException(status_code=422, detail="The two passwords do not match.")
    confirm_person(human, db, runtime)
    try:
        user = auth.sign_up(
            SignUpInput(first_name=payload.first_name, last_name=payload.last_name, email=payload.email,
                        password=payload.password, phone=payload.phone, postal_code=payload.postal_code),
            limiter=limiter,
        )
    except AuthError as exc:
        _raise(exc)
    if user is not None:
        # Only for an account this request created: an address that already
        # had one keeps nothing typed here.
        attempt_id = None
        if payload.health_number_answers is not None:
            assert user.member_id is not None       # sign-up has just made it
            attempt, _ = record_health_number_attempt(db, user.member_id, payload.health_number_answers)
            attempt_id = attempt.id
        # A saved result from the onboarding tab is only remembered as PENDING
        # here: registering with an address proves nothing about owning it, so
        # the saved record joins this account when the address is verified.
        if payload.prospect_claim_token:
            from app.prospects.routes import cipher_for
            from app.prospects.service import ProspectService

            ProspectService(db, cipher=cipher_for(runtime.settings), now=runtime.clock).link_at_signup(
                payload.prospect_claim_token, user=user, attempt_id=attempt_id)
    db.commit()
    # Every case queued one email; each goes after the answer, so none of
    # them makes its case the slow one.
    auth.deliver_later(background)
    return SignUpResponse()


def _unverified(exc: EmailUnverified, attempt, throttle: SignInThrottle, db: Session, auth: AuthService,
                address: str, background: BackgroundTasks) -> JSONResponse:
    """The member portal's password was right and the address never proven:
    403 {"detail", "code": "email_unverified"}, a fresh link (rate limited per
    account), and no session. The password being right is not a failure."""
    throttle.succeeded(attempt, email=exc.user.email, client_ip=address)
    auth.resend_verification(exc.user, RateLimiter(db))
    db.commit()
    auth.deliver_later(background)
    return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": exc.detail, "code": exc.code},
                        background=background)


def _counted_first(throttle: SignInThrottle, db: Session, *, email: str | None, address: str, portal: str):
    """Count this attempt as a failure and commit that BEFORE the lockout is
    read or any credential checked, so attempts sent in parallel each see the
    others. Refused here, the attempt is taken back out and the caller gets
    the one lockout answer, the same whoever it is."""
    attempt = throttle.begin(email=email, client_ip=address, portal=portal)
    db.commit()
    lockout = throttle.locked(email, address, exclude=attempt)
    if lockout is not None:
        throttle.withdraw(attempt)
        db.commit()
        minutes = max(1, round(lockout.retry_after / 60))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many sign-in attempts. Try again in about {minutes} minute{'' if minutes == 1 else 's'}.",
            headers={"Retry-After": str(lockout.retry_after)},
        )
    return attempt


def _portal_sign_in(portal: str, payload: SignInRequest, request: Request, response: Response, db: Session,
                    auth: AuthService, runtime: Runtime, background: BackgroundTasks):
    # Brute-force protection comes first: a locked attempt never reaches the
    # password check, and says the same thing whoever it is.
    throttle = SignInThrottle(db, runtime.settings)
    address = client_address(request)
    attempt = _counted_first(throttle, db, email=payload.email, address=address, portal=portal)
    try:
        user, issued = auth.sign_in(payload.email, payload.password, portal=portal, remember=payload.remember)
    except EmailUnverified as exc:
        return _unverified(exc, attempt, throttle, db, auth, address, background)
    except AuthError as exc:
        # A wrong password and an account that may not use this portal are both
        # failures worth counting: each is an attempt on that identity. The
        # row written before the check already says so.
        db.commit()
        _raise(exc)
    throttle.succeeded(attempt, email=payload.email, client_ip=address)
    after_successful_sign_in(db, user.id, runtime.settings)
    db.commit()
    set_session_cookie(response, issued, runtime)
    return SessionResponse(account=account_out(user, portal))


@router.post("/sign-in", response_model=SessionResponse)
def sign_in(
    payload: SignInRequest, request: Request, response: Response, background: BackgroundTasks,
    db: Session = Depends(get_db), auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> SessionResponse:
    """MEMBER portal sign-in (/login). The account must own a member profile
    and have proven its address (403 code "email_unverified" otherwise, with a
    new link sent); administrator access neither helps nor redirects here."""
    return _portal_sign_in(PORTAL_MEMBER, payload, request, response, db, auth, runtime, background)


@router.post("/admin/sign-in", response_model=SessionResponse)
def admin_sign_in(
    payload: SignInRequest, request: Request, response: Response, background: BackgroundTasks,
    db: Session = Depends(get_db), auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> SessionResponse:
    """ADMIN portal sign-in (/admin/login). Same password check, then
    administrator access is required. Issues the admin cookie only."""
    if runtime.settings.uses_identity_platform:
        # On Identity Platform the console's second factor is checked only on
        # the token path; a password here would walk around it.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="The Veye console signs in through your Google account with a second factor.")
    return _portal_sign_in(PORTAL_ADMIN, payload, request, response, db, auth, runtime, background)


def _identity_sign_in(portal: str, payload: IdentitySignInRequest, request: Request, response: Response,
                      db: Session, auth: AuthService, runtime: Runtime) -> SessionResponse:
    """Identity Platform sign-in for one portal.

    Everything the password route does around the credential check happens
    here too: the per-address throttle, the portal's own access requirement,
    the VEYE session cookie, the housekeeping. Only the proof of identity is
    different.

    The throttle is keyed by client address rather than by an email the caller
    typed, because the caller supplies a token, not an identity — and a
    refused token must not become a way to find out whether an address exists.
    """
    throttle = SignInThrottle(db, runtime.settings)
    address = client_address(request)
    attempt = _counted_first(throttle, db, email=None, address=address, portal=portal)
    try:
        user, issued = auth.sign_in_with_identity(
            payload.id_token, portal=portal, remember=payload.remember, verifier=runtime.identity,
            mfa_required=runtime.settings.admin_mfa_required,
            accepted_factors=runtime.settings.admin_second_factors,
        )
    except AuthError as exc:
        db.commit()
        _raise(exc)
    throttle.succeeded(attempt, email=user.email, client_ip=address)
    after_successful_sign_in(db, user.id, runtime.settings)
    db.commit()
    set_session_cookie(response, issued, runtime)
    return SessionResponse(account=account_out(user, portal))


@router.post("/identity/sign-in", response_model=SessionResponse)
def identity_sign_in(
    payload: IdentitySignInRequest, request: Request, response: Response, db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> SessionResponse:
    """MEMBER portal sign-in with a Google Identity Platform ID token.

    Returns the same answer and sets the same cookie as the password route:
    the portal decides the destination, never the account's flags."""
    return _identity_sign_in(PORTAL_MEMBER, payload, request, response, db, auth, runtime)


@router.post("/admin/identity/sign-in", response_model=SessionResponse)
def admin_identity_sign_in(
    payload: IdentitySignInRequest, request: Request, response: Response, db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> SessionResponse:
    """ADMIN portal sign-in with an ID token. A second factor is required
    before the account is even looked up, and administrator access is still
    VEYE's own fact about the account — no claim in the token can grant it."""
    return _identity_sign_in(PORTAL_ADMIN, payload, request, response, db, auth, runtime)


@router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(
    response: Response, principal: CurrentPrincipal | None = Depends(get_member_principal), db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> Response:
    """Ends the MEMBER portal session only; an admin session in the same
    browser stays signed in. Signing out when already out is not an error."""
    if principal is not None:
        auth.sign_out(principal.session_id)
        db.commit()
    clear_session_cookie(response, runtime, PORTAL_MEMBER)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/admin/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def admin_sign_out(
    response: Response, principal: CurrentPrincipal | None = Depends(get_admin_principal), db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> Response:
    """Ends the ADMIN portal session only; a member session stays signed in."""
    if principal is not None:
        auth.sign_out(principal.session_id)
        db.commit()
    clear_session_cookie(response, runtime, PORTAL_ADMIN)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=PortalSessionsResponse)
def me(
    member_principal: CurrentPrincipal | None = Depends(get_member_principal),
    admin_principal: CurrentPrincipal | None = Depends(get_admin_principal),
    db: Session = Depends(get_db),
) -> PortalSessionsResponse:
    """Who is signed in, per portal. Anonymous is a normal answer (null), not
    an error, so the browser's session check never logs a failed request."""
    member = admin = None
    if member_principal is not None:
        user = db.get(UserAccount, member_principal.user_id)
        member = account_out(user, PORTAL_MEMBER) if user is not None else None
    if admin_principal is not None:
        user = db.get(UserAccount, admin_principal.user_id)
        admin = account_out(user, PORTAL_ADMIN) if user is not None else None
    db.commit()  # persists last_seen_at
    return PortalSessionsResponse(member=member, admin=admin)


@router.post("/verify-email", response_model=VerifyEmailResponse)
def verify_email(payload: TokenRequest, background: BackgroundTasks, db: Session = Depends(get_db),
                 auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime)) -> VerifyEmailResponse:
    """Proves the address. Signs nobody in: an emailed link identifies, it
    never authorises. The member signs in next."""
    try:
        user = auth.verify_email(payload.token)
    except AuthError as exc:
        _raise(exc)
    # The address is proven now, which is the last thing a pending saved
    # result (V2 §2.3) was waiting for. Completing it never writes a second
    # attempt: the account already holds its own copy from sign-up.
    from app.prospects.routes import cipher_for
    from app.prospects.service import ProspectService

    added = ProspectService(db, cipher=cipher_for(runtime.settings), now=runtime.clock).finalize_for_verified_account(user)
    # Automatic health-sharing requests (V2 §4.2) fire here and only here: a
    # verified address is the condition, so sign-up, a reload or a resent
    # verification email never trigger one. At most once per member per
    # notification policy version; queued now, sent after the commit.
    from app.health_permission.requests import SharingRequests
    from app.notifications.service import NotificationService

    notifications = NotificationService(db, runtime.email)
    asked = SharingRequests(db, notifications, web_base_url=runtime.settings.web_base_url,
                            now=runtime.clock).automatic(user)
    db.commit()
    if asked is not None:
        notifications.dispatch(asked.outbox_id)
    auth.deliver_later(background)  # the welcome, now that the address is real
    return VerifyEmailResponse(account=account_out(user), saved_results_added=len(added))


@router.post("/resend-verification", response_model=None)
def resend_verification(
    request: Request, background: BackgroundTasks,
    payload: ResendVerificationRequest | None = Body(default=None),
    principal: CurrentPrincipal | None = Depends(get_member_principal), db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
):
    """Signed in: the link is sent now and the answer says whether it went
    (200, a delivery). Signed out, with {"email"}: 202 {"status":
    "verification_sent"} whatever the address — unknown, already verified or
    not — and a link is queued only for a member account never verified,
    sent after the answer. Limited per caller and per address (hashed)."""
    if principal is None:
        return _resend_signed_out(payload, request, background, db, auth, runtime)
    RateLimiter(db).enforce("resend_verification", subject=str(principal.user_id),
                            address=client_address(request))
    user = db.get(UserAccount, principal.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    if user.email_verified_at is not None:
        raise HTTPException(status_code=409, detail="This email address is already verified.")
    queued = auth.send_verification(user)
    db.commit()
    (delivery,) = auth.deliver_now(queued)
    assert delivery is not None
    return DeliveryOut(**delivery.public())


def _resend_signed_out(payload: ResendVerificationRequest | None, request: Request, background: BackgroundTasks,
                       db: Session, auth: AuthService, runtime: Runtime) -> JSONResponse:
    if payload is None or not payload.email:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    human = answer_from(request, db, runtime)
    limiter = RateLimiter(db)
    limiter.enforce("resend_verification", subject=f"ip:{network_of(client_address(request))}")
    confirm_person(human, db, runtime)
    # Per address too, hashed so the table is not a list of probed addresses.
    address_key = hashlib.sha256(normalise_email(payload.email).encode()).hexdigest()[:32]
    limiter.enforce("resend_verification", subject=f"addr:{address_key}")
    user = auth.find_by_email(payload.email)
    if user is not None and user.member_id is not None:
        auth.resend_verification(user, limiter)
    db.commit()
    auth.deliver_later(background)
    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=VerificationSentOut().model_dump(),
                        background=background)


@router.post("/forgot-password", response_model=ForgotPasswordResponse, status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    payload: ForgotPasswordRequest, request: Request, background: BackgroundTasks, db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service), runtime: Runtime = Depends(get_runtime),
) -> ForgotPasswordResponse:
    human = answer_from(request, db, runtime)
    # Keyed on the caller, never on the address they typed: a table of probed
    # addresses is exactly what this must not become.
    limiter = RateLimiter(db)
    limiter.enforce("forgot_password", subject=f"ip:{network_of(client_address(request))}")
    confirm_person(human, db, runtime)
    # ...and on the account, by its id, so one mailbox is not flooded from
    # many callers. Over that, the answer is the unknown-address answer.
    auth.request_password_reset(payload.email, portal=payload.portal, limiter=limiter)
    db.commit()
    # The link goes after the answer. Sent here, an address with an account
    # answered a mail server's round trip later than one without, and the
    # delay said which addresses have accounts. For the same reason nothing
    # about the delivery is in the answer, in any environment.
    auth.deliver_later(background)
    message = "If an account exists for that address, a password-reset link has been sent."
    return ForgotPasswordResponse(accepted=True, message=message, delivery=None)


@router.post("/reset-password", response_model=OkResponse)
def reset_password(payload: ResetPasswordRequest, background: BackgroundTasks, db: Session = Depends(get_db),
                   auth: AuthService = Depends(get_auth_service)) -> OkResponse:
    try:
        auth.reset_password(payload.token, payload.password)
    except AuthError as exc:
        _raise(exc)
    db.commit()
    auth.deliver_later(background)
    return OkResponse(ok=True, message="Your password has been changed. Sign in with your new password.")


@router.post("/admin-invitation/preview", response_model=InvitationPreviewOut)
def preview_admin_invitation_from_body(payload: TokenRequest, db: Session = Depends(get_db),
                                       auth: AuthService = Depends(get_auth_service)) -> InvitationPreviewOut:
    """The same preview with the token in the body, as the member invitation
    does: a token in a query string is written into every access log on the
    way. The console's activation screen uses this one."""
    return preview_admin_invitation(payload.token, db, auth)


@router.get("/admin-invitation", response_model=InvitationPreviewOut)
def preview_admin_invitation(token: str, db: Session = Depends(get_db),
                             auth: AuthService = Depends(get_auth_service)) -> InvitationPreviewOut:
    """What the activation screen may show before a password is set. Only the
    holder of the link sees it, and it reveals nothing beyond the invitation.
    Kept for links already sent; the screen asks with POST .../preview."""
    try:
        user = auth.invitation_for(token)
    except AuthError as exc:
        _raise(exc)
    inviter = db.get(UserAccount, user.invited_by_user_id) if user.invited_by_user_id else None
    return InvitationPreviewOut(email=user.email, first_name=user.first_name, last_name=user.last_name,
                                invited_by=(inviter.display_name if inviter else None))


@router.post("/admin-invitation/accept", response_model=OkResponse)
def accept_admin_invitation(payload: ResetPasswordRequest, db: Session = Depends(get_db),
                            auth: AuthService = Depends(get_auth_service)) -> OkResponse:
    """Activate an invited console account by setting its first password. It
    does not sign anyone in: the new administrator goes to /admin/login, so the
    portal they enter through is still the thing that decides where they land."""
    try:
        auth.accept_admin_invitation(payload.token, payload.password)
    except AuthError as exc:
        _raise(exc)
    db.commit()
    return OkResponse(ok=True, message="Your administrator account is ready. Sign in to the console.")


@router.post("/confirm-email-change", response_model=OkResponse)
def confirm_email_change(payload: TokenRequest, background: BackgroundTasks, db: Session = Depends(get_db),
                         auth: AuthService = Depends(get_auth_service)) -> OkResponse:
    """Finish an email change. The link was sent to the NEW address, so using
    it proves that mailbox is reachable; every session then ends."""
    try:
        user = auth.confirm_email_change(payload.token)
    except AuthError as exc:
        _raise(exc)
    db.commit()
    auth.deliver_later(background)  # the notice to the old address
    return OkResponse(ok=True, message=f"Your email address is now {user.email}. Please sign in again.")


@router.get("/notification-preferences", response_model=NotificationPreferencesOut)
def notification_preferences(
    principal: CurrentPrincipal = Depends(get_current_principal),
    notifications: NotificationService = Depends(get_notification_service),
) -> NotificationPreferencesOut:
    return NotificationPreferencesOut(preferences=notifications.preferences(principal.user_id))


@router.put("/notification-preferences", response_model=NotificationPreferencesOut)
def update_notification_preference(
    payload: NotificationPreferenceUpdate, principal: CurrentPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db), notifications: NotificationService = Depends(get_notification_service),
) -> NotificationPreferencesOut:
    try:
        notifications.set_preference(principal.user_id, payload.kind, payload.email_enabled)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return NotificationPreferencesOut(preferences=notifications.preferences(principal.user_id))
