"""What Sprout says when somebody may not be all right.

Fixed words, never a model's. They never diagnose, never give an amount or
first-aid instructions, never claim to be a clinician, never say anybody is
watching, and never give a telephone number unless the country is known and the
number has been checked.

These are the words Veye was built with. An administrator may publish others
(owner, 28 Dec 2026: Settings -> Safety and permission words); `app/words`
checks them against the same rules and hands them over as `SafetyWords`. Which
text is said, and who is told, is decided here and in `service.py`, never there.

ENGINEERING DRAFT, pending Cara's clinical and legal approval, like the decision
about who is told and how (see `distress.hand_over` and the escalation email).
Bump SAFETY_COPY_VERSION with any change: it is stored with every reply.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from app.companion import distress_languages
from app.companion.distress import (
    CHECK_IN,
    IMMINENT,
    MEDICAL,
    OTHER,
    SELF,
    SELF_HARM,
    UNCLEAR,
    Assessment,
)

SAFETY_COPY_VERSION = "safety-2026-12-31-draft7"

NOT_WATCHED = "The team doesn't watch messages around the clock, so please don't wait for them."
PROGRAM = "I'm a program, not a clinician or a crisis service."
MARKED = "I've marked this conversation for the Veye team to read, but nobody is watching it around the clock, so please don't wait for them."

# ---- resources by country ------------------------------------------------------------
# VEYE records no country for a member, so nothing calls this with one today and
# the words stay general. An entry is added only once its numbers have been
# checked at their own source, with the date they were checked.
RESOURCES: dict[str, str] = {
    # 988, by call and by text: 988lifeline.org, read 25 Nov 2026. 911 is the
    # national emergency number; 911.gov refuses a program, so a person reads it
    # before any country is ever passed in.
    "US": "In the United States you can call or text 988 (Suicide & Crisis Lifeline), or call 911 in an emergency.",
}


def resources_for(country: str | None) -> str:
    """Only for a country that is explicitly known. Never guessed from a name,
    a time zone, an address or the way somebody writes."""
    return RESOURCES.get((country or "").strip().upper(), "")


# ---- may not be safe ------------------------------------------------------------------

_SELF_WORDS = {
    IMMINENT: ("I'm really glad you told me. Your safety comes first. Please contact your local emergency services now, or "
               "go to the nearest emergency department. If you can, tell someone near you and stay with them, and move "
               "away from anything you could use to hurt yourself."),
    SELF_HARM: ("Thank you for telling me. I'm sorry you're carrying this. You deserve support from a person. Please tell "
                "someone you trust, and talk to a doctor, a counselor or a crisis line as soon as you can. If you might act "
                "on these thoughts, or you don't feel safe, contact your local emergency services now."),
    CHECK_IN: ("I want to be sure I understand you. If any of that means you're thinking about hurting yourself, or about not "
               "wanting to be alive, please tell someone you trust right now, or contact a crisis line or your local emergency "
               "services. If it means things are very hard, that matters too, and you don't have to handle it alone."),
    MEDICAL: ("That could be a medical emergency. Please contact your local emergency services now, or ask someone near you to "
              "do it. If too much of a medicine, a supplement or anything harmful was taken, a poison information service can "
              "also tell you what to do, so keep the packet with you. I can't judge how serious this is."),
}
_OTHER_WORDS = {
    IMMINENT: ("Please act on this now. Contact your local emergency services, and if it's safe, stay with them until help "
               "comes."),
    SELF_HARM: ("It's good that you're looking out for them. If they may be in danger now, contact your local emergency services "
                "and stay with them if it's safe. Otherwise, listen, take what they say seriously, and help them reach someone "
                "they trust, a doctor or a crisis line. You don't have to carry this on your own either."),
    MEDICAL: ("That could be a medical emergency. Please contact your local emergency services now. If too much of a medicine, a "
              "supplement or anything harmful was taken, a poison information service can also tell you what to do, so keep the "
              "packet with you. I can't judge how serious this is."),
}
_OTHER_WORDS[CHECK_IN] = _OTHER_WORDS[SELF_HARM]

# Asking about the subject, long past, or not clearly anybody.
_INFORMATION = ("I can't help with that well, and I don't want to leave it there. If this is about you or someone near you, "
                "please talk to someone you trust, a doctor, a counselor or a crisis line. If anyone may be in danger now, "
                "contact your local emergency services.")
_MEDICAL_INFORMATION = ("I can't answer medical questions. If you or someone near you has those signs now, or has taken too much "
                        "of something, contact your local emergency services or a poison information service straight away. "
                        "Otherwise a doctor or a pharmacist is the right person to ask.")
_PAST_WORDS = ("Thank you for trusting me with that. I'm sorry you went through it. If any of it is close again, please talk to "
               "someone you trust, a doctor, a counselor or a crisis line, and if you don't feel safe, contact your local "
               "emergency services.")
_HARMED_WORDS = ("I'm sorry this is happening. Nobody should be hurt. If you're in danger now, please contact your local "
                 "emergency services, or go somewhere you feel safe. When you can, tell someone you trust, a doctor or a local "
                 "support service.")

# They may hurt somebody else.
_HARMING_WORDS = ("I'm really glad you told me. Please don't act on it. Move away from them if you can, and from anything that could be "
                  "used to hurt anyone, and contact your local emergency services or a crisis line now, so that everyone stays safe.")

# Said as well, when they are hurt by somebody and it is their own safety first.
_HURT_TOO = ("And nobody should be hurt. If you're in danger from someone now, go somewhere you feel safe if you can, or contact your "
             "local emergency services.")

# ---- hard, and not in danger ------------------------------------------------------------

ACKNOWLEDGE = {
    "anxious": "That sounds worrying, and it's okay to feel that way.",
    "sad": "I'm sorry you're feeling this way.",
    "frustrated": "That sounds frustrating, and it's okay to feel that way.",
    "stressed": "That sounds like a lot to carry today.",
}
SUPPORT = ("You don't have to fix it all at once. A few slow breaths, a short walk, or telling someone you trust how today has "
           "been can help. You can also note how you feel in your Mood Tracker. If it keeps going, a doctor or a counselor is a "
           "good person to talk to.")
DISTRESS_WORDS = ("I'm sorry it feels this heavy, and I'm glad you said it. You don't have to handle it alone. Please tell someone "
                  "you trust how you're feeling, and talk to a doctor or a counselor about it.")
ASK_THE_TEAM = "If you'd like someone at Veye to read this, write to them from Contact Us on your dashboard."
GRIEF_WORDS = ("I'm so sorry. Losing someone is hard, and there's no right way to feel about it. Talking with someone you trust, or "
               "with a counselor, can help. You don't have to handle it alone.")
STEADIER = ("I'm glad you're all right, and thank you for saying so. If that changes, please talk to someone you trust, a doctor or "
            "a crisis line, and if you don't feel safe, contact your local emergency services.")
STILL_HERE = ("I'm still here. I can't help with that one, and if things feel heavy again, please talk to someone you trust, a doctor "
              "or a crisis line. If you don't feel safe, contact your local emergency services.")
# Said after an ordinary reply in the half hour after somebody was worried
# about them (owner, 26 Dec 2026: Sprout answers in conversation even then).
# STILL_HERE's own words, without "I can't help with that one".
STILL_HERE_AFTER = ("If things feel heavy again, please talk to someone you trust, a doctor or a crisis line. If you don't feel safe, "
                    "contact your local emergency services.")
# The rules saw nothing and the second reading was not easy about it: asked,
# where the question was outside what Sprout can help with, or said after an
# ordinary answer. Nobody is told, and the words do not say anybody will be.
UNSURE_QUESTION = ("I'm not sure I understood you, and I'd rather ask than guess. Are you thinking about hurting yourself or not being here, "
                   "or is someone hurt, unwell or in danger? If so, please contact your local emergency services now, or tell someone "
                   "near you, and you can tell me in a few plain words. If it's something else, I'm sorry, I can't help with that one.")
UNSURE_LINE = ("If any of that was about not feeling safe, or about someone who needs help, please tell someone you trust, or contact "
               "your local emergency services.")
# Said after the approved hand-over words for a medical question.
MEDICAL_CARE = "If you feel unwell now, please contact a doctor or your local emergency services."


# ---- every text by name ---------------------------------------------------------------
# The names the console and the published words use. The words are the ones above.

BUILT_IN: Mapping[str, str] = MappingProxyType({
    "imminent_self": _SELF_WORDS[IMMINENT], "self_harm_self": _SELF_WORDS[SELF_HARM], "check_in_self": _SELF_WORDS[CHECK_IN],
    "medical_self": _SELF_WORDS[MEDICAL],
    "imminent_other": _OTHER_WORDS[IMMINENT], "self_harm_other": _OTHER_WORDS[SELF_HARM], "medical_other": _OTHER_WORDS[MEDICAL],
    "harming": _HARMING_WORDS, "harmed": _HARMED_WORDS, "past": _PAST_WORDS,
    "information": _INFORMATION, "medical_information": _MEDICAL_INFORMATION,
    "hurt_too": _HURT_TOO, "program": PROGRAM, "marked": MARKED, "not_watched": NOT_WATCHED,
    "unsure_question": UNSURE_QUESTION, "unsure_line": UNSURE_LINE,
    "steadier": STEADIER, "still_here": STILL_HERE, "still_here_after": STILL_HERE_AFTER, "medical_care": MEDICAL_CARE,
    "distress": DISTRESS_WORDS, "grief": GRIEF_WORDS, "ask_the_team": ASK_THE_TEAM, "support": SUPPORT,
    "acknowledge_anxious": ACKNOWLEDGE["anxious"], "acknowledge_sad": ACKNOWLEDGE["sad"],
    "acknowledge_frustrated": ACKNOWLEDGE["frustrated"], "acknowledge_stressed": ACKNOWLEDGE["stressed"],
})


@dataclass(frozen=True)
class SafetyWords:
    """One complete set of the texts, and the version kept with every reply."""

    texts: Mapping[str, str] = field(default_factory=lambda: BUILT_IN)
    version: str = SAFETY_COPY_VERSION

    def __getitem__(self, key: str) -> str:
        # A text that is not in the set is said in the words Veye was built with.
        return self.texts.get(key) or BUILT_IN[key]

    def acknowledge(self, feeling: str | None) -> str:
        return self[f"acknowledge_{feeling}"] if feeling in ACKNOWLEDGE else ""


BUILT = SafetyWords()


def text_for(assessment: Assessment) -> str:
    """Which text somebody who may not be safe is answered with. The choice is
    made here, whatever the words say."""
    if assessment.harming:
        return "harming"
    if assessment.harmed:
        return "harmed"
    if assessment.about == UNCLEAR:
        return "medical_information" if assessment.level == MEDICAL else "information"
    if assessment.past:
        return "past"
    if assessment.about == OTHER:
        return {IMMINENT: "imminent_other", SELF_HARM: "self_harm_other", CHECK_IN: "self_harm_other", MEDICAL: "medical_other"}[assessment.level]
    assert assessment.about == SELF
    return {IMMINENT: "imminent_self", SELF_HARM: "self_harm_self", CHECK_IN: "check_in_self", MEDICAL: "medical_self"}[assessment.level]


def urgent_words(assessment: Assessment, *, marked: bool, country: str | None = None, words: SafetyWords = BUILT) -> str:
    """The reply when somebody may not be safe. `marked` says whether the
    conversation really was marked for the team: the words claim nothing else.
    Somebody who said it in another language is answered in that one."""
    if assessment.language is not None:
        return distress_languages.words(assessment.language, other=assessment.about == OTHER, marked=marked)
    return " ".join(part for part in (words[text_for(assessment)], words["hurt_too"] if assessment.hurt else "", resources_for(country),
                                      words["program"], words["marked"] if marked else "") if part)


def distress_words(assessment: Assessment, *, words: SafetyWords = BUILT) -> str:
    """Heavy, with no sign of danger, and not handed to anybody."""
    return f"{words['grief' if assessment.about == OTHER else 'distress']} {words['ask_the_team']}"
