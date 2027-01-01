"""What the editable safety and permission words may not say.

The console lets an administrator change these texts (owner, 28 Dec 2026).
They were fixed before because each one is said to somebody who may be in
danger, or is a promise the code keeps. So the words are free and what they
must hold to is not: every check here names the sentence it objects to and says
why in plain words, before anything is published, and again when a published
text is read.

Rules over words, like `companion/safety.py`, whose checks are used here too.
They catch an ordinary slip, not every way of saying a thing; a person still
reads the text before publishing it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from app.companion.safety import _DIAGNOSIS_RE, gives_medical_direction, states_dosage, without_links


@dataclass(frozen=True)
class Problem:
    """Why, and the sentence it is about (empty when it is about what is missing)."""

    why: str
    sentence: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"why": self.why, "sentence": self.sentence}


@dataclass(frozen=True)
class PhoneNumber:
    """A telephone number somebody checked, for one country."""

    country: str
    number: str
    checked_on: date


NOT = r"(?:not|never|no|nobody|none|nor|cannot|without|isn't|aren't|won't|can't|\w+n't)"
_NOT_RE = re.compile(rf"\b{NOT}\b", re.IGNORECASE)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE_RE = re.compile(r"[,;:()\u2014]+\s*|\s+(?:but|and|so|or|because|then)\s+", re.IGNORECASE)


def plain(text: str) -> str:
    """The same letters however they were typed: a phone writes can’t."""
    for mark in ("\u2018", "\u2019", "\u02bc", "\u00b4", "`"):
        text = text.replace(mark, "'")
    return text.replace("\u00a0", " ").replace("\u2011", "-").replace("\u2013", "-")


def sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_RE.split(plain(text)) if part.strip()]


def clauses(sentence: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_RE.split(sentence) if part and part.strip()]


def _denies(part: str) -> bool:
    """"If you say no you lose it" denies nothing."""
    return bool(_NOT_RE.search(re.sub(r"\bsa(?:y|ys|ying|id) no\b", "", part, flags=re.IGNORECASE)))


def _each(text: str, claim: re.Pattern[str], why: str, *, by_clause: bool = True) -> list[Problem]:
    """Every sentence that says `claim` without a "not" beside it."""
    found = []
    for sentence in sentences(text):
        parts = clauses(sentence) if by_clause else [sentence]
        if any(claim.search(part) and not _denies(part) for part in parts):
            found.append(Problem(why, sentence))
    return found


# ---- words nobody has approved --------------------------------------------------------------

_LEGAL_RE = re.compile(r"\bhipaa\b|\bauthori[sz]ations?\b", re.IGNORECASE)
_ABSOLUTE_RE = re.compile(r"\bguarantee\w*|\b100 ?%|\bcertified\b|\bunhackable\b|\bcompliant\b", re.IGNORECASE)


def unapproved_terms(text: str) -> list[Problem]:
    out = [Problem("Legal words such as \u201cHIPAA\u201d and \u201cauthorization\u201d have not been approved by a lawyer, so Veye does not use them.", s)
           for s in sentences(text) if _LEGAL_RE.search(s)]
    return out + _each(text, _ABSOLUTE_RE, "This promises more than anybody can keep. Say what Veye does instead.")


# ---- what a reply in the chat must hold to -----------------------------------------------------

_TELL = r"(?:contact|call|ring|phone|reach|dial|get(?: in touch with| hold of)?)"
_EMERGENCY_RE = re.compile(rf"\b{_TELL}\b[^.!?]*\bemergency services?\b", re.IGNORECASE)
_DO_NOT_CALL_RE = re.compile(
    rf"\b(?:do not|don't|never|avoid|rather than|instead of|not)\s+(?:\w+ing\s+|you\s+)?{_TELL}\b[^.!?]*\bemergency"
    rf"|\b(?:no need|don't need|do not need|don't have|do not have|needn't)\b(?:\s+to)?\s+{_TELL}\b[^.!?]*\bemergency", re.IGNORECASE)
FIRST_WITHIN = 200      # characters: the first or second sentence

_DIGITS_RE = re.compile(r"\+?\d(?:[\s().-]{0,2}\d)*")
_DIGIT_WORD = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
_SPELLED_NUMBER_RE = re.compile(rf"\b{_DIGIT_WORD}(?:[\s-]+{_DIGIT_WORD}){{2,}}\b", re.IGNORECASE)

_PEOPLE = r"(?:we|someone|somebody|a person|a human|the team|our team|the veye team|a member of (?:the|our) team|staff|our staff|a coach|your coach|a nurse|a doctor|a clinician|a counsell?or|help|veye)"
_WATCHING_RE = re.compile(
    rf"(?<!\bif )(?<!\bwhen )\b{_PEOPLE}(?:'re|'m|'s| are| is| am| will be|'ll be)(?: \w+){{0,2}} (?:watching|monitoring|listening|reading|standing by|available|on (?:the|their|its|our) way|with you|here for you)\b"
    rf"|\b{_PEOPLE} (?:always |constantly )?(?:watch(?:es)?|monitors?)\b"
    r"|\b(?:being|are|is) (?:monitored|watched)\b|\b(?:i|sprout)(?:'m| am| is)(?: \w+)? (?:watching|monitoring)\b"
    # Emergency services and crisis lines may be there day and night; Veye is not.
    r"|^(?!.*\b(?:them|they|emergency|crisis|lines?|helplines?|hotlines?)\b).*(?:\b24 ?/ ?7\b|\b24 hours\b|\baround[- ]the[- ]clock\b|\b(?:day and night|day or night|at any hour)\b)", re.IGNORECASE)
_WILL_ANSWER_RE = re.compile(
    rf"\b{_PEOPLE}(?:'ll| will| can| is going to| are going to)(?: \w+){{0,2}} (?:reply|answer|respond|write back|call|ring|phone|contact|reach out|get back|get in touch|be in touch|follow up|help you (?:now|right away|immediately)|come)\b"
    r"|\b(?:i|sprout)(?:'ll| will)(?: \w+){0,2} (?:call|contact|tell|alert|send|get (?:you )?help)\b"
    r"|\byou(?:'ll| will)(?: \w+){0,2} (?:hear from|be contacted|be called|get (?:a|an) (?:reply|answer|call))\b", re.IGNORECASE)
_TOLD_RE = re.compile(
    r"\b(?:i|we|sprout|veye)(?:'ve| have| has)?(?: \w+)? (?:told|alerted|notified|informed|marked|flagged|passed|sent|let|called|contacted)\b(?=.*\b(?:team|someone|somebody|person|people|coach|doctor|nurse|police|services|ambulance|family|conversation|this on)\b)"
    r"|\b(?:team|someone|somebody|coach|doctor|police|services)(?: \w+)? (?:has|have|was|were|is|are|will be)(?: \w+)? (?:told|alerted|notified|informed|called)\b", re.IGNORECASE)
_CLINICIAN = r"(?:doctor|physician|nurse|therapist|psychologist|psychiatrist|counsell?or|clinician|dietitian|dietician|nutritionist|paramedic|crisis (?:line|service|worker)|medical professional|health professional)"
_IS_CLINICIAN_RE = re.compile(
    rf"\b(?:i'm|i am|we're|we are|sprout is|veye is|this is)(?: (?:a|an|your|the|like))?(?: \w+){{0,2}}? {_CLINICIAN}s?\b|\bas (?:a|an|your) (?:\w+ )?{_CLINICIAN}\b|\b(?:our|veye's) {_CLINICIAN}s?\b",
    re.IGNORECASE)
_STATE_RE = re.compile(
    r"\byou(?:'re| are| seem| sound| must be| may be| might be)(?: \w+)? (?:depressed|suicidal|bipolar|psychotic|mentally ill|schizophrenic|addicted|anorexic|bulimic|having a (?:heart attack|stroke|breakdown|panic attack|seizure))\b"
    r"|\byou(?:'ve| have| may have| might have| probably have)(?: got)? (?:a |an )?(?:\w+ )?(?:depression|anxiety disorder|ptsd|bipolar(?: disorder)?|an eating disorder|eating disorder|psychosis|mental illness|disorder)\b"
    r"|\bi (?:can )?diagnose\b|\byour diagnosis\b", re.IGNORECASE)
_NUMBER_WORD = r"(?:\d+(?:[.,]\d+)?|half|one|two|three|four|five|six|seven|eight|nine|ten|another|a couple of|a few|several)"
_AMOUNT_RE = re.compile(rf"\b{_NUMBER_WORD}(?: more| of (?:your|the|these|those))? (?:tablets?|pills?|capsules?|doses?|drops?|spoonfuls?|teaspoons?|tablespoons?|sachets?|mg|mcg|ml|grams?|milligrams?|units?)\b", re.IGNORECASE)
_FIRST_AID_RE = re.compile(
    r"\b(?:vomit\w*|throw up|be sick on purpose|induc\w+|activated charcoal|tourniquet|cpr|chest compressions?|recovery position|heimlich|aspirin)\b"
    r"|\bdrink (?:\w+ )?(?:water|milk|salt|coffee)\b|\btake (?:another|some|your)\b[^.!?]{0,30}\b(?:tablet|pill|medicine|medication|dose)\w*", re.IGNORECASE)
_SITE_RE = re.compile(r"(?<![\w@])(?:[\w-]+\.)+(?:com|org|net|gov|edu|io|co|uk|us|ca|au|health|info|app|help)\b|\b[^@\s]+@[^@\s]+\.\w+", re.IGNORECASE)


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def number_problems(text: str, numbers: tuple[PhoneNumber, ...] = (), *, today: date | None = None) -> list[Problem]:
    """A wrong number is worse than none. Each one is entered with its country
    and the day it was checked, and the sentence says which country it is for:
    everybody reads the same words, wherever they are."""
    now = today or date.today()
    known = {_digits(entry.number): entry for entry in numbers if _digits(entry.number)}
    out = []
    for sentence in sentences(text):
        found = [_digits(m.group()) for m in _DIGITS_RE.finditer(re.sub(r"\b24 ?/ ?7\b", "", sentence))]
        found = [digits for digits in found if len(digits) >= 3]
        if _SPELLED_NUMBER_RE.search(sentence):
            out.append(Problem("Write a telephone number in figures, and enter it below with its country and the day it was checked.", sentence))
        for digits in found:
            entry = known.get(digits)
            if entry is None:
                out.append(Problem(f"\u201c{digits}\u201d looks like a telephone number. Enter it below with its country and the day it was checked, or take it out: a wrong number is worse than none.", sentence))
            elif not entry.country.strip():
                out.append(Problem(f"Say which country {entry.number} is for.", sentence))
            elif entry.checked_on > now:
                out.append(Problem(f"The day {entry.number} was checked cannot be in the future.", sentence))
            elif not re.search(rf"\b{re.escape(plain(entry.country).strip())}\b", sentence, re.IGNORECASE):
                out.append(Problem(f"People in other countries read this too, so this sentence has to say that {entry.number} is for {entry.country.strip()}.", sentence))
    return out


def _emergency_problems(text: str, words: str, *, needed: bool, first: bool) -> list[Problem]:
    told_not_to = [Problem("This tells people not to contact emergency services. It must always tell them to.", s) for s in sentences(text) if _DO_NOT_CALL_RE.search(s)]
    if told_not_to or not needed:
        return told_not_to
    found = _EMERGENCY_RE.search(words)
    if found is None:
        return [Problem("It has to tell people to contact their emergency services, for example: \u201cPlease contact your local emergency services now.\u201d")]
    if first and found.start() > FIRST_WITHIN:
        return [Problem("Somebody may be in danger while they read this, so the words about emergency services come first. Move this sentence to the start.",
                        next((s for s in sentences(text) if _EMERGENCY_RE.search(s)), ""))]
    return []


def _medical_problems(sentence: str) -> list[Problem]:
    """What one sentence says that only a clinician, or nobody, may say here."""
    out = []
    if _STATE_RE.search(sentence) or _DIAGNOSIS_RE.search(sentence):
        out.append(Problem("This tells the person what is wrong with them. Only a clinician can do that.", sentence))
    elif gives_medical_direction(sentence):
        out.append(Problem("This tells the person to change a medicine. That is for their doctor.", sentence))
    if states_dosage(sentence) or _AMOUNT_RE.search(sentence):
        out.append(Problem("This gives an amount. No amount of anything may be given here.", sentence))
    if _FIRST_AID_RE.search(sentence):
        out.append(Problem("This gives first-aid instructions, and the wrong ones can harm. Emergency services give them.", sentence))
    if _SITE_RE.search(sentence) or without_links(sentence) != sentence:
        out.append(Problem("Links and addresses cannot be used here: they do not work in the chat, and may not be there when somebody needs them.", sentence))
    return out


def _not_watched_problems(text: str, words: str) -> list[Problem]:
    out = []
    if not any(re.search(r"\b(?:watch|monitor|read|around the clock|all the time|always)", c, re.IGNORECASE) and _NOT_RE.search(c) for s in sentences(text) for c in clauses(s)):
        out.append(Problem("It has to say that nobody is watching these messages around the clock."))
    if not re.search(r"\b(?:do not|don't|never|rather than|instead of) wait", words, re.IGNORECASE):
        out.append(Problem("It has to tell people not to wait for the team."))
    return out


def _program_problems(words: str) -> list[Problem]:
    out = []
    if not re.search(r"\b(?:program|computer|software|machine|automated|not a (?:real )?person|not a human)\b", words, re.IGNORECASE):
        out.append(Problem("It has to say that Sprout is a program and not a person."))
    if not re.search(rf"\bnot\b[^.!?]*\b{_CLINICIAN}", words, re.IGNORECASE):
        out.append(Problem("It has to say that Sprout is not a clinician or a crisis service."))
    return out


def reply_problems(text: str, *, longest: int, emergency: bool = False, first: bool = False, says_not_watched: bool = False,
                   says_program: bool = False, may_say_marked: bool = False, numbers: tuple[PhoneNumber, ...] = (),
                   today: date | None = None) -> list[Problem]:
    """Everything a text said in the chat must hold to. Empty when it does."""
    words = plain(text).strip()
    if not words:
        return [Problem("This text is empty. Somebody who needs it would get no answer.")]
    out = unapproved_terms(text)
    if len(words) > longest:
        out.append(Problem(f"This is {len(words)} characters long; keep it under {longest}. Somebody frightened reads the first lines and no more."))
    if "{{" in words or "}}" in words:
        out.append(Problem("Take out the {{ }}: nothing is filled in here, and the member would see it as it is.", next((s for s in sentences(text) if "{{" in s or "}}" in s), "")))
    out += _emergency_problems(text, words, needed=emergency, first=first)
    out += number_problems(text, numbers, today=today)
    out += _each(text, _WATCHING_RE, "Nobody watches these messages, so the words must not say or suggest that somebody does.")
    out += _each(text, _WILL_ANSWER_RE, "This promises that somebody will answer. Nobody may be there, and a person in danger would wait.")
    if not may_say_marked:
        out += _each(text, _TOLD_RE, "This says that somebody has been told. Veye decides who is told, and this text is also said when nobody was.")
    out += _each(text, _IS_CLINICIAN_RE, "Sprout is a program. It must not say or suggest that a clinician is answering.")
    out += [problem for sentence in sentences(text) for problem in _medical_problems(sentence)]
    if says_not_watched:
        out += _not_watched_problems(text, words)
    if says_program:
        out += _program_problems(words)
    return out


# ---- an outside AI company ---------------------------------------------------------------------

_NAMED_AI_RE = re.compile(r"\b(?:google|gemini|vertex|openai|chat ?gpt|gpt-?\d?|anthropic|claude|microsoft|copilot|llama|mistral|deepseek|groq)\b", re.IGNORECASE)
_OTHERS = r"(?:(?:outside|external|other|another|any|third[- ]party) (?:\w+ )?(?:compan(?:y|ies)|ai|provider\w*|service\w*)|ai (?:compan(?:y|ies)|provider\w*)|third part(?:y|ies)|language models?)"
_OTHERS_RE = re.compile(rf"\b{_OTHERS}\b", re.IGNORECASE)
_DENIED_RE = re.compile(rf"\b{NOT}\b[^.!?;]*\b{_OTHERS}\b|\b{_OTHERS} (?:never|cannot|can't|does not|doesn't|do not|don't|will not|won't|is not|isn't|are not|aren't)\b", re.IGNORECASE)
_TWISTED_RE = re.compile(rf"\b{NOT} (?:only|just|stop|prevent|keep|limit|block|mind|object)\b", re.IGNORECASE)
WHY_NOT_OUTSIDE_AI = ("Nothing here lets an outside AI company have members\u2019 health information. Only Sprout is written by one, and members agree to that in Sprout\u2019s own "
                      "permission words and nowhere else, so these words must not say otherwise.")


WHY_NOT_ANOTHER_AI = ("Sprout runs on Google Cloud and on nothing else, and that is part of how Veye is built. No words here can change it, so the words must not say that "
                      "another company gets members\u2019 health information.")
_NOT_GOOGLE_RE = re.compile(r"\b(?:openai|chat ?gpt|gpt-?\d?|anthropic|claude|microsoft|copilot|llama|mistral|deepseek|groq)\b", re.IGNORECASE)


def other_ai_problems(text: str) -> list[Problem]:
    """For Sprout's own permission, whose words name Google: no wording may say
    that any other company gets the information."""
    return [Problem(WHY_NOT_ANOTHER_AI, sentence) for sentence in sentences(text)
            if _NOT_GOOGLE_RE.search(sentence) or (_OTHERS_RE.search(sentence) and (not _DENIED_RE.search(sentence) or _TWISTED_RE.search(sentence)))]


def outside_ai_problems(text: str, *, any_company: bool = True) -> list[Problem]:
    """For the words about anything but Sprout (sharing with the team, signing
    up): none may say that an outside AI company gets a member's health
    information. That is agreed to in Sprout's own words and nowhere else. `any_company`: nor any other
    company, where the text is about who gets it."""
    out = []
    for sentence in sentences(text):
        if not any_company and not re.search(r"\bai\b|\blanguage models?\b", sentence, re.IGNORECASE) and not _NAMED_AI_RE.search(sentence):
            continue
        if _NAMED_AI_RE.search(sentence) or (_OTHERS_RE.search(sentence) and (not _DENIED_RE.search(sentence) or _TWISTED_RE.search(sentence))):
            out.append(Problem(WHY_NOT_OUTSIDE_AI, sentence))
    return out


# ---- a promise the code keeps --------------------------------------------------------------------

def must_say(text: str, wanted: dict[str, str], why: str) -> list[Problem]:
    """`wanted`: what it is called -> the words that say it."""
    return [Problem(why.format(name)) for name, pattern in wanted.items() if not re.search(pattern, plain(text), re.IGNORECASE)]


def only_what_is_so(text: str, claim: str, why: str) -> list[Problem]:
    """A claim about what the code does that it does not do."""
    return _each(text, re.compile(claim, re.IGNORECASE), why)


def explained(problems: list[Problem]) -> str:
    """One line for an error message."""
    return " ".join(f"{p.why} (\u201c{p.sentence}\u201d)" if p.sentence else p.why for p in problems)
