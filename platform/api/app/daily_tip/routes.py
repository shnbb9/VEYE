"""The console's Daily Health tip card: the switch, "Write one now", and the
written tips with Publish and Discard. Members never call anything here; they
read the published Member copy entry, as before."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin
from app.core.rate_limit import RateLimiter, client_address
from app.core.runtime import Runtime, get_runtime
from app.daily_tip.models import ORIGIN_DAILY, STATUS_FAILED, STATUS_WRITING, DailyTip
from app.daily_tip.service import MODE_LABELS, MODE_TEAM, MODES, RETRY_AFTER, DailyTipService, read_mode, write_mode
from app.db.session import SessionLocal, get_db

admin_router = APIRouter(prefix="/api/v1/admin/daily-tip", tags=["admin-daily-tip"], dependencies=[Depends(require_admin)])


class TipOut(BaseModel):
    id: UUID
    written_for: str
    origin: str
    status: str
    body: str
    provider: str | None
    model: str | None
    note: str
    created_at: datetime
    requested_by: str | None
    decided_by: str | None
    decided_at: datetime | None


class ModeOption(BaseModel):
    key: str
    label: str


class DailyTipOut(BaseModel):
    mode: str
    mode_label: str
    modes: list[ModeOption]
    updated_at: datetime | None
    updated_by: str | None
    writer: dict
    tips: list[TipOut]


class ModeIn(BaseModel):
    mode: Literal["team", "ai_review", "ai_auto"]


def tip_llm(runtime: Runtime):
    return runtime.tip_llm or runtime.llm


def _tip_out(row: DailyTip) -> TipOut:
    return TipOut(id=row.id, written_for=row.written_for.isoformat(), origin=row.origin, status=row.status, body=row.body,
                  provider=row.provider, model=row.model, note=row.note, created_at=row.created_at,
                  requested_by=row.requested_by, decided_by=row.decided_by, decided_at=row.decided_at)


def _writer(runtime: Runtime) -> dict:
    llm = tip_llm(runtime)
    described = llm.describe() if hasattr(llm, "describe") else {}
    return {"provider": described.get("provider") or getattr(llm, "name", "unknown"),
            "model": described.get("model") or getattr(llm, "model", None),
            "configured": bool(described.get("configured", True)),
            "own": runtime.tip_llm is not None}


def _state(db: Session, runtime: Runtime) -> DailyTipOut:
    mode, at, by = read_mode(db)
    return DailyTipOut(mode=mode, mode_label=MODE_LABELS[mode], modes=[ModeOption(key=m, label=MODE_LABELS[m]) for m in MODES],
                       updated_at=at, updated_by=by, writer=_writer(runtime),
                       tips=[_tip_out(r) for r in DailyTipService(db, tip_llm(runtime)).history()])


@admin_router.get("", response_model=DailyTipOut)
def get_daily_tip(db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> DailyTipOut:
    return _state(db, runtime)


@admin_router.put("/mode", response_model=DailyTipOut)
def set_mode(payload: ModeIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
             runtime: Runtime = Depends(get_runtime)) -> DailyTipOut:
    write_mode(db, payload.mode, by=principal.display_name)
    record_audit(db, principal, "daily_tip.mode", "product_setting", "daily_tip_mode", {"mode": payload.mode})
    db.commit()
    return _state(db, runtime)


@admin_router.post("/write", response_model=TipOut, status_code=status.HTTP_201_CREATED)
def write_now(request: Request, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
              runtime: Runtime = Depends(get_runtime)) -> TipOut:
    """One tip now, whatever the switch says: in "team" mode it is a
    suggestion to copy or ignore; in the AI modes it is a draft (review) or
    published at once (automatic)."""
    RateLimiter(db).enforce("daily_tip_write", subject=f"user:{principal.user_id}", address=client_address(request))
    db.commit()
    row = DailyTipService(db, tip_llm(runtime)).write(by=principal.display_name)
    record_audit(db, principal, "daily_tip.write", "daily_tip", str(row.id), {"status": row.status})
    db.commit()
    return _tip_out(row)


def _decide(action: str):
    def handler(tip_id: UUID, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
                runtime: Runtime = Depends(get_runtime)) -> TipOut:
        service = DailyTipService(db, tip_llm(runtime))
        row = service.get(tip_id)
        if row is None:
            raise HTTPException(status_code=404, detail="That tip was not found.")
        try:
            if action == "publish":
                service.publish(row, by=principal.display_name)
            else:
                service.discard(row, by=principal.display_name)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        record_audit(db, principal, f"daily_tip.{action}", "daily_tip", str(row.id), {"body": row.body[:200]})
        db.commit()
        return _tip_out(row)

    handler.__name__ = f"{action}_tip"
    return handler


for _action in ("publish", "discard"):
    admin_router.add_api_route(f"/{{tip_id}}/{_action}", _decide(_action), methods=["POST"], response_model=TipOut)


# ---- the once-a-day tip -----------------------------------------------------------

def due_today(db: Session) -> bool:
    """Cheap: is a model meant to write today's tip and has nobody started?"""
    mode, _, _ = read_mode(db)
    if mode == MODE_TEAM:
        return False
    today = datetime.now(timezone.utc).date()
    row = db.query(DailyTip).filter(DailyTip.written_for == today, DailyTip.origin == ORIGIN_DAILY).one_or_none()
    if row is None:
        return True
    if row.status not in (STATUS_FAILED, STATUS_WRITING):
        return False
    at = row.updated_at if row.updated_at.tzinfo else row.updated_at.replace(tzinfo=timezone.utc)
    return at < datetime.now(timezone.utc) - RETRY_AFTER


def write_todays_tip() -> None:
    """Run after a response, in its own session: the first dashboard of the
    day asks for it, and the member never waits for a model."""
    runtime = get_runtime()
    try:
        with SessionLocal() as db:
            DailyTipService(db, tip_llm(runtime)).ensure_today()
    except Exception as exc:  # pragma: no cover - logged, never raised at a member
        import logging

        logging.getLogger("veye.daily_tip").warning("daily tip: %s: %s", type(exc).__name__, str(exc)[:200])
