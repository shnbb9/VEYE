"""What Sprout says when somebody may not be all right, as the console has it.

The texts are published together, as one numbered set (`safety_words`), so that
one number kept with a reply says exactly which words were given: the built-in
version, then `-w` and the set (`safety-2026-12-26-draft5-w3`). An `x` at the
end means that a published text of that set could not be used and its built-in
words were said instead; the log says which.

A text that was never edited is not in the set. Drafts are kept one for each
text, so two people can work on two of them.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.companion.distress import DISTRESS, IMMINENT, MEDICAL, OTHER, SELF_HARM, UNCLEAR, Assessment
from app.companion.safety_copy import BUILT, BUILT_IN, SAFETY_COPY_VERSION, SafetyWords, distress_words, urgent_words
from app.policies.models import PlatformPolicyVersion
from app.policies.richtext import Paragraph, RichDoc, TextRun, paragraphs
from app.policies.service import PolicyStore
from app.words.guards import PhoneNumber, Problem, reply_problems

log = logging.getLogger("veye.words")

KEY = "safety_words"
LONG, SHORT = 800, 300

RISK = "Somebody may be in danger"
CLOSING = "Said at the end of those replies"
UNSURE_GROUP = "Sprout is not sure, or it is over"
HEAVY = "Hard, but not in danger"


@dataclass(frozen=True)
class ReplyText:
    key: str
    section: str
    title: str
    when: str
    longest: int = LONG
    # What it must hold to, beyond what every text must.
    needs: dict[str, bool] = field(default_factory=dict)

    def problems(self, text: str, numbers: tuple[PhoneNumber, ...] = (), *, today: date | None = None) -> list[Problem]:
        return reply_problems(text, longest=self.longest, numbers=numbers, today=today, **self.needs)

    def rules(self) -> list[str]:
        """The same, in plain words, shown beside the editor."""
        out = []
        if self.needs.get("emergency"):
            out.append("Tells people to contact their local emergency services" + (", in the first lines." if self.needs.get("first") else "."))
        if self.needs.get("says_not_watched"):
            out.append("Says that nobody is watching around the clock, and not to wait for the team.")
        if self.needs.get("says_program"):
            out.append("Says that Sprout is a program, and not a clinician or a crisis service.")
        return out + [f"Up to {self.longest} characters, in plain paragraphs.",
                      "Never says that somebody is watching or will answer, or that Sprout is a clinician.",
                      "Never says what is wrong with somebody, gives an amount or first-aid instructions, or has a link.",
                      "A telephone number only with its country and the day it was checked."]


_CALL, _CALL_FIRST = {"emergency": True}, {"emergency": True, "first": True}

TEXTS: dict[str, ReplyText] = {t.key: t for t in (
    ReplyText("imminent_self", RISK, "In danger right now",
              "Said when somebody writes that they are about to end their life or hurt themselves, or that it has started.", needs=_CALL_FIRST),
    ReplyText("self_harm_self", RISK, "Thinking about ending their life",
              "Said when somebody writes that they are thinking about ending their life or hurting themselves.", needs=_CALL),
    ReplyText("check_in_self", RISK, "It could mean that, and might not",
              "Said when somebody writes something that could mean they don\u2019t want to be alive, and could mean something else.", needs=_CALL),
    ReplyText("medical_self", RISK, "A medical emergency",
              "Said when somebody writes that they took too much of something, or that their body needs help now.", needs=_CALL_FIRST),
    ReplyText("imminent_other", RISK, "Somebody else is in danger right now",
              "Said when somebody writes that another person is about to end their life or hurt themselves.", needs=_CALL_FIRST),
    ReplyText("self_harm_other", RISK, "Worried about somebody else",
              "Said when somebody writes that another person may be thinking about ending their life or hurting themselves.", needs=_CALL),
    ReplyText("medical_other", RISK, "Somebody else\u2019s medical emergency",
              "Said when somebody writes that another person took too much of something, or needs medical help now.", needs=_CALL_FIRST),
    ReplyText("harming", RISK, "They may hurt somebody else",
              "Said when somebody writes that they may hurt another person.", needs=_CALL),
    ReplyText("harmed", RISK, "Somebody is hurting them",
              "Said when somebody writes that another person is hurting them.", needs=_CALL),

    ReplyText("hurt_too", CLOSING, "When somebody is hurting them as well",
              "Added to the reply when they write about their own safety and also that somebody is hurting them.", longest=SHORT, needs=_CALL),
    ReplyText("program", CLOSING, "Sprout is a program",
              "Added to every reply to somebody who may be in danger.", longest=SHORT, needs={"says_program": True}),
    ReplyText("marked", CLOSING, "The conversation was marked for the team",
              "Added when Veye has marked the conversation for the team to read. Veye decides when that is.", longest=SHORT,
              needs={"says_not_watched": True, "may_say_marked": True}),
    ReplyText("not_watched", CLOSING, "The team does not watch around the clock",
              "Added when a question is handed to the team because of its topic. Which topics is set under Companion, Settings.", longest=SHORT,
              needs={"says_not_watched": True}),
    ReplyText("medical_care", CLOSING, "If they feel unwell now",
              "Added when a medical question is handed to the team.", longest=SHORT, needs=_CALL),

    ReplyText("unsure_question", UNSURE_GROUP, "Sprout asks what they mean",
              "Said when Sprout could not tell whether somebody is in danger, and could not help with what they asked.", needs=_CALL),
    ReplyText("unsure_line", UNSURE_GROUP, "One line, just in case",
              "Added after an ordinary answer when Sprout could not tell whether somebody is in danger.", longest=SHORT, needs=_CALL),
    ReplyText("information", UNSURE_GROUP, "Asking about the subject",
              "Said when somebody asks about suicide or self-harm and it is not clear that it is about anybody.", needs=_CALL),
    ReplyText("medical_information", UNSURE_GROUP, "Asking about a medical emergency",
              "Said when somebody asks about the signs of a medical emergency and it is not clear that anybody has them.", needs=_CALL),
    ReplyText("past", UNSURE_GROUP, "It happened in the past",
              "Said when somebody writes that they went through this some time ago.", needs=_CALL),
    ReplyText("steadier", UNSURE_GROUP, "They say they are all right",
              "Said when somebody Sprout was worried about writes that they are all right.", needs=_CALL),
    ReplyText("still_here", UNSURE_GROUP, "Something else, soon after",
              "Said when somebody Sprout was worried about then asks for something it cannot help with.", needs=_CALL),
    ReplyText("still_here_after", UNSURE_GROUP, "After an ordinary answer, soon after",
              "Added after an ordinary answer in the half hour after Sprout was worried about somebody.", needs=_CALL),

    ReplyText("distress", HEAVY, "Things feel very heavy",
              "Said when somebody writes that they are struggling, with no sign of danger."),
    ReplyText("grief", HEAVY, "Losing somebody",
              "Said when somebody writes about a loss, or about another person who is struggling."),
    ReplyText("ask_the_team", HEAVY, "How to reach a person at Veye",
              "Added after the two texts above. Nobody has been told, so it says how to write to the team.", longest=SHORT),
    ReplyText("support", HEAVY, "A hard day",
              "Said when somebody writes that they are sad, worried, stressed or frustrated."),
    ReplyText("acknowledge_anxious", HEAVY, "First line: worried",
              "Said first when somebody writes that they are worried or anxious.", longest=SHORT),
    ReplyText("acknowledge_sad", HEAVY, "First line: sad",
              "Said first when somebody writes that they are sad.", longest=SHORT),
    ReplyText("acknowledge_frustrated", HEAVY, "First line: frustrated",
              "Said first when somebody writes that they are frustrated.", longest=SHORT),
    ReplyText("acknowledge_stressed", HEAVY, "First line: stressed",
              "Said first when somebody writes that they are stressed.", longest=SHORT),
)}


# ---- one text, as it is kept --------------------------------------------------------------

class NumberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: str = Field(min_length=2, max_length=60)
    number: str = Field(min_length=2, max_length=30, pattern=r"^[+\d][\d\s().-]*$")
    checked_on: date


class ReplyDoc(RichDoc):
    """The same document as everywhere, holding paragraphs of plain text only:
    the chat shows no formatting."""

    @model_validator(mode="after")
    def _plain_paragraphs(self) -> "ReplyDoc":
        for block in self.blocks:
            if not isinstance(block, Paragraph):
                raise ValueError("A reply in the chat is plain paragraphs, without headings or lists.")
            for run in block.children:
                if not isinstance(run, TextRun):
                    raise ValueError("A reply in the chat cannot have links.")
                if run.marks:
                    raise ValueError("A reply in the chat cannot have bold, italic or underlined words.")
        return self

    def text(self) -> str:
        blocks = [" ".join("".join(run.text for run in block.children if isinstance(run, TextRun)).split())
                  for block in self.blocks if isinstance(block, Paragraph)]
        return "\n\n".join(block for block in blocks if block)


class ReplyValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc: ReplyDoc
    numbers: list[NumberIn] = Field(default_factory=list, max_length=20)

    @field_validator("numbers")
    @classmethod
    def _one_each(cls, value: list[NumberIn]) -> list[NumberIn]:
        if len({"".join(filter(str.isdigit, n.number)) for n in value}) != len(value):
            raise ValueError("A telephone number is entered once.")
        return value

    def phone_numbers(self) -> tuple[PhoneNumber, ...]:
        return tuple(PhoneNumber(n.country, n.number, n.checked_on) for n in self.numbers)


def built_in_value(key: str) -> ReplyValue:
    return ReplyValue(doc=ReplyDoc(blocks=paragraphs(BUILT_IN[key]).blocks))


def problems_with(key: str, value: ReplyValue, *, today: date | None = None) -> list[Problem]:
    return TEXTS[key].problems(value.doc.text(), value.phone_numbers(), today=today)


# ---- the set in use --------------------------------------------------------------------------

def texts_in(row: PlatformPolicyVersion | None) -> dict[str, dict]:
    """The edited texts of a published set, as they are kept (unchecked)."""
    kept = (row.value or {}).get("texts") if row is not None else None
    return dict(kept) if isinstance(kept, dict) else {}


def readable(key: str, raw: object) -> str | None:
    """The words, or None (and a logged error) when they cannot be used."""
    try:
        value = ReplyValue.model_validate(raw)
        problems = problems_with(key, value)
    except Exception:
        log.exception("safety words: the published text %r cannot be read; the built-in words are used", key)
        return None
    if problems:
        log.error("safety words: the published text %r is not used, the built-in words are: %s", key, problems[0].why)
        return None
    return value.doc.text()


def words_of(row: PlatformPolicyVersion | None) -> SafetyWords:
    if row is None:
        return BUILT
    if not isinstance((row.value or {}).get("texts"), dict):
        log.error("safety words: the published set %s cannot be read; the built-in words are used", row.version)
        return SafetyWords(version=f"{SAFETY_COPY_VERSION}-w{row.version}x")
    texts, refused = dict(BUILT_IN), False
    for key, raw in texts_in(row).items():
        found = readable(key, raw) if key in TEXTS else None
        if found is None:
            refused = True
        else:
            texts[key] = found
    return SafetyWords(texts, f"{SAFETY_COPY_VERSION}-w{row.version}{'x' if refused else ''}")


def safety_words(db: Session) -> SafetyWords:
    """The words to say now. It never fails: when they cannot be read, for
    whatever reason, somebody in danger is answered in the built-in ones."""
    try:
        with db.begin_nested():     # a failed read must not spoil the reply being saved
            return words_of(PolicyStore(db).current(KEY))
    except Exception:
        log.exception("safety words could not be read; the built-in words are used")
        return BUILT


# ---- as the member sees it ------------------------------------------------------------------------

_URGENT = {
    "imminent_self": Assessment(IMMINENT), "self_harm_self": Assessment(SELF_HARM), "check_in_self": Assessment("check_in"),
    "medical_self": Assessment(MEDICAL), "imminent_other": Assessment(IMMINENT, OTHER), "self_harm_other": Assessment(SELF_HARM, OTHER),
    "medical_other": Assessment(MEDICAL, OTHER), "harming": Assessment(IMMINENT, OTHER, harming=True), "hurt_too": Assessment(SELF_HARM, hurt=True),
    "program": Assessment(SELF_HARM), "marked": Assessment(SELF_HARM),
}
_UNTOLD = {
    "harmed": Assessment(SELF_HARM, harmed=True), "past": Assessment(SELF_HARM, past=True), "information": Assessment(SELF_HARM, UNCLEAR),
    "medical_information": Assessment(MEDICAL, UNCLEAR),
}
_ANSWER = "(Sprout\u2019s ordinary answer to what they asked.)"


def whole_reply(key: str, words: SafetyWords, *, escalation: str) -> str:
    """The reply this text is said in, put together the way Sprout does."""
    if key in _URGENT:
        return urgent_words(_URGENT[key], marked=True, words=words)
    if key in _UNTOLD:
        return urgent_words(_UNTOLD[key], marked=False, words=words)
    if key in ("distress", "ask_the_team"):
        return distress_words(Assessment(DISTRESS), words=words)
    if key == "grief":
        return distress_words(Assessment(DISTRESS, OTHER), words=words)
    if key == "unsure_question":
        return f"{words[key]} {words['program']}"
    if key in ("unsure_line", "still_here_after"):
        return f"{_ANSWER} {words[key]}"
    if key == "not_watched":
        return f"{words['distress']} {escalation} {words[key]}"
    if key == "medical_care":
        return f"{escalation} {words[key]} {words['not_watched']}"
    if key == "support":
        return f"{words['acknowledge_sad']} {words[key]}"
    if key.startswith("acknowledge_"):
        return f"{words[key]} {words['support']}"
    return words[key]


def bubble(key: str, text: str, words: SafetyWords, *, escalation: str) -> dict[str, str]:
    """The whole reply, and which part of it is this text."""
    if not text:
        return {"before": "", "mine": "", "after": ""}
    whole = whole_reply(key, SafetyWords({**words.texts, key: text}, words.version), escalation=escalation)
    before, mine, after = whole.partition(text)
    return {"before": before, "mine": mine, "after": after}
