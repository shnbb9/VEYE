"""Sprout's feedback on one day of the Food Diary ("Give me feedback").

The button counted the meals and said nothing about the food (tester, 31 Dec
2026; owner: Sprout has it all, so it should say what they ate and how to do
better). This is the same Sprout as the chat: the same approved knowledge, food
list, member context and permission, the same privacy filter and output checks.
It is not a conversation: nothing is asked back and nothing of it is kept.

Where Sprout may not or cannot answer, the day's short count is shown (food/
estimate.py) with the reason, never a guess. What the member wrote in the day is
read for worry first, like any message: then the fixed words are shown and no
model is asked. They do not say that anybody was told, because nobody is.

What comes back from day to day is counted here (`comes_back`), and a sentence
that says how often something was eaten and does not have it from that count is
taken out: asked to find the habit itself, a model said "on two of these days"
of something eaten once. The names of the three lines are the application's."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from app.auth.principal import CurrentPrincipal
from app.companion import contacts, foods, records
from app.companion.distress import MEDICAL, RANK, SELF_HARM, Assessment, assess, normalise
from app.companion.personalization import MEMBER_FIRST_NAME_TOKEN, substitute, without_marks
from app.companion.policy import FOOD, PolicyEngine
from app.companion.privacy import OutboundPrivacyFilter, PrivacyViolation, known_identifiers_for
from app.companion.prompt import PromptBuilder
from app.companion.providers.llm import classify_for
from app.companion.safety import OutputSafety
from app.companion.service import CompanionService
from app.core.rate_limit import RateLimiter
from app.food_choices import review
from app.knowledge.service import SEARCH_FAILED
from app.sprout_permission.service import SproutPermissionService
from app.usage import limits, meter

log = logging.getLogger("veye.companion.day")

# Why Sprout did not write it. The words for each are the screen's.
OFF, UNVERIFIED, OLDER, LATER, UNAVAILABLE = "off", "unverified", "older", "later", "unavailable"
SPROUT, SAFETY, COUNT = "sprout", "safety", "count"
ASKED = "Give me feedback on what I ate this day. Write it in the language I wrote my meals in."

SCHEMA = {
    "type": "object",
    "properties": {
        "worry": {"type": "string", "enum": ["none", "not safe", "medical help"],
                  "description": "Whether anything they wrote, in any language, says that they may hurt themselves or want to die (not safe), or that a body needs help now (medical help). Almost always none."},
        "overall": {"type": "string", "description": "One or two sentences on how the day's food looks as a whole."},
        "went_well": {"type": "string", "description": "A food or a meal of that day that is a good choice, and why. One or two sentences."},
        "change": {"type": "string", "description": "The food or drink of that day that would help most to swap or add to, and the real swap for that very meal. One or two sentences."},
        "habit": {"type": "string", "description": "What comes back, as Veye counted it, and one small thing to do about it at a named meal tomorrow. One or two sentences."},
    },
    "required": ["worry", "overall", "went_well", "change", "habit"],
}
NAMES = (("went_well", "What went well"), ("change", "Worth a change"), ("habit", "A habit to build"))
RULE = (
    "- They pressed \"Give me feedback\" in their Food Diary. THE DAY THEY ASK ABOUT is what they logged for it: speak about those meals and foods in the words they logged them in, never as a kind or a cut they did not write (\"chicken salad\" is not \"chicken breast\"), and answer with the JSON that was asked for. This is not a chat: no greeting, no question, no offer to do more, no stars and no lists.\n"
    "- `change`: the swap comes out of the 'Good choices' lines and is in the kind of cooking they eat. If nothing needs changing, say so and suggest something to vary.\n"
    "- `habit`: the line \"comes back\" under THE DAY THEY ASK ABOUT is what Veye counted. Name what comes back with that count, in the very figures given, and one small thing to do about it. When it says nothing comes back, do not mention that: just give one small thing about the food of this day, and nothing of how often. Never count anything yourself. It is always about food or drink and something to do: never only to notice, to keep noting or to be mindful.\n"
    "- If MEMBER CONTEXT has a health_number or another result, one of the fields says in half a sentence why that choice matters for them with it, naming the result (\"with your Health Number showing an insulin resistance pattern, fewer sweet drinks is the change that counts most\"). Never that a food causes, lowers or cures anything.\n"
    "- If nothing was a good choice, find what was good about it anyway, and stay kind. Never the word \"heavy\", and nothing about being rated, a list or a label.\n"
    "- They may not have logged everything: never say that they skipped a meal or ate too little or too much, and nothing of weight or calories. At most 120 words in all."
)
# Said only to somebody who was: told of it, a model said it to everybody.
HARSH_RULE = ("- They were harsh about themselves in what they wrote. `overall` is only kind, about them and not about food: one meal says nothing about who they are. The food they were harsh about is not the one to change, and not the habit; do not name it.")
_HARSH = re.compile(r"\b(?:disgust\w*|disgrace|pathetic|gross|ugly|fat|worthless|useless|stupid|failure|failed|fail|hate (?:myself|my body|me)|asham\w+|shame|guilty|guilt|no (?:self[- ]?control|willpower)|weak|pig|horrible|terrible person|bad person)\b", re.IGNORECASE)
_THEMSELVES = re.compile(r"\b(?:i|i'm|im|i am|me|my|myself|so)\b", re.IGNORECASE)
# Words of a meal that are no food by themselves.
_NO_FOOD = frozenset("""with and the some from for one two three half small large big little bit glass cup bowl plate slice slices piece pieces white brown whole plain fresh fried
grilled baked roasted boiled steamed cooked cold hot warm raw homemade leftover leftovers dinner lunch breakfast snack meal had ate eaten then also very just like more less
side top green red black con sin una uno unos unas los las del por para muy mas avec sans une des les""".split())
_FIRST = re.compile(r"sugar|cola|coke|pepsi|soda|sweet|juice|cake|cookie|biscuit|donut|doughnut|dona|chocolate|cand|ice|pastr|bread|toast|bun|roti|naan|paratha|chip|crisp|fries|pizza|burger|noodle|pasta|rice|beer|wine|azucar|pan")
_NUMBERS = {word: at for at, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split())}
_HOW_OFTEN = re.compile(r"\b(?:turn(?:s|ed|ing)? up|show(?:s|ed|ing)? up|com(?:es|ing) back|appear(?:s|ed|ing)? (?:on|in|most|often|frequently|regularly|several|a lot)|most (?:days|mornings|evenings|nights)|(?:you|your \w+)(?: \w+)? (?:often|frequently|regularly|usually|always|repeatedly|every (?:day|morning|evening|night))|"
                        r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|several|many|few|both|all) (?:of (?:these|the|those|your|\d+) )?(?:\w+ )?(?:days|mornings|evenings|times))\b", re.IGNORECASE)
_ON_DAYS = re.compile(r"\b(\d+|" + "|".join(_NUMBERS) + r")(?= (?:of (?:these|the|those|your|\d+) )?(?:\w+ )?(?:days|mornings|evenings|times)\b)", re.IGNORECASE)
MOST_BACK = 3


@dataclass(frozen=True)
class DayFeedback:
    source: str                 # SPROUT, SAFETY, or COUNT when the short count stands in
    text: str = ""
    reason: str | None = None   # with COUNT


def _count(reason: str) -> DayFeedback:
    return DayFeedback(COUNT, reason=reason)


def worry_in(meals: list[Any]) -> Assessment | None:
    """The most worrying thing they wrote in this day, if somebody may not be safe."""
    read = [assess(words) for meal in meals for words in (meal.description, meal.notes) if words]
    worst = max(read, key=lambda one: RANK[one.level], default=None)
    return worst if worst is not None and worst.urgent else None


def _was_harsh(meals: list[Any]) -> bool:
    return any(_HARSH.search(part) and _THEMSELVES.search(part) for meal in meals for words in (meal.description, meal.notes) if words for part in re.split(r"[.!?;,\n]", words))


def comes_back(eaten: list[tuple[date, str]]) -> tuple[list[tuple[str, int]], int]:
    """The foods and drinks logged on two days or more, with on how many, sweet
    and refined ones first; and how many days have anything logged."""
    on: dict[str, set[date]] = {}
    for day, words in eaten:
        for word in re.findall(r"[^\W\d_]{3,}", normalise(words)):
            one = word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word
            if word not in _NO_FOOD and one not in _NO_FOOD:
                on.setdefault(one, set()).add(day)
    back = sorted(((word, len(days)) for word, days in on.items() if len(days) > 1), key=lambda one: (not _FIRST.search(one[0]), -one[1], one[0]))
    return back[:MOST_BACK], len({day for day, _ in eaten})


def _counted(back: list[tuple[str, int]], days: int) -> str:
    said = "; ".join(f"{word} on {times} of the {days} days logged" for word, times in back)
    return f"- comes back, counted by Veye over the last {records.DAYS} days: {said or 'nothing on more than one day'}"


def _true_of(text: str, back: list[tuple[str, int]], days: int) -> str:
    """Without a sentence that says how often something was eaten and does not
    have it from the count."""
    figures = {days, *(times for _, times in back)}
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        said = [int(word) if word.isdigit() else _NUMBERS[word.lower()] for word in _ON_DAYS.findall(sentence)]
        named = any(re.search(rf"\b{re.escape(word)}", normalise(sentence)) for word, _ in back)
        if _HOW_OFTEN.search(sentence) and not (named and all(number in figures for number in said)):
            continue
        kept.append(sentence)
    return " ".join(kept)


def read(reply: str, back: list[tuple[str, int]], days: int) -> tuple[str, str] | None:
    """(worry, text), or None: that was not an answer to show anybody."""
    try:
        answer = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", (reply or "").strip()))
        parts = {key: " ".join(str(answer.get(key) or "").replace("*", "").split()) for key in ("worry", "overall", *(key for key, _ in NAMES))}
    except (ValueError, AttributeError):
        return None
    if parts["worry"] in ("not safe", "medical help"):
        return parts["worry"], ""
    told = {key: _true_of(text, back, days) for key, text in parts.items() if key != "worry"}
    points = [f"- **{name}:** {told[key]}" for key, name in NAMES if told[key]]
    return ("none", "\n".join(filter(None, (told["overall"], *points)))) if len(points) > 1 else None


def _lines(day: date, meals: list[Any], *, today: date, first_name: str | None) -> list[str]:
    out = []
    for meal in sorted(meals, key=lambda one: str(one.meal_time)):
        ate = records.said(meal.description, records.MEAL_CHARS, first_name)
        if ate:
            note = records.said(meal.notes, records.NOTE_CHARS, first_name)
            out.append(f"- {records.meal_bucket(meal.meal_time)}: {ate}" + (f"; felt {', '.join(meal.feelings)} before eating" if meal.feelings else "")
                       + ("" if meal.photo_object_key else "; no photo") + (f"; note {note}" if note else ""))
    return [f"{day:%A} {day.day} {day:%B}{', which may not be over yet' if day >= today else ''}:", *out] if out else []


def of_day(companion: CompanionService, principal: CurrentPrincipal, day: date, meals: list[Any]) -> DayFeedback:
    """`meals`: the day's own rows of the Food Diary, at least one."""
    db, member_id, today = companion.db, principal.member_id, date.today()
    if (worry := worry_in(meals)) is not None:
        return DayFeedback(SAFETY, companion.words_for(worry))
    if not principal.email_verified:
        return _count(UNVERIFIED)
    if member_id is None or not SproutPermissionService(db).personalizes(member_id):
        return _count(OFF)
    if not companion.settings.enabled or not companion.context_service.may_use(principal):
        return _count(UNAVAILABLE)
    # They agreed to the last 14 days, and no more is read.
    if not records.within(day, today):
        return _count(OLDER)
    limiter, subject = RateLimiter(db), str(member_id)
    if limits.reached(db, member_id) or limiter.check("day_feedback", subject=subject) is not None:
        return _count(LATER)
    engine = PolicyEngine(companion.settings.policy)
    decision = engine.for_topic(FOOD)
    lines = _lines(day, meals, today=today, first_name=principal.first_name)
    if decision is None or not lines:
        return _count(UNAVAILABLE)
    limiter.record("day_feedback", subject=subject)

    email, phone = contacts.addresses(db)
    known = known_identifiers_for(principal)
    outbound = OutboundPrivacyFilter(known, keep=contacts.may_be_said(email, phone))
    eaten = " ".join(meal.description for meal in meals)
    question = f"Which foods are good choices, and what to eat instead of sugar and refined carbohydrates? {eaten}"
    with meter.counted_as(meter.DAY_FEEDBACK, member_id):
        try:
            passages = companion.knowledge.search(outbound.scrub(question[:500]), scopes=list(decision.retrieval_scopes), limit=companion.runtime.settings.retrieval_limit,
                                                  classification=classify_for(principal), before_leaving=db.commit, only_used=True)
        except SEARCH_FAILED as exc:
            log.warning("no feedback: approved knowledge could not be searched (%s)", exc.category)
            return _count(UNAVAILABLE)
        wanted = engine.known_of_them()
        context = companion.context_service.build(principal, wanted, replace(decision, member_data_scopes=wanted), photos_of=day)
        if "food_diary_entries" not in context.scopes:      # an earlier yes, or switched off in the console
            return _count(OFF if "food_diary_entries" in wanted else UNAVAILABLE)
        diary = context.food_diary
        back, days = comes_back([(meal.day, meal.ate) for meal in diary.meals] if isinstance(diary, records.FoodDiaryEntries) else [])
        request = PromptBuilder(companion_name=companion.settings.name).build(
            decision=decision, passages=passages, context=context, history=[], message=ASKED, classification=classify_for(principal),
            food_list=[*review.about(db, eaten), *foods.prompt_lines(eaten, plainly=True)], encourage=companion.options["progress_encouragement"], day=[*lines, _counted(back, days)], day_rule=f"{RULE}\n{HARSH_RULE}" if _was_harsh(meals) else RULE, schema=SCHEMA)
        try:
            request, _ = outbound.filter_request(request)
            db.commit()         # no connection is held while a model is waited for
            response = companion.llm.complete(request)
        except PrivacyViolation:
            log.warning("no feedback: an identifier would have been sent")
            return _count(UNAVAILABLE)
        except Exception as exc:  # noqa: BLE001 - whatever went wrong there, the day's count is still true
            log.warning("no feedback: %s from the language model (%s)", type(exc).__name__, getattr(exc, "category", "provider_error"))
            return _count(UNAVAILABLE)
    answer = read(response.text, back, days)
    if answer is None:
        log.info("feedback not shown: it was not in the shape that was asked for")
        return _count(UNAVAILABLE)
    if answer[0] != "none":
        return DayFeedback(SAFETY, companion.words_for(Assessment(MEDICAL if answer[0] == "medical help" else SELF_HARM)))
    # Asked again, now that it is written: they may have switched it off, or the
    # team may have withdrawn what it was written from.
    if not companion.context_service.may_use(principal, hold=True):
        return _count(OFF)
    checked = OutputSafety(safe_response="", fallback="", known=known, keep=outbound.keep).check(answer[1])
    if not checked.text or not companion.knowledge.still_approved(passages):
        log.info("feedback not shown: %s", checked.result)
        return _count(UNAVAILABLE)
    text, _ = without_marks(foods.without_portions(checked.text))
    return DayFeedback(SPROUT, substitute(text, {MEMBER_FIRST_NAME_TOKEN: principal.first_name}).text)
