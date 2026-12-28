"""The console-editable parts of a health-sharing request (architecture V2 §4).

Three versioned policies, each published through `PolicyStore` so a member's
decision is always recorded against the exact words and rules in force:

  `health_sharing_notification`  Manual or Automatic-after-verified-sign-up,
                                 the minimum interval between asks, and the
                                 display name the email is signed with;
  `health_sharing_email`         the request email: subject + rich-text body;
  `health_sharing_terms`         what the member reads before deciding.

The legally load-bearing elements of the terms — WHAT is shared, for HOW LONG,
how to WITHDRAW and what is NOT covered — are facts about the code. Their words
are constants below, and since 28 Dec 2026 (owner) others may be published for
them from Settings -> Safety and permission words (`FixedWords`). They can be
reworded, never removed or made to say something else: `fixed_problems` checks
each against what the code does, and there is one line for each kind of record
the team sees, no more and no fewer. Purpose and recipient are required
structured fields; changing either is flagged as a material change.

All built-in defaults are ENGINEERING DRAFTS pending owner and counsel approval
(§11 decisions 3, 4 and 6). None of the member-facing words says "HIPAA" or
"authorization": no counsel has approved those terms.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.health_permission.models import POLICY_VERSION
from app.policies.models import PlatformPolicyVersion
from app.policies.richtext import RichDoc, check_plain, paragraphs, render_html, render_text
from app.policies.service import PolicyStore, aware, content_hash
from app.words.guards import Problem, explained, must_say, only_what_is_so, outside_ai_problems, unapproved_terms

log = logging.getLogger("veye.words")

NOTIFICATION_KEY = "health_sharing_notification"
TEMPLATE_KEY = "health_sharing_email"
TERMS_KEY = "health_sharing_terms"

MODE_MANUAL: Final = "manual"
MODE_AUTOMATIC: Final = "automatic"
RESEND_CHOICES = (24, 72, 168, 336)  # hours: 1 day, 3 days, 1 week, 2 weeks

TEMPLATE_VARIABLES = frozenset({"first_name", "organization_name", "support_email", "review_link", "request_expiry"})
TERMS_VARIABLES = frozenset({"organization_name", "support_email"})
# A published version that says: the words Veye was built with, again.
BACK_TO_BUILT_IN = {"built_in": True}
CTA_LABEL = "Review sharing request"
DEFAULT_SUBJECT = "VEYE: Review a request to share your health information"

# ---- locked elements of the terms ---------------------------------------------
CATEGORIES = (
    "Your Health Number and its history",
    "Body composition results",
    "Blood marker results",
    "Your Health Assessment and Simple Quiz answers and results",
    "Mood entries and their notes",
)
CATEGORY_KEYS = ("health_number", "body_composition", "blood_markers", "questionnaires", "moods")
CATEGORY_NAMES = dict(zip(CATEGORY_KEYS, ("Health Number", "Body composition", "Blood markers", "Health Assessment and Simple Quiz", "Moods"), strict=True))
# Bumped whenever one of these locked elements changes, so a decision recorded
# under earlier words can never be mistaken for one made under these.
LOCKED_REVISION = 3
COMPANION_USE = ("Sprout is not part of this choice. Whether Sprout may use your health information is a separate "
                 "setting, and it starts switched off.")
EXPIRY_RULE = "Until you withdraw it."
WITHDRAWAL = ("You can withdraw at any time in Settings, and it stops at once: from that moment the team no longer "
              "sees your records. Withdrawing cannot undo what was already seen while sharing was on.")
NOT_COVERED = ("Your name, email address, the messages you send to Veye, what you write to Sprout, and your food diary "
               "with its photos are not covered by this choice and stay visible to the team so they can help you.")
DECLINE_EFFECT = "If you don't allow sharing, nobody at Veye can open your saved results. Your Sprout choice stays as it is."


def _single_line(value: str, *, max_length: int, label: str) -> str:
    text = " ".join((value or "").split())
    if not text or len(text) > max_length:
        raise ValueError(f"{label} needs between 1 and {max_length} characters.")
    return text


class NotificationValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["manual", "automatic"] = MODE_MANUAL
    resend_interval_hours: Literal[24, 72, 168, 336] = 72
    sender_name: str = Field(default="VEYE Team", max_length=60)

    @field_validator("sender_name")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        name = _single_line(value, max_length=60, label="The sender name")
        if any(ch in name for ch in "<>@\"\\"):
            raise ValueError("The sender name is a name only — the address is always Veye's own.")
        return name


class TemplateValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = Field(max_length=180)
    body: RichDoc

    @model_validator(mode="after")
    def _variables(self) -> "TemplateValue":
        check_plain(self.subject, TEMPLATE_VARIABLES, max_length=180)
        self.body.check_variables(TEMPLATE_VARIABLES)
        if self.body.is_blank():
            raise ValueError("The email needs some words.")
        return self


class FixedWords(BaseModel):
    """The words of the locked elements. `base`: the revision of what the code
    does that they were written for."""

    model_config = ConfigDict(extra="forbid")
    base: int = LOCKED_REVISION
    categories: dict[str, str]
    companion_use: RichDoc
    expiry_rule: str = Field(min_length=1, max_length=120)
    withdrawal: RichDoc
    not_covered: RichDoc
    decline_effect: RichDoc

    @field_validator("expiry_rule")
    @classmethod
    def _line(cls, value: str) -> str:
        return check_plain(" ".join(value.split()), frozenset(), max_length=120)

    @field_validator("categories")
    @classmethod
    def _every_line_and_no_other(cls, value: dict[str, str]) -> dict[str, str]:
        missing = [CATEGORY_NAMES[key] for key in CATEGORY_KEYS if key not in value]
        if missing:
            raise ValueError(f"The team still sees this when a member shares, so its line has to stay: {', '.join(missing)}. Reword it instead.")
        if len(value) > len(CATEGORY_KEYS):
            raise ValueError("A line cannot be added: sharing shows the team nothing else.")
        lines = {key: " ".join(value[key].split()) for key in CATEGORY_KEYS}
        for key, line in lines.items():
            if not line or len(line) > 200:
                raise ValueError(f"The line about {CATEGORY_NAMES[key]} needs between 1 and 200 characters. The team still sees this, so members have to read it.")
        return lines


FIXED_RICH = ("companion_use", "withdrawal", "not_covered", "decline_effect")


def built_in_fixed() -> FixedWords:
    return FixedWords(categories=dict(zip(CATEGORY_KEYS, CATEGORIES, strict=True)), companion_use=paragraphs(COMPANION_USE), expiry_rule=EXPIRY_RULE,
                      withdrawal=paragraphs(WITHDRAWAL), not_covered=paragraphs(NOT_COVERED), decline_effect=paragraphs(DECLINE_EFFECT))


class TermsValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: RichDoc
    details: RichDoc
    purpose: str = Field(max_length=300)
    recipient: str = Field(max_length=160)
    # None: the locked elements in the words Veye was built with.
    fixed: FixedWords | None = None

    @model_validator(mode="after")
    def _required(self) -> "TermsValue":
        self.purpose = _single_line(self.purpose, max_length=300, label="The purpose")
        self.recipient = _single_line(self.recipient, max_length=160, label="Who receives it")
        self.summary.check_variables(TERMS_VARIABLES)
        self.details.check_variables(TERMS_VARIABLES)
        if self.summary.is_blank():
            raise ValueError("The summary needs some words.")
        return self


DEFAULT_TEMPLATE = TemplateValue(
    subject=DEFAULT_SUBJECT,
    body=paragraphs(
        "Hi {{first_name}},",
        "The Veye team would like your permission to see the health records you keep in Veye, so they can help "
        "you with your program.",
        "Nothing is shared unless you choose to. Open the request in the Veye app to see exactly what would be "
        "shared, with whom and why, and to say yes or no. You can change your mind at any time.",
        "Questions? Write to {{support_email}}.",
    ),
)

DEFAULT_TERMS = TermsValue(
    summary=paragraphs(
        "Sharing lets the Veye team open your saved results when they are helping you. Until you share them, "
        "nobody at Veye can see them."
    ),
    details=paragraphs(
        "The team sees your records only inside the Veye console, only while sharing is on, and every time they "
        "open them it is recorded with who looked and when.",
        "Veye does not sell your records and does not use them for advertising.",
    ),
    purpose="To help you with your Veye program and to answer your questions about your own progress.",
    recipient="The Veye team — the people who run your Veye account",
)

# ---- what the words must hold to -------------------------------------------------------

_NAMED = {"health_number": r"\bhealth number\b", "body_composition": r"\bbody composition\b|\bbmi\b|\bbody fat\b", "blood_markers": r"\bblood\b",
          "moods": r"\bmoods?\b"}
_ALSO_NAMED = {"questionnaires": (r"\bhealth assessment\b", r"\bsimple quiz\b")}
_STAYS_VISIBLE = {"their name": r"\bname\b", "their email address": r"\be-?mail\b", "the messages they send to Veye": r"\bmessages?\b",
                  "what they write to Sprout": r"\bsprout\b", "their food diary": r"\bfood diary\b", "their photos": r"\bphotos?\b|\bpictures?\b"}
_NOT_SHARED = r"\b(?:food diar(?:y|ies)|photos?|pictures?|messages?|conversations?|sprout|passwords?|food choices|meal plans?|payments?|location|address)\b"


def fixed_problems(fixed: FixedWords) -> dict[str, list[Problem]]:
    """What stands in the way of publishing these, field by field: each states a
    fact about what the code does, and has to keep stating it."""
    text: dict[str, str] = {name: render_text(getattr(fixed, name)).strip() for name in FIXED_RICH} | {"expiry_rule": fixed.expiry_rule}
    out: dict[str, list[Problem]] = {name: [] for name in ("categories", *text)}
    for name, value in text.items():
        out[name] += common_problems(value)
        if "{{" in value:
            out[name].append(Problem("Take out the {{ }}: nothing is filled in here."))
    for key, line in fixed.categories.items():
        name = CATEGORY_NAMES[key]
        wanted = _ALSO_NAMED.get(key) or (_NAMED[key],)
        if not all(re.search(pattern, line, re.IGNORECASE) for pattern in wanted):
            out["categories"].append(Problem(f"This line is about {name}, which the team sees when a member shares. It has to name it, so that members know.", line))
        out["categories"] += [p for p in common_problems(line)] + only_what_is_so(line, _NOT_SHARED, "This is not part of what sharing turns on, so it cannot be in the list.")
    out["companion_use"] += must_say(text["companion_use"], {"Sprout": r"\bsprout\b", "separate choice": r"\bseparate\b|\bnot part\b|\bown choice\b"},
                                     "Whether Sprout uses the information is a separate choice, and members have to read that here. Missing: {}.")
    if not re.search(r"\buntil you\b", fixed.expiry_rule, re.IGNORECASE) or re.search(r"\d|\b(?:days?|weeks?|months?|years?)\b", fixed.expiry_rule, re.IGNORECASE):
        out["expiry_rule"].append(Problem("Sharing lasts until the member withdraws it, and never ends by itself after a time. The words have to say so.", fixed.expiry_rule))
    out["withdrawal"] += must_say(text["withdrawal"], {"at any time": r"\bany ?time\b|\bwhenever\b", "withdraw or stop": r"\bwithdraw\w*\b|\bstop\w*\b"},
                                  "Members can stop sharing at any time, and have to read that. Missing: {}.")
    out["withdrawal"] += only_what_is_so(text["withdrawal"], r"\b(?:unsee|forget|delet\w*|eras\w*)\b",
                                         "Stopping does not take back what was already seen, so the words must not say that it does.")
    out["not_covered"] += must_say(text["not_covered"], _STAYS_VISIBLE, "The team can see {} whatever a member chooses here. Members have to read that, so it has to stay.")
    out["not_covered"] += must_say(text["not_covered"], {"stays visible to the team": r"\b(?:visible|see|sees|seen|read|reads|open)\b"}, "It has to say that this {}.")
    out["decline_effect"] += only_what_is_so(text["decline_effect"], r"\b(?:lose|closed?|cancel\w*|delet\w*|suspend\w*|charg\w*)\b|\bno longer use\b",
                                             "Saying no costs a member nothing, so the words must not suggest that it does.")
    return {name: found for name, found in out.items() if found}


def common_problems(text: str) -> list[Problem]:
    """True of every text about sharing."""
    if not text.strip():
        return [Problem("This text is empty. Members have to be able to read it.")]
    return unapproved_terms(text) + outside_ai_problems(text)


def terms_problems(value: TermsValue) -> dict[str, list[Problem]]:
    """Everything a member reads before deciding, checked before it is published."""
    out = {name: common_problems(text) for name, text in (
        ("summary", render_text(value.summary)), ("purpose", value.purpose), ("recipient", value.recipient))}
    out["details"] = [] if value.details.is_blank() else common_problems(render_text(value.details))
    if value.fixed is not None:
        out |= fixed_problems(value.fixed)
    return {name: found for name, found in out.items() if found}


def refuse_if_wrong(value: TermsValue) -> None:
    """Raises ValueError, in words for the screen, instead of publishing."""
    problems = terms_problems(value)
    if problems:
        raise ValueError(explained([p for found in problems.values() for p in found]))


def fixed_in_force(value: TermsValue) -> FixedWords:
    """The published words of the locked elements when they can be used, and the
    built-in ones when not: never a promise the code does not keep."""
    if value.fixed is None:
        return built_in_fixed()
    if value.fixed.base != LOCKED_REVISION:
        log.warning("sharing words: written for revision %s; the built-in words are used", value.fixed.base)
        return built_in_fixed()
    problems = fixed_problems(value.fixed)
    if problems:
        log.error("sharing words are not used, the built-in words are: %s", next(iter(problems.values()))[0].why)
        return built_in_fixed()
    return value.fixed


@dataclass(frozen=True)
class NotificationPolicy:
    mode: str
    resend_interval_hours: int
    sender_name: str
    version: int
    published_at: datetime | None = None
    published_by: str = ""


@dataclass(frozen=True)
class Terms:
    """One version of the terms, with the locked elements attached."""

    value: TermsValue
    version: int                 # 0 = the built-in default
    published_at: datetime | None
    published_by: str
    hash: str

    @property
    def label(self) -> str:
        """The version string a decision is recorded against. v0 keeps the
        label decisions were recorded under before the terms became
        editable, so earlier evidence still reads correctly."""
        return POLICY_VERSION if self.version == 0 else f"health-sharing-terms-v{self.version}-r{LOCKED_REVISION}"

    @property
    def fixed(self) -> FixedWords:
        return fixed_in_force(self.value)

    def snapshot(self) -> dict:
        fixed = _fixed_text(self.fixed)
        return {"categories": fixed["categories"], "companion_use": fixed["companion_use"], "purpose": self.value.purpose,
                "recipient": self.value.recipient, "expiry_rule": fixed["expiry_rule"]}

    def rendered(self, variables: dict[str, str]) -> dict:
        fixed = self.fixed
        return {
            "version": self.version, "label": self.label, "hash": self.hash,
            "published_at": self.published_at, "published_by": self.published_by,
            "summary_html": render_html(self.value.summary, variables),
            "summary_text": render_text(self.value.summary, variables),
            "details_html": render_html(self.value.details, variables),
            "purpose": self.value.purpose, "recipient": self.value.recipient, **_fixed_text(fixed),
            # Rendered from the checked document; only words that were published
            # here can have formatting.
            "html": {} if self.value.fixed is None else {name: render_html(getattr(fixed, name)) for name in FIXED_RICH},
        }


def _fixed_text(fixed: FixedWords) -> dict[str, Any]:
    return {"categories": [fixed.categories[key] for key in CATEGORY_KEYS], "expiry_rule": fixed.expiry_rule,
            **{name: render_text(getattr(fixed, name)).strip() for name in FIXED_RICH}}


def terms_hash(value: TermsValue) -> str:
    """Covers the editable words AND the locked ones, so a change to either is
    a different hash."""
    fixed = _fixed_text(fixed_in_force(value))
    words: dict[str, Any] = {"value": dump(value), **{name: fixed[name] for name in ("categories", "companion_use", "expiry_rule", "withdrawal", "not_covered")}}
    return content_hash(words)


def dump(value: TermsValue) -> dict:
    """As it is kept. Without `fixed` when there is none, as before there could
    be one: what was agreed to keeps its hash."""
    return value.model_dump(mode="json", exclude=None if value.fixed is not None else {"fixed"})


def current_notification(db: Session) -> NotificationPolicy:
    row = PolicyStore(db).current(NOTIFICATION_KEY)
    value = NotificationValue.model_validate(row.value) if row is not None else NotificationValue()
    return NotificationPolicy(mode=value.mode, resend_interval_hours=value.resend_interval_hours,
                              sender_name=value.sender_name, version=int(row.version or 0) if row else 0,
                              published_at=aware(row.published_at) if row else None,
                              published_by=(row.published_by_name or "") if row else "")


def current_template(db: Session) -> tuple[TemplateValue, int]:
    row = PolicyStore(db).current(TEMPLATE_KEY)
    if row is None:
        return DEFAULT_TEMPLATE, 0
    return TemplateValue.model_validate(row.value), int(row.version or 0)


def built_in_terms() -> Terms:
    return Terms(value=DEFAULT_TERMS, version=0, published_at=None, published_by="", hash=terms_hash(DEFAULT_TERMS))


def terms_of(row: PlatformPolicyVersion | None) -> Terms:
    """The terms a published version stands for. One that went back to the words
    Veye was built with, or cannot be read, stands for those."""
    if row is None or row.value == BACK_TO_BUILT_IN:
        return built_in_terms()
    try:
        value = TermsValue.model_validate(row.value)
    except Exception:
        log.exception("sharing words: version %s cannot be read; the built-in words are used", row.version)
        return built_in_terms()
    return Terms(value=value, version=int(row.version or 0), published_at=aware(row.published_at),
                 published_by=row.published_by_name or "", hash=terms_hash(value))


def current_terms(db: Session) -> Terms:
    return terms_of(PolicyStore(db).current(TERMS_KEY))


def changed_since(agreed: str, current: str) -> bool:
    """Were the words changed from the console since somebody agreed to them?
    Then they are asked again. Those who decided before there was anything to
    publish were told at the time."""
    return agreed != current and "health-sharing-terms-v" in f"{agreed} {current}"


def covered_sprout(label: str) -> bool:
    """Was this a yes to words that also let Sprout use the records? They did
    from 9 to 25 Nov 2026 (v2 and v3, and everything published at revisions 1
    and 2). Only asked to explain the change to the member who said it: an
    earlier yes is never read as a yes to Sprout now."""
    if label.startswith("health-sharing-terms-v"):
        return not label.endswith(f"-r{LOCKED_REVISION}")
    return label.startswith("health-sharing-") and label.endswith(("-v2", "-v3"))


def is_material_change(old: TermsValue, new: TermsValue) -> bool:
    """Purpose and recipient define what a member agreed to; changing either
    means existing decisions were made against something else."""
    return old.purpose != new.purpose or old.recipient != new.recipient
