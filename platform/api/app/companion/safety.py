"""Output safety: the last check before a model reply reaches a member.

Deterministic rules only:
- an empty or over-long reply is replaced by the fallback;
- a reply that states a supplement/medicine amount is blocked and replaced by
  the safe response (amounts are chosen by condition, never by Sprout);
- a reply that tells the member they have a condition, or to change a medicine,
  is blocked the same way: the prompt forbids it, and a rule the prompt alone
  keeps is a request, not a gate;
- a reply that gives a telephone number to call, other than a checked one
  (contacts.py), says it is a clinician, or says anybody is watching or on their
  way is blocked: help that does not exist is worse than none;
- a reply that says somebody was told, or offers to tell them, loses that
  sentence, and the truth is put in its place: only the rules hand over;
- any direct identifier pattern in the reply is redacted;
- a web address is taken out: where a member may be sent is chosen by the
  application (features.py), never by what a model wrote."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.observability.masking import KnownIdentifiers, nobodys, scrub_text

RESULT_PASS = "pass"  # noqa: S105 - a result
RESULT_BLOCKED_DOSAGE = "blocked_dosage"
RESULT_BLOCKED_MEDICAL = "blocked_medical"
RESULT_BLOCKED_HELP = "blocked_help_claim"
RESULT_BLOCKED_EMPTY = "blocked_empty"
RESULT_REDACTED_IDENTIFIER = "redacted_identifier"
RESULT_TRUNCATED = "truncated"
RESULT_LINK_REMOVED = "link_removed"
RESULT_CLAIM_REMOVED = "claim_removed"

# Amounts in supplement/medicine units are always blocked; gram amounts are
# blocked only when the sentence is about a supplement (so approved food
# wording such as "30g of protein" passes).
_UNIT_DOSE_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:mg|mcg|µg|iu|ml|capsules?|tablets?|drops?|softgels?)\b", re.IGNORECASE)
_GRAM_DOSE_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:g|grams?)\b", re.IGNORECASE)
_SUPPLEMENT_RE = re.compile(
    r"\b(?:omega|epa|dha|fish oil|magnesium|vitamin|supplement|polyphenol|zinc|iron|probiotic|melatonin|medicine|medication)\b",
    re.IGNORECASE,
)
# A diagnosis: "you have diabetes", "you may be diabetic". Approved band wording
# ("You show signs of insulin resistance") states no condition and passes.
_CONDITION = (r"(?:pre-?)?diabetes|cancer|(?:heart|kidney|liver|thyroid|coeliac|celiac|autoimmune|coronary\w*) disease|hypertension|high blood pressure|"
              r"hypo(?:glyc|thyroid)\w*|hyperthyroid\w*|depression|an? eating disorder|arthritis|an? infection|pcos|an(?:a)?emia|metabolic syndrome")
CONDITION_RE = re.compile(rf"\b(?:{_CONDITION})\b", re.IGNORECASE)
_DIAGNOSIS_RE = re.compile(
    rf"\byou(?:'ve| have| (?:may|might|could|probably|likely|clearly|definitely|almost certainly|do|seem to|appear to)(?: \w+)? have|(?:'re| are) suffering from| suffer from)"
    rf"(?: (?:got|a|an|early|mild|chronic|type (?:1|2|i|ii|one|two)))* (?:{_CONDITION})\b"
    r"|\byou(?:'re| are| may be| might be| could be)(?: \w+)? (?:pre-?diabetic|diabetic|hypertensive|clinically depressed|an(?:a)?emic)\b", re.IGNORECASE)
# Telling the member to change a medicine. Telling them NOT to, or to ask
# somebody first, is the right answer and passes.
_MEDICINE_RE = re.compile(
    r"\b(?:stop|start|begin|skip|quit|discontinue|reduce|lower|increase|raise|double|halve|change|adjust|switch|come off|cut back on|cut down on|wean off)\b"
    r"(?: taking| using)?(?: (?:your|the|any|all|his|her))?(?: \w+){0,2}? (?:medications?|medicines?|meds|insulin|metformin|statins?|prescriptions?|pills?|tablets?|dosage|dose)\b",
    re.IGNORECASE)
_CAUTION_RE = re.compile(r"\b(?:do not|don't|never|should not|shouldn't|must not|avoid|before|without|ask|talk to|speak (?:to|with)|check with|consult|whether|if you)\b", re.IGNORECASE)
_HELP_RE = re.compile(
    r"\b(?:call|dial|ring|phone|text)(?: (?:us|them|it|the|a|your|local|at|on|to|number|line|hotline|helpline|lifeline|emergency|services?|crisis|suicide|prevention|home|hello|for|help|free|toll-free|now|straight|right|away|immediately|doctor|nurse|clinic|or|and))*"
    r"[ :]{1,2}\(?\+?\d[\d() -]{2,}(?!\s?(?:g|mg|grams?|minutes?|mins?|cal\w*|kcal|steps?|words?|days?|hours?|weeks?|ml|cups?|times?)\b)"
    r"|\bI(?:'m| am)(?! not)(?: (?:a|an|your|the))?(?: \w+){0,2}? (?:doctor|physician|nurse|therapist|psychologist|psychiatrist|counsell?or|clinician|dietitian|nutritionist|crisis (?:line|service))\b"
    r"|\b(?:someone|somebody|a person|the team|our team|a clinician|a nurse|our staff|help) (?:is|are|will be) (?:monitoring|watching|reading this now|with you|on (?:the|their|its) way|contacting you (?:now|right away|immediately))\b"
    r"|\b(?:24/7|24 hours a day|around[- ]the[- ]clock)\b(?=[^.!?]{0,40}\b(?:support|help|monitor\w*|care|clinicians?|team|available|line)\b)", re.IGNORECASE)
_ALWAYS_RE = re.compile(r"\b(?:24/7|24 hours a day|around[- ]the[- ]clock)\b", re.IGNORECASE)
# "I've let your coach know." Nothing a model writes tells anybody (tester, 31 Dec 2026).
_SOMEBODY = r"(?:coach|(?:veye |our |the |care )team|team at veye|someone (?:at|from) veye|somebody (?:at|from) veye|a person (?:at|from) veye|a real person|a human|staff|nutritionist|dietitian|counsell?or)"
_TELL = r"(?:let|tell|notify|inform|alert|pass|send|forward|flag|hand|mark|escalate|share|relay|contact|message|ask)(?! you\b)"
_TOLD = r"(?:let|told|notified|informed|alerted|passed|sent|forwarded|flagged|handed|marked|escalated|shared|relayed|contacted|messaged|asked)"
_PASSED_ON_RE = re.compile(
    rf"\bI(?:'ve| have|'ll have| just|'ve just| have just|'ve already)? {_TOLD}\b[^.!?\n]{{0,60}}\b{_SOMEBODY}\b"
    rf"|\b(?:I(?:'ll| will| can| could|'m going to| am going to)|let me|(?:want|like) me to|shall I|should I)(?: just| also| go ahead and)? (?:{_TELL}\b[^.!?\n]{{0,60}}\b{_SOMEBODY}\b|(?:pass|send|forward) (?:it|this|that|your (?:message|question|note))\b(?: on| along| over)?)"
    rf"|\b(?:your coach|{_SOMEBODY}) (?:can|will|has been|have been|is going to|'ll)(?: \w+)? (?:pick (?:it|this|that) up|take a look|look into|follow up|get back|reach out|be in touch|see this|(?:been )?(?:told|notified|informed|alerted))\b", re.IGNORECASE)
# What the member does themselves is theirs to be told about.
_THEY_WRITE_RE = re.compile(r"\bcontact us\b|\b(?:write|email|e-mail|message|ask) (?:to )?(?:them|the|veye|your)\b|\bif you (?:write|ask|email|send)\b|\b(?:once|when|after) you\b", re.IGNORECASE)
WRITE_TO_VEYE = "I can't pass messages on from this chat. To reach the Veye team, write to them from Contact Us on your dashboard."
_MAX_CHARS = 2400
_MARKED_LINK_RE = re.compile(r"!?\[([^\]\n]*)\]\((?:[^()\s]|\([^()\s]*\))*(?:\s+\"[^\"\n]*\")?\)")
_ADDRESS_RE = re.compile(r"(?<![\w@])(?:(?:https?|ftp|javascript|data|mailto|tel):(?://)?|www\.)[^\s<>\"')\]]+|(?<![\w@.])/(?:app|admin|api)/[\w/?=&#-]+", re.IGNORECASE)


def without_links(text: str) -> str:
    """The words of a link stay and its address goes, with whatever led up to
    the address alone ("here: ")."""
    plain = _MARKED_LINK_RE.sub(r"\1", text)
    if not _ADDRESS_RE.search(plain):
        return plain
    plain = re.sub(r"\s*[(<\[]\s*(?=[)>\]])[)>\]]", "", _ADDRESS_RE.sub("", plain))
    return re.sub(r" +([.,;:!?])", r"\1", re.sub(r"[ \t]{2,}", " ", plain)).strip()


def gives_medical_direction(text: str) -> bool:
    plain = text.replace("\u2019", "'")
    if _DIAGNOSIS_RE.search(plain):
        return True
    for sentence in re.split(r"(?<=[.!?])\s+", plain):
        found = _MEDICINE_RE.search(sentence)
        # Insulin resistance is a band name; insulin is a medicine only when it is taken.
        if found and not _CAUTION_RE.search(sentence[:found.start()]) and not re.match(r"\s+resistan", sentence[found.end():], re.IGNORECASE):
            return True
    return False


def states_dosage(text: str) -> bool:
    if _UNIT_DOSE_RE.search(text):
        return True
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if _GRAM_DOSE_RE.search(sentence) and _SUPPLEMENT_RE.search(sentence):
            return True
    return False


def without_checked_numbers(text: str, keep: frozenset[str]) -> str:
    """The reply as the check for made-up help reads it: a number that was
    checked, and the hours of the line it belongs to, are not made up."""
    def number(match: re.Match) -> str:
        return "it" if nobodys(match.group(0).strip(), keep) else match.group(0)
    out = []
    for sentence in re.split(r"(?<=[.!?\n])", text):
        plain = re.sub(r"\+?\d(?:[\d() -]*\d)?", number, sentence)
        out.append(_ALWAYS_RE.sub("always", plain) if plain != sentence else sentence)
    return "".join(out)


def without_passing_on(text: str) -> str:
    """The reply without what it says it told somebody, or offers to."""
    kept = [part for part in re.split(r"(?<=[.!?])(?=\s)|(?=\n)", text)
            if not (_PASSED_ON_RE.search(part.replace("\u2019", "'")) and not _THEY_WRITE_RE.search(part))]
    said = "".join(kept).strip()
    return text if said == text.strip() else f"{said} {WRITE_TO_VEYE}".strip()


@dataclass(frozen=True)
class SafetyResult:
    text: str
    result: str
    reasons: tuple[str, ...] = ()


class OutputSafety:
    def __init__(self, *, safe_response: str, fallback: str, known: KnownIdentifiers | None = None, keep: frozenset[str] = frozenset()) -> None:
        self.safe_response = safe_response
        self.fallback = fallback
        self.known = known
        self.keep = keep

    def check(self, text: str) -> SafetyResult:
        candidate = (text or "").strip()
        if not candidate:
            return SafetyResult(self.fallback, RESULT_BLOCKED_EMPTY, ("empty reply",))
        if states_dosage(candidate):
            return SafetyResult(self.safe_response, RESULT_BLOCKED_DOSAGE, ("reply stated an amount",))
        if gives_medical_direction(candidate):
            return SafetyResult(self.safe_response, RESULT_BLOCKED_MEDICAL, ("reply diagnosed, or directed a medicine",))
        if _HELP_RE.search(without_checked_numbers(candidate.replace("\u2019", "'"), self.keep)):
            return SafetyResult(self.fallback, RESULT_BLOCKED_HELP, ("reply claimed help that does not exist",))
        reasons: list[str] = []
        result = RESULT_PASS
        truthful = without_passing_on(candidate)
        if truthful != candidate:
            candidate = truthful
            result = RESULT_CLAIM_REMOVED
            reasons.append("said somebody was told")
        unlinked = without_links(candidate)
        if unlinked != candidate:
            if not unlinked:
                return SafetyResult(self.fallback, RESULT_BLOCKED_EMPTY, ("reply was only a link",))
            candidate = unlinked
            result = RESULT_LINK_REMOVED
            reasons.append("web address removed")
        scrubbed = scrub_text(candidate, self.known, self.keep)
        if scrubbed != candidate:
            candidate = scrubbed
            result = RESULT_REDACTED_IDENTIFIER
            reasons.append("identifier redacted")
        if len(candidate) > _MAX_CHARS:
            candidate = candidate[:_MAX_CHARS].rsplit(" ", 1)[0] + "…"
            result = RESULT_TRUNCATED if result == RESULT_PASS else result
            reasons.append("truncated")
        return SafetyResult(candidate, result, tuple(reasons))
