"""The bell at the top of the member app (owner, 30 Dec 2026).

What somebody at Veye is waiting for them to see, and nothing else: an answer to
something they wrote in, a request to share their health results, and what the
team said about a food they added. It keeps no list of its own. All are read from the rows they already are, so the bell can
never say something that is not so, and a request that was answered or taken back
is gone from it. `Member.bell_seen_at` is all it stores: later than that is new."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.principal import CurrentPrincipal, require_member
from app.db.session import get_db
from app.food_choices import review
from app.health_permission.models import STATE_REQUESTED, MemberHealthPermission
from app.members.models import Member
from app.requests.models import MemberRequest, MemberRequestReply

router = APIRouter(prefix="/api/v1/members/me/bell", tags=["bell"])

MOST = 10
EXCERPT = 120


class BellItem(BaseModel):
    kind: str                       # reply | sharing_request | food: the browser knows where each opens
    ref: str
    title: str
    text: str
    at: datetime
    is_new: bool


class BellOut(BaseModel):
    items: list[BellItem]
    new: int


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= EXCERPT else line[:EXCERPT].rsplit(" ", 1)[0] + "…"


def _bell(db: Session, principal: CurrentPrincipal) -> BellOut:
    seen = db.query(Member.bell_seen_at).filter(Member.id == principal.member_id).scalar()

    def new(at: datetime) -> bool:
        return seen is None or _aware(at) > _aware(seen)

    items = [BellItem(kind="reply", ref=str(reply.id), title="Veye replied to your message", text=_short(reply.body), at=_aware(reply.created_at), is_new=new(reply.created_at))
             for reply in (db.query(MemberRequestReply).join(MemberRequest, MemberRequest.id == MemberRequestReply.request_id)
                           .filter(MemberRequest.member_id == principal.member_id).order_by(MemberRequestReply.created_at.desc()).limit(MOST))]
    asked = db.query(MemberHealthPermission).filter(MemberHealthPermission.member_id == principal.member_id, MemberHealthPermission.state == STATE_REQUESTED).one_or_none()
    if asked is not None and asked.request_ref and asked.requested_at is not None:
        items.append(BellItem(kind="sharing_request", ref=asked.request_ref, title="The Veye team asks to see your health results",
                              text="Read what would be shared, then allow it or say no. It is your choice.", at=_aware(asked.requested_at), is_new=new(asked.requested_at)))
    items += [BellItem(kind="food", ref=said.ref, title="A food you added was reviewed", text=said.text, at=said.at, is_new=new(said.at)) for said in review.answers(db, principal.member_id)] if principal.member_id else []
    items.sort(key=lambda item: item.at, reverse=True)
    return BellOut(items=items[:MOST], new=sum(item.is_new for item in items))


@router.get("", response_model=BellOut)
def bell(principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db)) -> BellOut:
    return _bell(db, principal)


@router.post("/seen", response_model=BellOut)
def seen(principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db)) -> BellOut:
    """They opened it. What was in it is still there, and no longer new."""
    db.query(Member).filter(Member.id == principal.member_id).update({Member.bell_seen_at: datetime.now(timezone.utc)})
    db.commit()
    return _bell(db, principal)
