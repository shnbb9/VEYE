"""Settings -> Safety and permission words: one place for the words that used to
be fixed in the code (owner, 28 Dec 2026).

Built on `PolicyStore`, like the Privacy Policy and the Terms: a draft is saved
and previewed, publishing makes the next version, and no earlier version is ever
changed. Until something is published, the words Veye was built with are used.

What this adds to that is the checking. A draft may be anything; what is
published has passed the checks of its text, here in the API whatever the screen
showed. Nothing here chooses which reply somebody in danger is given, tells
anybody about them, or sets a member's permission.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.auth.principal import CurrentPrincipal, require_admin, require_member
from app.companion.safety_copy import BUILT_IN, SAFETY_COPY_VERSION
from app.companion.settings import get_or_create_settings
from app.db.session import get_db
from app.health_permission import policy as sharing
from app.health_permission.service import HealthPermissionService
from app.members.models import Member
from app.policies.models import PlatformPolicyVersion
from app.policies.richtext import render_html, render_text
from app.policies.service import Actor, PolicyConflict, PolicyStore, aware
from app.sprout_permission import terms as sprout
from app.sprout_permission.models import STATE_ON, MemberSproutPermission
from app.sprout_permission.service import SproutPermissionService
from app.words import safety, signup
from app.words.guards import Problem, explained

admin_router = APIRouter(prefix="/api/v1/admin/words", tags=["admin-words"], dependencies=[Depends(require_admin)])
public_router = APIRouter(prefix="/api/v1/words", tags=["words"])

SPROUT, SHARING, SIGNUP = "sprout_permission", "team_sharing", "signup"

GROUPS = (
    ("replies", "Crisis and support replies", "What Sprout says when somebody may not be safe, or is having a hard time. These are never written by the AI. "
     "Veye decides which one is said and who is told; you decide the words."),
    ("sprout", "Permission for Sprout", "What members read before they let Sprout use their health information."),
    ("team", "Sharing with the Veye team", "What members read before they let the team see their health records."),
    ("signup", "Sign-up", "What people read when they make an account."),
)

ASKED_AGAIN = ("What they agreed to before stays on record as it was. They are asked to read the new words, and until they agree {who} uses only "
               "what they agreed to.")


@dataclass(frozen=True)
class Page:
    """One permission text or paragraph: what it is, and how it is read,
    checked, kept and shown. The replies in the chat share one of their own."""

    key: str
    group: str
    kind: str
    title: str
    when: str
    who: str
    policy_key: str
    rules: tuple[str, ...]
    read: Callable[[dict], BaseModel]                       # what the screen sent, or raises
    problems: Callable[[Any], dict[str, list[Problem]]]
    keep: Callable[[Any], dict]                             # as it is published
    built_in: Callable[[], dict]                            # in the shape the screen edits
    back: dict                                              # a published version that says "the built-in words"
    of: Callable[[PlatformPolicyVersion | None], dict | None]   # the published words in use; None: the built-in ones
    text: Callable[[dict], str]                             # one line for the list
    preview: Callable[[Any, Session, int], dict]


def _support(db: Session) -> str:
    from app.product_settings.routes import read_support

    return read_support(db).support_email or "the Veye team"


# ---- permission for Sprout ----------------------------------------------------------------

def _sprout_of(row: PlatformPolicyVersion | None) -> dict | None:
    terms = sprout.terms_of(row)
    return None if terms.label == sprout.POLICY_VERSION else terms.words.model_dump(mode="json")


def _sprout_preview(words: sprout.SproutWords, db: Session, number: int) -> dict:
    return {"terms": sprout.published_terms(words, number).as_dict()}


# ---- sharing with the team -------------------------------------------------------------------

def _sharing_read(raw: dict) -> sharing.TermsValue:
    value = sharing.TermsValue.model_validate(raw)
    if value.fixed is not None:
        value.fixed.base = sharing.LOCKED_REVISION
        if value.fixed == sharing.built_in_fixed():
            value.fixed = None      # nothing of it was changed
    return value


def _sharing_edit(value: sharing.TermsValue) -> dict:
    """With every text the member reads, edited or not, for the screen."""
    return {**value.model_dump(mode="json"), "fixed": (value.fixed or sharing.built_in_fixed()).model_dump(mode="json")}


def _sharing_of(row: PlatformPolicyVersion | None) -> dict | None:
    terms = sharing.terms_of(row)
    return None if terms.version == 0 else _sharing_edit(terms.value.model_copy(update={"fixed": terms.fixed}))


def _sharing_preview(value: sharing.TermsValue, db: Session, number: int) -> dict:
    terms = sharing.Terms(value=value, version=number, published_at=None, published_by="", hash=sharing.terms_hash(value))
    return {"terms": terms.rendered({"organization_name": "Veye", "support_email": _support(db)})}


# ---- sign-up -------------------------------------------------------------------------------------

def _signup_of(row: PlatformPolicyVersion | None) -> dict | None:
    words = signup.published(row)
    return None if words is None else words.model_dump(mode="json")


PAGES: dict[str, Page] = {page.key: page for page in (
    Page(SPROUT, "sprout", "sprout", "Letting Sprout use health information",
         "Read in Settings, under Your privacy choices, before a member lets Sprout use their health information.", "Members",
         sprout.KEY,
         ("Every kind of information Sprout uses has its own line. You can reword a line; you cannot remove or add one, because the list is what Veye really does.",
          "Says that this is separate from sharing with the team, that it can be turned off at any time, and what Sprout never gets.",
          "Says that Sprout is an AI that runs on Google Cloud, and that what it uses is sent there. It cannot name another company, or promise what Google does with it: a lawyer has to check that first."),
         sprout.SproutWords.model_validate, sprout.words_problems,
         lambda words: {"base": sprout.POLICY_VERSION, "words": words.model_dump(mode="json")},
         lambda: sprout.built_in_words().model_dump(mode="json"), {"base": sprout.POLICY_VERSION, "built_in": True},
         _sprout_of, lambda value: value["purpose"], _sprout_preview),
    Page(SHARING, "team", "sharing", "Letting the Veye team see health records",
         "Read on the sharing page, before a member decides whether the Veye team may see their health records.", "Members",
         sharing.TERMS_KEY,
         ("Every kind of record the team sees has its own line. You can reword a line; you cannot remove or add one, because the list is what Veye really does.",
          "Says that sharing can be stopped at any time, and that this does not take back what was already seen.",
          "Says what the team can see whatever the member chooses: their name, email address, messages, what they write to Sprout, and their food diary and photos."),
         _sharing_read, sharing.terms_problems, sharing.dump, lambda: _sharing_edit(sharing.DEFAULT_TERMS), sharing.BACK_TO_BUILT_IN,
         _sharing_of, lambda value: value["purpose"], _sharing_preview),
    Page(SIGNUP, "signup", "signup", "Privacy, under the Sign Up button",
         "Read by everybody on the sign-up page, under the Sign Up button, before they have an account.", "Everybody who signs up",
         signup.KEY,
         (f"Short: up to {signup.LONGEST} characters.", "Only promises that Veye keeps. Ask a lawyer before you add one."),
         signup.SignupWords.model_validate, signup.problems_with, lambda words: {"words": words.model_dump(mode="json")},
         lambda: signup.built_in_words().model_dump(mode="json"), {"built_in": True},
         _signup_of, lambda value: render_text(signup.SignupWords.model_validate(value).doc).strip(),
         lambda words, db, number: {"html": render_html(words.doc)}),
)}


def _members_asked(db: Session, key: str) -> int | None:
    """How many members have said yes and would be asked to read new words. None
    where nobody agrees to the text."""
    if key == SPROUT:
        return (db.query(MemberSproutPermission.id).join(Member, Member.id == MemberSproutPermission.member_id)
                .filter(MemberSproutPermission.state == STATE_ON, Member.erasure_requested_at.is_(None), Member.archived_at.is_(None)).count())
    if key == SHARING:
        return len(HealthPermissionService(db).sharing_member_ids())
    return None


# ---- reading what was sent ---------------------------------------------------------------------------

_FIELD_NAMES = {
    "title": "Title", "purpose": "Why", "recipient": "Who gets it", "information": "What Sprout uses", "never": "What Sprout never gets",
    "separate": "A separate choice", "outside_ai": "Who processes it", "withdrawal": "Changing your mind", "without": "When it is off",
    "expiry_rule": "For how long", "summary": "First words", "details": "Full terms", "categories": "What is shared", "companion_use": "About Sprout",
    "not_covered": "What is not covered", "decline_effect": "Saying no", "doc": "The words", "numbers": "Telephone numbers",
}


def _sentence(exc: ValidationError) -> tuple[str, str]:
    """(field, why) for the first thing wrong with the shape of what was sent."""
    first = exc.errors()[0]
    field = next((str(part) for part in first["loc"] if str(part) in _FIELD_NAMES), "")
    why = str(first["msg"]).removeprefix("Value error, ")
    if first["type"] != "value_error":
        limit = (first.get("ctx") or {}).get("max_length")
        why = (f"This is too long: up to {limit}." if limit else "This is empty." if first["type"] == "string_too_short"
               else "Enter the country, the number in figures and the day it was checked." if field == "numbers" else f"This cannot be read ({why}).")
    return field, why


def _refuse(exc: ValidationError) -> HTTPException:
    field, why = _sentence(exc)
    return HTTPException(status_code=422, detail=f"{_FIELD_NAMES[field]}: {why}" if field else why)


class WordsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: dict


def _entry(key: str) -> safety.ReplyText | Page:
    found = safety.TEXTS.get(key) or PAGES.get(key)
    if found is None:
        raise HTTPException(status_code=404, detail="There is no such text.")
    return found


def _read(entry: safety.ReplyText | Page, raw: dict) -> Any:
    return safety.ReplyValue.model_validate(raw) if isinstance(entry, safety.ReplyText) else entry.read(raw)


def _problems(entry: safety.ReplyText | Page, value: Any) -> dict[str, list[Problem]]:
    if isinstance(entry, safety.ReplyText):
        found = safety.problems_with(entry.key, value)
        return {"doc": found} if found else {}
    return entry.problems(value)


def _draft_key(entry: safety.ReplyText | Page) -> str:
    return f"{safety.KEY}:{entry.key}" if isinstance(entry, safety.ReplyText) else entry.policy_key


# ---- what the screen is told -----------------------------------------------------------------------------

def _reply_rows(rows: list[PlatformPolicyVersion], key: str) -> list[PlatformPolicyVersion]:
    """The published sets in which this text was the one that changed."""
    return [row for row in rows if (row.value or {}).get("changed") == key]


def _reply_value(raw: object) -> dict | None:
    try:
        return safety.ReplyValue.model_validate(raw).model_dump(mode="json")
    except ValidationError:
        return None


def _state(db: Session, entry: safety.ReplyText | Page, sets: list[PlatformPolicyVersion] | None = None) -> dict:
    """The words in use, whose they are, and every version before them."""
    store = PolicyStore(db)
    if isinstance(entry, safety.ReplyText):
        rows = sets if sets is not None else store.history(safety.KEY, limit=200)
        latest = rows[0] if rows else None
        raw = safety.texts_in(latest).get(entry.key)
        used = _reply_value(raw) if raw is not None and safety.readable(entry.key, raw) is not None else None
        mine = _reply_rows(rows, entry.key)
        history = [{"value": None if row.value.get("built_in") else _reply_value(safety.texts_in(row).get(entry.key)),
                    "built_in": bool(row.value.get("built_in")), "mark": f"{SAFETY_COPY_VERSION}-w{row.version}"} for row in mine]
        broken = raw is not None and used is None
        built = safety.built_in_value(entry.key).model_dump(mode="json")
        text = safety.ReplyValue.model_validate(used).doc.text() if used is not None else BUILT_IN[entry.key]
    else:
        mine = store.history(entry.policy_key, limit=200)
        used = entry.of(mine[0]) if mine else None
        history = [{"value": entry.of(row), "built_in": bool((row.value or {}).get("built_in")), "mark": None} for row in mine]
        broken = bool(mine) and used is None and not history[0]["built_in"]
        built = entry.built_in()
        text = entry.text(used or built)
    last = mine[0] if mine else None
    total = len(mine)
    return {
        "value": used or built, "built_in": built, "text": text, "source": "published" if used is not None else "built_in", "broken": broken,
        "changed_at": aware(last.published_at) if last is not None else None, "changed_by": last.published_by_name if last is not None else None,
        "history": [{**said, "number": total - index, "at": aware(row.published_at), "by": row.published_by_name}
                    for index, (row, said) in enumerate(zip(mine, history, strict=True))],
    }


def _about(entry: safety.ReplyText | Page) -> dict:
    reply = isinstance(entry, safety.ReplyText)
    return {"key": entry.key, "title": entry.title, "when": entry.when, "kind": "reply" if isinstance(entry, safety.ReplyText) else entry.kind,
            "group": "replies" if isinstance(entry, safety.ReplyText) else entry.group, "section": entry.section if isinstance(entry, safety.ReplyText) else "",
            "who": "The person who wrote to Sprout" if reply else entry.who}  # type: ignore[union-attr]


def _detail(db: Session, key: str) -> dict:
    entry = _entry(key)
    draft = PolicyStore(db).draft(_draft_key(entry))
    value = None
    if draft is not None:
        try:
            read = _read(entry, draft.value)
            value = _sharing_edit(read) if key == SHARING else read.model_dump(mode="json")
        except ValidationError:
            value = None    # nothing that can be edited: as if it were not there
    asked = _members_asked(db, key)
    return {
        **_about(entry), **_state(db, entry),
        "rules": entry.rules() if isinstance(entry, safety.ReplyText) else list(entry.rules),
        "draft": None if draft is None or value is None else {"value": value, "saved_at": aware(draft.updated_at), "saved_by": draft.created_by_name},
        "members_asked": asked,
        "asked_again": None if asked is None else ASKED_AGAIN.format(who="Sprout" if key == SPROUT else "the team"),
        "lines": ([{"key": line.key, "name": line.name} for line in sprout.LINES] if key == SPROUT
                  else [{"key": kind, "name": name} for kind, name in sharing.CATEGORY_NAMES.items()] if key == SHARING else []),
    }


@admin_router.get("")
def every_text(db: Session = Depends(get_db)) -> dict:
    store = PolicyStore(db)
    sets = store.history(safety.KEY, limit=200)
    drafts = {row[0] for row in db.query(PlatformPolicyVersion.key).filter(PlatformPolicyVersion.status == "draft").all()}
    entries: list[safety.ReplyText | Page] = [*safety.TEXTS.values(), *PAGES.values()]
    rows = []
    for entry in entries:
        state = _state(db, entry, sets)
        rows.append({**_about(entry), **{name: state[name] for name in ("text", "source", "broken", "changed_at", "changed_by")},
                     "has_draft": _draft_key(entry) in drafts})
    return {"groups": [{"key": key, "title": title, "about": about, "entries": [row for row in rows if row["group"] == key]} for key, title, about in GROUPS]}


@admin_router.get("/{key}")
def one_text(key: str, db: Session = Depends(get_db)) -> dict:
    return _detail(db, key)


@admin_router.put("/{key}/draft")
def save_draft(key: str, payload: WordsIn, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    """A draft need not pass the checks yet; the screen says what is left."""
    entry = _entry(key)
    try:
        value = _read(entry, payload.value)
    except ValidationError as exc:
        raise _refuse(exc) from exc
    PolicyStore(db).save_draft(_draft_key(entry), sharing.dump(value) if key == SHARING else value.model_dump(mode="json"),
                               by=Actor(principal.user_id, principal.display_name))
    db.commit()
    return _detail(db, key)


@admin_router.delete("/{key}/draft")
def discard_draft(key: str, db: Session = Depends(get_db)) -> dict:
    PolicyStore(db).discard_draft(_draft_key(_entry(key)))
    db.commit()
    return _detail(db, key)


@admin_router.post("/{key}/preview")
def preview(key: str, payload: WordsIn, db: Session = Depends(get_db)) -> dict:
    """What the member would see, and what stands in the way of publishing it."""
    entry = _entry(key)
    try:
        value = _read(entry, payload.value)
    except ValidationError as exc:
        field, why = _sentence(exc)
        return {"problems": [{"field": field, "why": why, "sentence": ""}], "shown": None}
    found = [{"field": field, **problem.as_dict()} for field, problems in _problems(entry, value).items() for problem in problems]
    if isinstance(entry, safety.ReplyText):
        shown = {"reply": safety.bubble(key, value.doc.text(), safety.safety_words(db), escalation=get_or_create_settings(db).escalation_response)}
        db.rollback()       # nothing is kept, a settings row made on the way included
        return {"problems": found, "shown": shown}
    return {"problems": found, "shown": entry.preview(value, db, len(PolicyStore(db).history(entry.policy_key, limit=200)) + 1)}


def _publish(db: Session, principal: CurrentPrincipal, entry: safety.ReplyText | Page, value: Any | None) -> dict:
    """`value` None: back to the words Veye was built with."""
    store, by = PolicyStore(db), Actor(principal.user_id, principal.display_name)
    asked = _members_asked(db, entry.key)
    note = "Back to the words Veye was built with." if value is None else None
    if isinstance(entry, safety.ReplyText):
        policy_key, base = safety.KEY, store.current(safety.KEY)
        texts = safety.texts_in(base)
        if value is None:
            texts.pop(entry.key, None)
        else:
            texts[entry.key] = value.model_dump(mode="json")
        kept: dict = {"texts": texts, "changed": entry.key, "built_in": value is None}
    else:
        policy_key, base = entry.policy_key, store.current(entry.policy_key)
        kept = entry.back if value is None else entry.keep(value)
        if entry.key == SHARING and value is not None and sharing.is_material_change(sharing.terms_of(base).value, value):
            note = "Material change: purpose or recipient changed."
    expected = int(base.version or 0) + 1 if base is not None else 1
    taken = HTTPException(status_code=409, detail="Someone else published at the same moment. Reload and try again.")
    try:
        row = store.publish(policy_key, kept, by=by, note=note)
    except PolicyConflict as exc:
        raise taken from exc
    if row.version != expected:
        db.rollback()       # what this was made from is no longer what is published
        raise taken
    if isinstance(entry, safety.ReplyText):
        store.discard_draft(_draft_key(entry))
    record_audit(db, principal, "settings.words.back_to_built_in" if value is None else "settings.words.published", "policy", entry.key,
                 {"text": entry.title, "version": row.version, **({} if asked is None else {"members_asked": asked})})
    db.commit()
    return _detail(db, entry.key)


@admin_router.post("/{key}/publish")
def publish(key: str, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    entry = _entry(key)
    draft = PolicyStore(db).draft(_draft_key(entry))
    if draft is None:
        raise HTTPException(status_code=409, detail="There is no draft to publish. Save a draft first.")
    try:
        value = _read(entry, draft.value)
    except ValidationError as exc:
        raise _refuse(exc) from exc
    found = [problem for problems in _problems(entry, value).values() for problem in problems]
    if found:
        raise HTTPException(status_code=422, detail=explained(found))
    now = _state(db, entry)
    same = _sharing_edit(value) if key == SHARING else value.model_dump(mode="json")
    if same == now["value"] and not now["broken"]:
        raise HTTPException(status_code=409, detail="These are the words in use already, so there is nothing to publish.")
    return _publish(db, principal, entry, value)


@admin_router.post("/{key}/built-in")
def back_to_built_in(key: str, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    entry = _entry(key)
    now = _state(db, entry)
    if now["source"] == "built_in" and not now["broken"]:
        raise HTTPException(status_code=409, detail="The words Veye was built with are in use already.")
    return _publish(db, principal, entry, None)


@public_router.get("/to-read")
def words_to_read(principal: CurrentPrincipal = Depends(require_member), db: Session = Depends(get_db)) -> dict:
    """Which permissions this member gave under words that have been changed
    since, so that the application can ask them to read the new ones. Reading
    this decides nothing and writes nothing."""
    assert principal.member_id is not None
    items = []
    mine = SproutPermissionService(db).current(principal.member_id)
    sprout_terms = sprout.current_terms(db)
    if mine is not None and mine.state == STATE_ON and sprout.changed_since(mine.policy_version, sprout_terms.label):
        items.append({"key": SPROUT, "label": sprout_terms.label})
    shared = HealthPermissionService(db).current(principal.member_id)
    sharing_terms = sharing.current_terms(db)
    if shared is not None and shared.shares_health_data and sharing.changed_since(shared.policy_version, sharing_terms.label):
        items.append({"key": SHARING, "label": sharing_terms.label})
    return {"items": items}


@public_router.get("/signup")
def signup_words(db: Session = Depends(get_db)) -> dict:
    """What the sign-up page shows. 404 while its built-in words are in use."""
    found = signup.current(db)
    if found is None:
        raise HTTPException(status_code=404, detail="Not published.")
    return found
