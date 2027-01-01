"""The console's side of alerts: what is wrong now, what was, and who is told."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.admin.attention_routes import waiting_count
from app.admin.audit import record_audit
from app.alerts import service
from app.alerts.models import SystemAlert
from app.auth.principal import CurrentPrincipal, require_admin
from app.auth.schemas import EmailAddress
from app.core.rate_limit import RateLimiter
from app.core.runtime import Runtime, get_runtime
from app.db.session import SessionLocal, get_db
from app.notifications import templates
from app.notifications.service import NotificationService

router = APIRouter(prefix="/api/v1/admin/alerts", tags=["admin-alerts"], dependencies=[Depends(require_admin)])
RECENT = 20


class AlertOut(BaseModel):
    id: UUID
    title: str
    advice: str
    opens: str          # a console page, or empty
    place: str
    detail: str
    times: int
    first_at: datetime
    last_at: datetime
    settled_at: datetime | None
    settled_by: str | None
    closes_itself: bool


class AlertsOut(BaseModel):
    open: list[AlertOut]
    settled: list[AlertOut]
    waiting: int        # messages and conversations that wait for a person
    email_on: bool
    email: str


class AlertSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email_on: bool
    email: EmailAddress


def _out(row: SystemAlert) -> AlertOut:
    title, advice, opens = service.WORDS[row.kind]
    return AlertOut(id=row.id, title=title, advice=advice, opens=opens, place=row.place, detail=row.detail, times=row.times,
                    first_at=service._aware(row.first_at), last_at=service._aware(row.last_at),
                    settled_at=service._aware(row.settled_at) if row.settled_at else None, settled_by=row.settled_by,
                    closes_itself=row.kind in service.FOUND_BY_JOB)


@router.get("", response_model=AlertsOut)
def alerts(db: Session = Depends(get_db)) -> AlertsOut:
    rows = db.query(SystemAlert)
    on, email = service.read_settings(db)
    return AlertsOut(open=[_out(r) for r in rows.filter(SystemAlert.settled_at.is_(None)).order_by(SystemAlert.last_at.desc(), SystemAlert.id).limit(50)],
                     settled=[_out(r) for r in rows.filter(SystemAlert.settled_at.is_not(None)).order_by(SystemAlert.settled_at.desc(), SystemAlert.id).limit(RECENT)],
                     waiting=waiting_count(db), email_on=on, email=email)


@router.put("/settings", response_model=AlertsOut)
def save_settings(payload: AlertSettingsIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> AlertsOut:
    service.write_settings(db, on=payload.email_on, email=str(payload.email), by=principal.display_name)
    record_audit(db, principal, "settings.alerts.update", "product_setting", service.SETTINGS_KEY, {"email_on": payload.email_on, "email": str(payload.email)})
    db.commit()
    return alerts(db)


def _send(runtime: Runtime, outbox_id: UUID) -> None:
    with SessionLocal() as db:
        NotificationService(db, runtime.email).dispatch(outbox_id)


@router.post("/test", status_code=202)
def send_a_test(background: BackgroundTasks, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
                runtime: Runtime = Depends(get_runtime)) -> dict[str, str]:
    """The email as it would come, to the address that is saved."""
    RateLimiter(db, runtime.settings).enforce("template_test", subject=str(principal.user_id))
    _, email = service.read_settings(db)
    rendered = templates.system_alert([("This is only a test. Nothing is wrong", "Settings", 1)], f"{runtime.settings.web_base_url}/admin/settings?section=alerts")
    outbox = NotificationService(db, runtime.email).queue("system_alert", to_email=email, subject=f"Test: {rendered.subject}", text=rendered.text, html=rendered.html)
    db.commit()
    background.add_task(_send, runtime, outbox.id)
    return {"to": email}


@router.post("/{alert_id}/settle", response_model=AlertsOut)
def settle(alert_id: UUID, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> AlertsOut:
    row = db.get(SystemAlert, alert_id)
    if row is None:
        raise HTTPException(status_code=404, detail="That alert was not found.")
    if row.settled_at is None:
        row.settled_at, row.settled_by = datetime.now(timezone.utc), principal.display_name
        record_audit(db, principal, "settings.alerts.settled", "system_alert", str(row.id), {"kind": row.kind, "place": row.place})
        db.commit()
    return alerts(db)
