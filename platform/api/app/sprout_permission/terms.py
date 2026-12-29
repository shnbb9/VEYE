"""What a member reads before switching Sprout personalization on.

Every sentence is a promise the code keeps. An administrator may publish other
words for it (owner, 28 Dec 2026: Settings -> Safety and permission words), and
the promise does not move with them:

  * the list of what Sprout gets has one line for each kind of record the code
    reads (`LINES`). A line can be reworded; it cannot be taken away or added,
    because the code would still use it, or never would;
  * who processes it is a fact of the code (`COVERS_OUTSIDE_AI`, `covers`):
    Google Cloud, which works for Veye, and no other AI company. Nothing in the
    console reads or sets it, and words that name another one are refused;
  * published words are a new version with its own label and hash. What a member
    agreed to before stays recorded as it was, they are asked again, and until
    they agree Sprout uses what they agreed to and nothing else (`agreed_scopes`).

The words below are the ones Veye was built with, used until others are
published. When what the code does changes, change them and bump TERMS_VERSION
and POLICY_VERSION together: words published over the earlier version are then
set aside, because they describe something else.

ENGINEERING DRAFT, pending Cara's and counsel's approval. None of it says
"HIPAA" or "authorization": no counsel has approved those terms.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.policies.models import PlatformPolicyVersion
from app.policies.richtext import CONTROL, RichDoc, paragraphs, render_html, render_text
from app.policies.service import PolicyStore, aware, content_hash
from app.words.guards import Problem, must_say, only_what_is_so, other_ai_problems, sentences, unapproved_terms

log = logging.getLogger("veye.words")

KEY = "sprout_permission_words"

TERMS_VERSION = 3
POLICY_VERSION = "sprout-personalization-2026-12-29-v3"

TITLE = "Let Sprout use my health information"
PURPOSE = "So Sprout can answer you about your own food, moods and progress, and write your Personal tip."
RECIPIENT = "Sprout. Not the Veye team."


@dataclass(frozen=True)
class Line:
    """One line of what Sprout gets, and the records behind it."""

    key: str
    name: str                    # what the console calls it
    text: str
    scopes: tuple[str, ...]      # companion/policy.py, MEMBER_DATA_SCOPES
    must_name: tuple[str, ...]   # what any wording of it has to say


# Every scope is behind exactly one line. (Owner, 29 Dec 2026: what they ate,
# their notes, their photos and their food choices too.)
LINES = (
    Line("results", "Results", "Your results: Health Number, Health Assessment, Simple Quiz, body composition and blood markers, and how they changed",
         ("health_number_summary", "body_composition_summary", "blood_marker_summary", "health_assessment_summary", "simple_quiz_summary", "result_history"),
         (r"\bhealth number\b", r"\bhealth assessment\b", r"\bsimple quiz\b", r"\bbody composition\b|\bbmi\b|\bbody fat\b", r"\bblood\b")),
    Line("food_diary", "Food Diary", "Your Food Diary: how often you log, and from the last 14 days what you ate, how you felt and your notes",
         ("food_pattern_summary", "food_diary_entries"), (r"\bfood diary\b", r"\bate\b|\beat\b", r"\bnotes?\b")),
    Line("meal_photos", "Meal photos", "Your meal photos: the latest ones, when you ask about a meal", ("meal_photos",), (r"\bphotos?\b|\bpictures?\b",)),
    Line("food_choices", "Food Choices", "Your Food Choices: the foods you picked and added", ("food_choices",), (r"\bfood choices\b",)),
    Line("meal_plans", "Meal plans", "Your meal plans: the days you saved, with their meals and notes", ("meal_plans",), (r"\bmeal plans?\b", r"\bnotes?\b")),
    Line("moods", "Moods", "Your moods: how often you logged each one, your Balance score, and each day of the last 14 with your notes",
         ("mood_summary", "mood_entries"), (r"\bmoods?\b", r"\bnotes?\b")),
)
INFORMATION = tuple(line.text for line in LINES)
LINE_NAMES = {line.key: line.name for line in LINES}
ALL_SCOPES = frozenset(scope for line in LINES for scope in line.scopes)

# What earlier words covered. Somebody who agreed to version 1 agreed to its
# five kinds of summary only, and Sprout keeps to that; version 2 added two.
FIRST_VERSION = "sprout-personalization-2026-11-25-v1"
SECOND_VERSION = "sprout-personalization-2026-12-26-v2"
FIRST_SCOPES = frozenset(("health_number_summary", "body_composition_summary", "blood_marker_summary", "mood_summary", "food_pattern_summary"))
ADDED_IN_V2 = ("health_assessment_summary", "simple_quiz_summary")
NEVER = ("Sprout calls you by your first name. From your account it never gets your last name, your date of birth, your email address or any other "
         "contact details, and it never gets anything about other members.")
SEPARATE = ("This is separate from sharing with the Veye team. It does not let the team see your health information. "
            "If you don't share with the team, answers Sprout writes from it are hidden from them too.")
OUTSIDE_AI = ("Sprout is an AI. It runs on Google Cloud, which works for Veye under an agreement. To write an answer, the information above is sent there. "
              "No other AI company gets it. If Sprout looks something up on the web, it searches for the subject only, never with your name, your results or your notes.")
WITHDRAWAL = ("You can turn this off here at any time. From your next message, Sprout answers without your health "
              "information, and your Personal tip is removed. What Sprout already told you stays in your conversation.")
WITHOUT = "If you leave this off, Sprout still answers about Veye, food and the app, without your health information."
EXPIRY_RULE = "Until you turn it off."

# The promise in OUTSIDE_AI, as a fact the code asks about: one company, by its
# hosted service and the running identity (never a developer's key), and only
# for somebody who agreed to words that said so (`covers_outside`).
COVERS_OUTSIDE_AI = True
COVERED_PROVIDER, COVERED_BACKEND = "gemini", "vertex"


def covers(described: dict) -> bool:
    """Is this the outside service that the words name? `described` is what the
    provider says about itself."""
    return COVERS_OUTSIDE_AI and described.get("provider") == COVERED_PROVIDER and described.get("backend") == COVERED_BACKEND


# ---- the words as they are published ----------------------------------------------------

class SproutWords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    purpose: str = Field(min_length=1, max_length=300)
    recipient: str = Field(min_length=1, max_length=160)
    information: dict[str, str]
    never: RichDoc
    separate: RichDoc
    outside_ai: RichDoc
    withdrawal: RichDoc
    without: RichDoc
    expiry_rule: str = Field(min_length=1, max_length=120)

    @field_validator("title", "purpose", "recipient", "expiry_rule")
    @classmethod
    def _line(cls, value: str) -> str:
        return single_line(value)

    @field_validator("information")
    @classmethod
    def _every_line_and_no_other(cls, value: dict[str, str]) -> dict[str, str]:
        missing = [line.name for line in LINES if line.key not in value]
        if missing:
            raise ValueError(f"Sprout still uses this information, so its line has to stay: {', '.join(missing)}. Reword it instead.")
        if len(value) > len(LINES):
            raise ValueError("A line cannot be added: Sprout does not use anything else.")
        lines = {line.key: single_line(value[line.key]) for line in LINES}
        for key, text in lines.items():
            if not text or len(text) > 200:
                raise ValueError(f"The line about {LINE_NAMES[key]} needs between 1 and 200 characters. Sprout still uses this information, so members have to read it.")
        return lines


RICH = ("never", "separate", "outside_ai", "withdrawal", "without")


def single_line(value: str) -> str:
    text = " ".join((value or "").split())
    if CONTROL.search(text) or not text:
        raise ValueError("Write some words.")
    if "{{" in text or "}}" in text:
        raise ValueError("Take out the {{ }}: nothing is filled in here.")
    return text


def built_in_words() -> SproutWords:
    return SproutWords(title=TITLE, purpose=PURPOSE, recipient=RECIPIENT, information={line.key: line.text for line in LINES},
                       never=paragraphs(NEVER), separate=paragraphs(SEPARATE), outside_ai=paragraphs(OUTSIDE_AI),
                       withdrawal=paragraphs(WITHDRAWAL), without=paragraphs(WITHOUT), expiry_rule=EXPIRY_RULE)


class PublishedSproutWords(BaseModel):
    """One published version. `base`: which promise the words were written for.
    `built_in`: this version went back to the words Veye was built with."""

    model_config = ConfigDict(extra="forbid")
    base: str
    built_in: Literal[True] | None = None
    words: SproutWords | None = None


# ---- what they must hold to ---------------------------------------------------------------

# Never in a prompt built from the member's records (companion/context.py).
_NOT_USED = (r"(?:date of birth|birthdays?|last name|surname|full name|e-?mail|phone|address|contact details|location|"
             r"sleep|steps|heart rate|weight|measurements|medicines?|medications?|supplements?|lab results?|passwords?|payments?)")
_GETS = rf"\b(?:sprout|it)\b[^.!?]*\b(?:gets?|reads?|uses?|sees?|looks? at|receives?|knows?|is (?:given|sent|shown|told))\b[^.!?]*\b{_NOT_USED}\b"
# "Google never keeps it", "nothing leaves Veye".
_PROMISED_RE = re.compile(r"\b(?:nothing|never|not|no)\b[^.!?]*\b(?:leaves? veye|outside veye|(?:sent|shown|given) to google)\b|"
                          r"\bgoogle\b[^.!?]*\b(?:never|not|\w+n't|cannot|deletes?)\b[^.!?]*\b(?:gets?|sees?|process(?:es)?|keeps?|stores?|trains?|it|them)\b", re.IGNORECASE)
_WHY_NOT_USED = "Sprout does not get this from the member\u2019s records, so the words must not say that it does."


def words_problems(words: SproutWords) -> dict[str, list[Problem]]:
    """What stands in the way of publishing, field by field."""
    text = {name: render_text(getattr(words, name)).strip() if name in RICH else getattr(words, name) for name in type(words).model_fields if name != "information"}
    out: dict[str, list[Problem]] = {name: [] for name in type(words).model_fields}
    for name, value in text.items():
        if not value:
            out[name].append(Problem("This text is empty. Members have to be able to read it."))
        if len(value) > 1200:
            out[name].append(Problem("This is very long. Keep it under 1200 characters, so that members read it."))
        if "{{" in value:
            out[name].append(Problem("Take out the {{ }}: nothing is filled in here."))
        out[name] += unapproved_terms(value) + only_what_is_so(value, _GETS, _WHY_NOT_USED)
        out[name] += other_ai_problems(value)
        out[name] += only_what_is_so(value, r"\b(?:team|coach|somebody at veye|anyone at veye)\b[^.!?]*\b(?:see|sees|read|reads|open|opens|look at)\b",
                                     "Turning this on does not let the team see anything, so the words must not say that it does.")
    for line in LINES:
        said = words.information[line.key]
        if not all(re.search(pattern, said, re.IGNORECASE) for pattern in line.must_name):
            out["information"].append(Problem(f"This line is about {line.name}, which Sprout uses. It has to name everything in it, so that members know: \u201c{line.text}\u201d", said))
        out["information"] += unapproved_terms(said) + other_ai_problems(said)
        out["information"] += only_what_is_so(said, rf"\b{_NOT_USED}\b", _WHY_NOT_USED)
        others = [other for other in LINES if other is not line and re.search(rf"\b{re.escape(other.name)}\b", said, re.IGNORECASE)]
        if others:
            out["information"].append(Problem(f"This line is about {line.name} only. {others[0].name} has a line of its own.", said))
    out["never"] += must_say(text["never"], {
        "their last name": r"\b(?:last|full) name\b|\bsurname\b", "their contact details": r"\bcontact details\b|\be-?mail\b", "other members": r"\bother members\b|\banybody else\b|\banyone else\b"},
        "Veye keeps this promise about {}, so it has to stay in the text.")
    out["never"] += must_say(text["never"], {"never": r"\bnever\b|\bnot\b|n't\b"}, "It has to say that Sprout {} gets these.")
    out["separate"] += must_say(text["separate"], {"separate": r"\bseparate\b|\bon its own\b|\bnot part of\b", "sharing with the team": r"\bteam\b"},
                                "Members have to read that this is a choice of its own, apart from sharing with the team. Missing: {}.")
    out["outside_ai"] += must_say(text["outside_ai"], {"an AI": r"\bai\b", "Google": r"\bgoogle\b", "sent": r"\b(?:sent|sends|goes|processe[sd]|gets)\b"},
                                  "Members have to read that Sprout is an AI and that their information is sent to Google. Missing: {}.")
    out["outside_ai"] += [Problem("What Sprout uses is sent to Google, and nobody has checked a promise about what Google does with it, so the words must not make one.", sentence)
                          for sentence in sentences(text["outside_ai"]) if _PROMISED_RE.search(sentence)]
    out["recipient"] += must_say(words.recipient, {"Sprout": r"\bsprout\b"}, "{} is who gets the information, so it has to be named.")
    out["withdrawal"] += must_say(text["withdrawal"], {"at any time": r"\bany ?time\b|\bwhenever\b", "turn it off": r"\boff\b"},
                                  "Members can turn this off at any time, and have to read that. Missing: {}.")
    out["withdrawal"] += only_what_is_so(text["withdrawal"], r"\b(?:delet|eras|remov|forget)\w*\b[^.!?]*\b(?:conversations?|chats?|messages?|everything|all)\b|\b(?:conversations?|chats?|messages?|everything)\b[^.!?]*\b(?:delet|eras|remov|forg[eo]t)\w*\b",
                                         "What Sprout already said stays in the conversation, so the words must not say that it is removed.")
    out["expiry_rule"] += must_say(words.expiry_rule, {"until you turn it off": r"\buntil you\b.*\boff\b"}, "It lasts {}, and the words have to say so.")
    if re.search(r"\d|\b(?:days?|weeks?|months?|years?)\b", words.expiry_rule, re.IGNORECASE):
        out["expiry_rule"].append(Problem("Nothing ends by itself after a time, so the words must not name one.", words.expiry_rule))
    return {name: found for name, found in out.items() if found}


# ---- the terms in force ---------------------------------------------------------------------

@dataclass(frozen=True)
class SproutTerms:
    version: int
    label: str
    hash: str
    words: SproutWords = field(default_factory=built_in_words)
    published_at: datetime | None = None
    published_by: str = ""

    def information(self) -> list[str]:
        return [self.words.information[line.key] for line in LINES]

    def snapshot(self) -> dict:
        return {"scope": self.information(), "purpose": self.words.purpose, "recipient": self.words.recipient, "expiry_rule": self.words.expiry_rule}

    def as_dict(self) -> dict:
        words = self.words
        return {"version": self.version, "label": self.label, "hash": self.hash, "title": words.title, "purpose": words.purpose,
                "recipient": words.recipient, "information": self.information(), "expiry_rule": words.expiry_rule,
                **{name: render_text(getattr(words, name)).strip() for name in RICH},
                # Rendered here from the checked document, every word escaped.
                # Only for published words: the built-in ones have no formatting.
                "html": {} if self.label == POLICY_VERSION else {name: render_html(getattr(words, name)) for name in RICH}}


def built_in_terms() -> SproutTerms:
    return SproutTerms(version=TERMS_VERSION, label=POLICY_VERSION, hash=content_hash({
        "title": TITLE, "purpose": PURPOSE, "recipient": RECIPIENT, "information": list(INFORMATION), "never": NEVER,
        "separate": SEPARATE, "outside_ai": OUTSIDE_AI, "withdrawal": WITHDRAWAL, "without": WITHOUT,
        "expiry_rule": EXPIRY_RULE}))


def published_terms(words: SproutWords, number: int, *, at: datetime | None = None, by: str = "") -> SproutTerms:
    label = f"{POLICY_VERSION}-w{number}"
    return SproutTerms(version=TERMS_VERSION + number, label=label, words=words, published_at=at, published_by=by,
                       hash=content_hash({"label": label, "words": words.model_dump(mode="json")}))


def terms_of(row: PlatformPolicyVersion | None) -> SproutTerms:
    """The terms a published version stands for. Words that cannot be read, that
    break a promise, or that were written for an earlier one are not used: the
    built-in words are, which have a label of their own, so nobody is taken to
    have agreed to something they did not read."""
    if row is None:
        return built_in_terms()
    try:
        value = PublishedSproutWords.model_validate(row.value)
        if value.built_in or value.words is None:
            return built_in_terms()
        if value.base != POLICY_VERSION:
            log.warning("sprout permission words: version %s was written for %s; the built-in words are used", row.version, value.base)
            return built_in_terms()
        problems = words_problems(value.words)
    except Exception:
        log.exception("sprout permission words: version %s cannot be read; the built-in words are used", row.version)
        return built_in_terms()
    if problems:
        log.error("sprout permission words: version %s is not used, the built-in words are: %s", row.version, next(iter(problems.values()))[0].why)
        return built_in_terms()
    return published_terms(value.words, int(row.version or 0), at=aware(row.published_at), by=row.published_by_name or "")


def current_terms(db: Session | None = None) -> SproutTerms:
    """What a member reads and agrees to now. Without a database: the words Veye
    was built with."""
    return terms_of(PolicyStore(db).current(KEY)) if db is not None else built_in_terms()


def changed_since(agreed: str, current: str) -> bool:
    """Is what somebody agreed to not what is asked now? Then they are asked
    again: the words were changed from the console, or Veye's own have a new
    version (3 also covers more, and Google)."""
    return agreed != current


def _of_version(label: str, version: str) -> bool:
    return label == version or label.startswith(f"{version}-w")


def covers_outside(label: str) -> bool:
    """Did the words with this label say that the information is sent to
    Google? The earlier versions said that it was not."""
    return COVERS_OUTSIDE_AI and _of_version(label, POLICY_VERSION)


def agreed_scopes(policy_version: str) -> frozenset[str]:
    """What somebody who agreed under this label agreed to. Rewording changes
    nothing here: published words name exactly what the version they were
    published over uses, and their label begins with it. Anything older, or not
    known, is the first version and no more."""
    if _of_version(policy_version, POLICY_VERSION):
        return ALL_SCOPES
    if _of_version(policy_version, SECOND_VERSION):
        return FIRST_SCOPES | frozenset(ADDED_IN_V2)
    return FIRST_SCOPES
