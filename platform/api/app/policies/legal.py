"""The Privacy Policy and the Terms and Conditions, editable from the console
(owner, 26 Dec 2026: "all kinds of privacy and terms wordings should be
editable from the admin side with a preview").

Versioned like every policy here (`PolicyStore`): a draft is saved and
previewed, publishing inserts the next version and never edits an earlier one,
and the history says who published what and when. The words are a validated
rich-text tree (`richtext.py`), never HTML: the server renders the page with
every text node escaped. Until a page has a published version the site shows
the approved wording built into it, so nothing changes until somebody
publishes.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin
from app.db.session import get_db
from app.policies.richtext import Block, RichDoc, render_html
from app.policies.service import Actor, PolicyConflict, PolicyStore, aware

# page in the address -> (policy key, what it is called)
PAGES: dict[str, tuple[str, str]] = {
    "privacy": ("legal_privacy_policy", "Privacy Policy"),
    "terms": ("legal_terms_and_conditions", "Terms and Conditions"),
}
LEGAL_MAX_BLOCKS = 400


class LegalDoc(RichDoc):
    """A legal page is longer than a consent: more blocks, the same rules."""

    blocks: list[Block] = Field(default_factory=list, max_length=LEGAL_MAX_BLOCKS)


class LegalValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    doc: LegalDoc


admin_router = APIRouter(prefix="/api/v1/admin/legal", tags=["admin-legal"], dependencies=[Depends(require_admin)])
public_router = APIRouter(prefix="/api/v1/legal", tags=["legal"])


def _page(page: str) -> tuple[str, str]:
    found = PAGES.get(page)
    if found is None:
        raise HTTPException(status_code=404, detail="There is no such page.")
    return found


def _value(raw: dict) -> LegalValue:
    return LegalValue.model_validate(raw)


def _validated(payload: dict) -> LegalValue:
    try:
        value = LegalValue.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(status_code=422, detail=f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from exc
    if value.doc.is_blank():
        raise HTTPException(status_code=422, detail="The page has no words yet.")
    return value


def _published(row) -> dict | None:
    if row is None:
        return None
    value = _value(row.value)
    return {"version": row.version, "title": value.title, "doc": value.doc.model_dump(mode="json"),
            "html": render_html(value.doc), "published_at": aware(row.published_at), "published_by": row.published_by_name}


@admin_router.get("/{page}")
def legal_page(page: str, db: Session = Depends(get_db)) -> dict:
    key, label = _page(page)
    store = PolicyStore(db)
    draft = store.draft(key)
    draft_value = _value(draft.value) if draft is not None else None
    return {
        "page": page, "label": label,
        "current": _published(store.current(key)),
        "draft": None if draft_value is None else {"title": draft_value.title, "doc": draft_value.doc.model_dump(mode="json"),
                                                   "saved_at": aware(draft.updated_at), "saved_by": draft.created_by_name},
        "history": [{"version": row.version, "published_at": aware(row.published_at), "published_by": row.published_by_name}
                    for row in store.history(key) if row.version is not None],
    }


@admin_router.put("/{page}/draft")
def save_draft(page: str, payload: dict, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    key, _ = _page(page)
    value = _validated(payload)
    PolicyStore(db).save_draft(key, value.model_dump(mode="json"), by=Actor(principal.user_id, principal.display_name))
    db.commit()
    return legal_page(page, db)


@admin_router.delete("/{page}/draft")
def discard_draft(page: str, db: Session = Depends(get_db)) -> dict:
    key, _ = _page(page)
    PolicyStore(db).discard_draft(key)
    db.commit()
    return legal_page(page, db)


@admin_router.post("/{page}/preview")
def preview(page: str, payload: dict) -> dict:
    _page(page)
    value = _validated(payload)
    return {"title": value.title, "html": render_html(value.doc)}


@admin_router.post("/{page}/publish")
def publish(page: str, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    key, label = _page(page)
    store = PolicyStore(db)
    draft = store.draft(key)
    if draft is None:
        raise HTTPException(status_code=409, detail="There is no draft to publish. Save a draft first.")
    value = _value(draft.value)
    try:
        row = store.publish(key, value.model_dump(mode="json"), by=Actor(principal.user_id, principal.display_name))
    except PolicyConflict as exc:
        raise HTTPException(status_code=409, detail="Someone else published at the same moment. Reload and try again.") from exc
    record_audit(db, principal, "settings.legal.published", "policy", key, {"page": page, "label": label, "version": row.version})
    db.commit()
    return legal_page(page, db)


@public_router.get("/{page}")
def published_page(page: str, db: Session = Depends(get_db)) -> dict:
    """What the site shows. 404 while nothing is published: the site then
    shows the wording built into it."""
    key, _ = _page(page)
    found = _published(PolicyStore(db).current(key))
    if found is None:
        raise HTTPException(status_code=404, detail="Not published.")
    return {key_: found[key_] for key_ in ("version", "title", "html", "published_at")}
