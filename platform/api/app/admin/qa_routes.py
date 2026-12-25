"""Local QA housekeeping for the Playwright suite.

Repeated end-to-end runs sign up fresh members (unique `*.<stamp>@demo.veye.test`
addresses). This endpoint lets the suite's teardown remove exactly those
accounts so PostgreSQL does not fill with test identities and paging stops
drifting. It is deliberately narrow:

- never available when the API runs as production;
- an administrator session is required;
- only accounts in the reserved synthetic domain `demo.veye.test` whose
  local part matches the E2E stamp pattern can be removed;
- the seeded QA identities (Cara, Aditya, Maya, Jordan, Priya) are never
  touched, whatever the request says.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.admin.schemas import QaFixtureOut
from app.auth.models import AuthSession, AuthToken, UserAccount
from app.auth.principal import CurrentPrincipal, require_admin
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.notifications.models import Notification, NotificationOutbox, NotificationPreference
from app.care.models import CareContentItem
from app.content.models import ContentEntry
from app.members.invitations import MemberInvitation
from app.members.service import MemberProfileService
from app.prospects.models import ProspectAssessment, ProspectEvent, ProspectToken
from app.requests.models import MemberRequest
from app.seed.qa_fixtures import TITLE_PREFIX, fixtures
from app.seed.users import DEMO_ACCOUNTS

router = APIRouter(prefix="/api/v1/admin/qa", tags=["admin-qa"], dependencies=[Depends(require_admin)])

SYNTHETIC_DOMAIN = "@demo.veye.test"
# e2e.mubb7gjx@…, guided.k3z9@…, probe.<stamp>@… — a prefix, a dot, a stamp.
E2E_LOCAL_PART = re.compile(r"^[a-z][a-z0-9-]{0,30}\.[a-z0-9]{4,24}$")
PROTECTED = {account.email.lower() for account in DEMO_ACCOUNTS}
# Content and Care Studio rows the suite creates carry an unmistakable stamp:
# key `e2e_<stamp>` / title starting "E2E " and ending in the stamp.
E2E_CONTENT_KEY = re.compile(r"^e2e_[a-z0-9_]{4,40}$")
E2E_CARE_TITLE = re.compile(r"^E2E .* [a-z0-9]{6,24}$")


class CleanupIn(BaseModel):
    prefixes: list[str] = Field(default_factory=lambda: ["e2e", "guided", "probe", "iso", "journey"], max_length=20)


class CleanupOut(BaseModel):
    removed: list[str]
    skipped_protected: list[str]
    requests_removed: int = 0
    content_removed: int = 0
    care_removed: int = 0
    saved_results_removed: int = 0


@router.post("/cleanup-synthetic-members", response_model=CleanupOut)
def cleanup_synthetic_members(payload: CleanupIn, principal: CurrentPrincipal = Depends(require_admin),
                              db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> CleanupOut:
    if runtime.settings.is_production:
        raise HTTPException(status_code=403, detail="QA housekeeping is not available in production.")
    prefixes = {p.strip().lower() for p in payload.prefixes if p.strip()}
    if not prefixes or any(not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", p) for p in prefixes):
        raise HTTPException(status_code=422, detail="Prefixes must be short lowercase words.")

    service = MemberProfileService(db, runtime.media_store)
    removed: list[str] = []
    protected: list[str] = []
    candidates = db.query(UserAccount).filter(UserAccount.email.like(f"%{SYNTHETIC_DOMAIN}")).all()
    for user in candidates:
        email = user.email.lower()
        local = email[: -len(SYNTHETIC_DOMAIN)]
        if email in PROTECTED:
            continue
        if not E2E_LOCAL_PART.match(local) or local.split(".", 1)[0] not in prefixes:
            continue
        if (user.admin_access or user.invited_at is not None) and user.member_id is None and not user.is_synthetic:
            # A console account the suite invited: stamped address, never a
            # seeded one (those are in PROTECTED above). Remove it too, or the
            # Administrators page fills up with every run's test invitations.
            db.query(AuthToken).filter(AuthToken.user_id == user.id).delete(synchronize_session=False)
            db.query(AuthSession).filter(AuthSession.user_id == user.id).delete(synchronize_session=False)
            note_ids = [nid for (nid,) in db.query(Notification.id).filter(Notification.user_id == user.id).all()]
            if note_ids:
                # Explicit, so the same code holds on SQLite (no FK cascade) and PostgreSQL.
                db.query(NotificationOutbox).filter(NotificationOutbox.notification_id.in_(note_ids)).delete(synchronize_session=False)
            db.query(Notification).filter(Notification.user_id == user.id).delete(synchronize_session=False)
            db.query(NotificationPreference).filter(NotificationPreference.user_id == user.id).delete(synchronize_session=False)
            db.delete(user)
            removed.append(email)
            continue
        if user.admin_access:
            # A seeded or member-owning account that also holds the console:
            # never deleted by housekeeping.
            protected.append(email)
            continue
        service.delete_member_account(user)
        removed.append(email)
    # Member invitations the suite sent, accepted or not.
    for invitation in db.query(MemberInvitation).filter(MemberInvitation.email.like(f"%{SYNTHETIC_DOMAIN}")).all():
        local = invitation.email[: -len(SYNTHETIC_DOMAIN)]
        if E2E_LOCAL_PART.match(local) and local.split(".", 1)[0] in prefixes and invitation.email not in PROTECTED:
            db.delete(invitation)
    # Requests those members sent, and public Help questions left with a stamped
    # synthetic address, go too — otherwise the inbox fills with test traffic.
    requests_removed = 0
    for req in db.query(MemberRequest).filter(MemberRequest.email.like(f"%{SYNTHETIC_DOMAIN}")).all():
        local = req.email.lower()[: -len(SYNTHETIC_DOMAIN)]
        if req.email.lower() in PROTECTED or not E2E_LOCAL_PART.match(local) or local.split(".", 1)[0] not in prefixes:
            continue
        db.delete(req)
        requests_removed += 1
    # Content entries and Care Studio items the suite created (never seeded or hand-written rows).
    content_removed = 0
    for entry in db.query(ContentEntry).filter(ContentEntry.key.startswith("e2e_", autoescape=True)).all():
        if E2E_CONTENT_KEY.match(entry.key):
            db.delete(entry)
            content_removed += 1
    care_removed = 0
    for item in db.query(CareContentItem).filter(CareContentItem.title.like("E2E %")).all():
        if E2E_CARE_TITLE.match(item.title):
            db.delete(item)
            care_removed += 1
    # Saved results the suite made under the synthetic domain. Flagged at
    # capture, because a claimed, expired or deleted record no longer holds
    # the address that would identify it. Events and tokens are explicit so
    # SQLite (no cascade) and PostgreSQL behave the same.
    synthetic_ids = [pid for (pid,) in db.query(ProspectAssessment.id).filter(ProspectAssessment.is_synthetic.is_(True)).all()]
    if synthetic_ids:
        db.query(ProspectEvent).filter(ProspectEvent.prospect_id.in_(synthetic_ids)).delete(synchronize_session=False)
        db.query(ProspectToken).filter(ProspectToken.prospect_id.in_(synthetic_ids)).delete(synchronize_session=False)
        db.query(ProspectAssessment).filter(ProspectAssessment.id.in_(synthetic_ids)).delete(synchronize_session=False)
    if removed or requests_removed or content_removed or care_removed or synthetic_ids:
        record_audit(db, principal, "qa.cleanup_synthetic_members", "user_account", None,
                     {"removed": len(removed), "requests_removed": requests_removed, "content_removed": content_removed,
                      "care_removed": care_removed, "saved_results_removed": len(synthetic_ids)})
    db.commit()
    return CleanupOut(removed=sorted(removed), skipped_protected=sorted(protected), requests_removed=requests_removed,
                      content_removed=content_removed, care_removed=care_removed, saved_results_removed=len(synthetic_ids))


def _fixtures_only_here(runtime: Runtime) -> None:
    if not runtime.settings.accepts_qa_fixtures:
        raise HTTPException(status_code=404, detail="Test documents are only offered on a local test stack.")


@router.get("/knowledge-fixtures", response_model=list[QaFixtureOut])
def list_knowledge_fixtures(runtime: Runtime = Depends(get_runtime)) -> list[QaFixtureOut]:
    """Documents VEYE made up for testing uploads. Downloaded and then uploaded
    like any other, they are the only ones a test stack takes for synthetic.
    None anywhere else."""
    if not runtime.settings.accepts_qa_fixtures:
        return []
    return [QaFixtureOut(name=f.name, filename=f.filename, suggested_title=f"{TITLE_PREFIX}: {f.name.split('-')[0]}", question=f.question, expects=f.expects)
            for f in fixtures().values()]


@router.get("/knowledge-fixtures/{name}")
def download_knowledge_fixture(name: str, runtime: Runtime = Depends(get_runtime)) -> Response:
    _fixtures_only_here(runtime)
    fixture = fixtures().get(name)
    if fixture is None:
        raise HTTPException(status_code=404, detail="There is no such test document.")
    return Response(content=fixture.data, media_type=fixture.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{fixture.filename}"', "Cache-Control": "no-store"})
