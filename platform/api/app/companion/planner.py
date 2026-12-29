"""Planning a day of meals in the conversation (owner, 29 Dec 2026).

There is no second assistant. While a day is being planned, Sprout's ordinary
answer (service.py, `_generate`) is asked for with Cara's way of planning in its
instructions and the day so far in front of it, and it gives back two things:
what to say, and the day as it now stands. Everything else about the answer,
safety included, is what it always is.

What a model is not trusted with stays here: the clock (`with_times`), foods
somebody said they cannot have (`_without`), deciding for somebody who did not
ask it to (`_only_what_was_settled`), amounts, which Veye does not give
(`_food`), and saving, which the member does with a button (routes.py). The
order of the questions, the foods that make a meal and the hours between them
are Cara's ("AI Chatbot Training", HOW TO). Her portions are left out on
purpose: Sprout names no amount until she and the owner decide otherwise.

The day is kept with the conversation until it is saved, stopped or cleared."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from app.companion import foods
from app.companion.distress import normalise
from app.companion.safety import CONDITION_RE, gives_medical_direction

KEPT_FOR = timedelta(hours=24)
MOST_MEALS, FOOD_CHARS, MOST_AVOIDED = 8, 160, 20
KINDS = ("Breakfast", "Brunch", "Lunch", "Dinner", "Snack")
# "2 hours later for a snack and 5 hours later for a meal"; the first within an
# hour of getting up; nothing more in the hour before bed.
AFTER = {"snack": 120, "meal": 300}
FIRST_AFTER_WAKING, BEFORE_BED, USUAL_BEDTIME = 60, 60, 23 * 60
MAX_TOKENS = 1000
DAY_NAME = "My day with Sprout"

_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")

_DAY = r"(?:days?|meals?|week|weekend|menu|eating|food|breakfast|lunch|dinner|snacks?|tomorrow|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_WANTS = re.compile(rf"\bplan(?:ning)?\b(?: (?:out|me|my|a|an|the|some|for|of|what|to|i|we|should|can|with|you|full|whole|work|week|good|healthy|day's|next)){{0,6}} {_DAY}\b"
                    r"|\b(?:make|create|build|give|write|do|need|want)\b(?: \w+){0,3} (?:meal|eating|food|diet) plan\b|\bplan (?:it )?with (?:you|sprout)\b")
_ABOUT_A_PLAN = re.compile(r"\b(?:where|what(?:'s| is| did| have)|which|see|show|open|find|delete|saved?|edit|change) (?:\w+ ){0,5}(?:meal )?plan(?:s|ned|ning)?\b|\bhow (?:do|does|can) \w+ (?:use |open |find )?(?:the )?meal planning\b")
_STOPS = re.compile(r"(?:(?:ok|okay|no|please|actually|just|let's|lets|can we|i want to)[, ]+)*(?:stop|cancel|forget|quit|end|drop|scrap|never ?mind)(?: (?:it|that|this|planning|about it|the|my|plan|day|meal|for now|now|please))*")
# They would rather Sprout decided.
_DECIDE = re.compile(r"\b(?:(?:you|u|sprout|just) (?:can )?(?:decide|pick|choose|fill|do it|make it|plan it)|surprise me|up to you|your (?:choice|call|pick)|whatever|anything(?:'s)? (?:is )?(?:fine|ok|good|works)|don't (?:care|mind)|(?:the )?rest(?: of (?:it|the day))?|(?:whole|full|entire|complete) (?:day|thing|plan)|all of it|every meal|for me)\b"
                     r"|\b(?:make|create|build|give|write)\b(?: \w+){0,3} plan\b")
_A_TIME = re.compile(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|midnight|half past|quarter)\b")
# Only when, or how much of a meal: nothing about what.
_NO_FOOD_YET = re.compile(r"(?:(?:at|around|about|like|ish|maybe|usually|probably|i|get|wake|up|it's|its|bed|by|am|pm|a|the|ok|okay|um|half|past|quarter|to|o'clock|noon|midnight|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                          r"meal|snack|light|something|full|big|proper|small|please|\d{1,2}(?:[:.]\d\d)?(?:am|pm|ish)?)[ ,.!?]*)+")
_LESS_OFTEN = frozenset(("unfavorable, to eat in moderation", "rated Limit", "one to avoid"))
# Nobody here is given food ideas (prompt.py): they are not given a day of them.
_NOT_FROM_SPROUT = re.compile(r"\b(?:dialysis|kidneys?|pregnan\w*|breast ?feed\w*|nursing a baby|eating disorder|anorexi\w*|bulimi\w*|insulin|warfarin|blood thinners?)\b")

_CANNOT_HAVE = re.compile(r"\b(?:allergic to|allerg(?:y|ies) to|intolerant (?:to|of)|can't (?:eat|have|do)|cannot (?:eat|have)|(?:i'm|im|i am)(?= (?:a )?(?:vegan|vegetarian|coeliac|celiac|lactose)))((?: \w+(?:'s)?,?){1,8})")
# What a word for a whole kind of food covers.
_GROUPS: dict[str, str] = {
    "nut": r"nuts?|almonds?|cashews?|walnuts?|pistachios?|macadamias?|peanuts?|pecans?|hazelnuts?|nut butter",
    "dairy": r"cheeses?|cheddar|mozzarella|ricotta|feta|parmesan|yog(?:h)?urt|(?<!almond )(?<!oat )(?<!soy )(?<!coconut )(?<!cashew )(?:milk|cream)|(?<!almond )(?<!peanut )(?<!nut )(?<!cashew )butter|whey|ghee",
    "egg": r"eggs?|omelet\w*|mayonnaise|mayo|frittata",
    "fish": r"fish|salmon|tuna|cod|sardines?|trout|tilapia|anchov\w+|mackerel|sole|halibut",
    "shellfish": r"shellfish|shrimps?|prawns?|crabs?|lobsters?|mussels?|clams?|oysters?|scallops?",
    "soy": r"soy\w*|tofu|tempeh|edamame|miso",
    "gluten": r"bread|toast|pasta|noodles?|bagels?|crackers?|wheat|barley|rye|couscous|croutons?|seitan|pancakes?|muffins?|tortillas?",
    "sesame": r"sesame|tahini|hummus",
    "meat": r"meat|beef|steak|pork|ham|bacon|lamb|sausages?|salami|pepperoni|chicken|turkey|duck|burgers?|venison|bison",
}
_ALSO_MEANS = {"peanut": "nut", "milk": "dairy", "lactose": "dairy", "cheese": "dairy", "wheat": "gluten", "coeliac": "gluten", "celiac": "gluten", "seafood": "fish shellfish",
               "vegetarian": "meat fish shellfish", "vegan": "meat fish shellfish dairy egg"}
_NOT_REALLY = re.compile(r"\b(?:soy|veggie|vegan|vegetarian|plant)(?:[- ]based)? (?:burgers?|sausages?|dogs?|meat|bacon|cheese|chicken)\b|\bdairy[- ]free \w+|\begg ?plants?\b|\bnut-free\b|\bgluten[- ]free \w+|\bcoconuts?\b|\bbutternut\b|\bnutmeg\b")
_FILLER = frozenset("a an the and or any all of to in my i m am im it that them food foods stuff products very really also but too eat have do".split())

_COUNTED = re.compile(r"\b(?:\d+(?:[./]\d+)?|[½¼¾⅓⅔]|half an?|one|two|three|four|five|six|a couple(?: of)?|a few)\s*(?:(?:small|medium|large|big)\s+)?"
                      r"(?:(?:oz|ounces?|g|grams?|kg|ml|cups?|tbsps?|tablespoons?|tsps?|teaspoons?|slices?|pieces?|servings?|handfuls?|scoops?|palms?)\b(?:\s+of)?)?\s*", re.IGNORECASE)
_NOT_FOOD = re.compile(r"\b(?:fish oils?|capsules?|supplements?|vitamins?|pills?|tablets?|magnesium|probiotics?|melatonin|omega[- ]?\d|metformin|medic\w+)\b", re.IGNORECASE)

SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string", "description": "What you say to them, as in any chat."},
        "wake": {"type": "string", "description": "When they get up, HH:MM on a 24 hour clock, or empty while you do not know."},
        "bed": {"type": "string", "description": "When they go to bed, HH:MM, or empty while you do not know."},
        "avoid": {"type": "array", "items": {"type": "string"}, "description": "Every food they said they cannot have, do not like or do not want."},
        "meals": {"type": "array", "description": "The whole day as it stands now, in order, with what was there before.", "items": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(KINDS)},
                "size": {"type": "string", "enum": list(AFTER)},
                "time": {"type": "string", "description": "HH:MM only when they asked for that time; otherwise empty."},
                "foods": {"type": "string", "description": "The foods, as somebody would write them on a list. No amounts. Empty while it is not decided."},
            },
            "required": ["kind", "size", "time", "foods"]}},
    },
    "required": ["say", "wake", "bed", "avoid", "meals"],
}

RULES = (
    "- You are planning one day of eating with them, together, in the chat. THE DAY SO FAR is what you have. Answer with the JSON that was asked for: `say` is your message, and the rest is the whole day as it stands after it, with everything that was there and has not been changed.\n"
    "- Ask one thing at a time, and only what you do not know yet: when they get up; for each time they eat, whether they want something light (a snack) or a meal; then a protein, then a carbohydrate, then a fat. Offer two or three things to choose from each time, and begin with the foods they picked, when you know them. Never fill in a meal, or a time, that they have not told you or left to you. When the last meal is settled, ask when they go to bed.\n"
    "- If they would rather you decided, or they give you a lot at once, do not ask: fill in the whole day yourself, breakfast, lunch and dinner and a snack where it helps, and let them change it.\n"
    "- A good plate is one protein, carbohydrates and a fat. Protein comes from the protein lines of the food list; in Veye beans, lentils and nuts are not proteins. Beside the very favorable vegetables put something with a little more in it, such as fruit, chickpeas or lentils. Cheese brings its own fat. Olive oil is for cooking. "
    "Never call whole grains or quinoa favorable. If they want an unfavorable food, that is their choice: put it in, say lightly that it is one for now and then, and add a very favorable vegetable. When you choose, choose from the good choices: no bread, rice, pasta, potatoes or quinoa unless they ask. Vary the day.\n"
    "- Never an amount, a number of pieces, a percentage or calories, in `say` or in `foods`, even if they ask: say that portions are something to settle with the Veye team.\n"
    "- Veye works out the times and shows the day under your message. Do not list the day again in `say`, and do not write times except the next one, given below. If they name a time, put it in `time`.\n"
    "- Veye saves nothing until they press Save under the day. Never say that it is saved. When the day is complete, say so in a sentence and that they can save it or change anything.\n"
    "- If they talk about something else, answer that in `say`, leave the day as it is, and come back to it lightly. One day at a time: for a week, do this one first.\n"
    "- `say` is one to three sentences."
)


class _Meal(BaseModel):
    model_config = ConfigDict(extra="ignore")
    kind: str
    size: str = "meal"
    time: str = ""
    foods: str = ""

    @field_validator("kind")
    @classmethod
    def _known(cls, value: str) -> str:
        return value.title() if value.title() in KINDS else "Snack"

    @field_validator("size")
    @classmethod
    def _sized(cls, value: str) -> str:
        return value if value in AFTER else "meal"


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    say: str
    wake: str = ""
    bed: str = ""
    avoid: list[str] = []
    meals: list[_Meal] = []


# ---- when ----------------------------------------------------------------------------------

def wants_to_plan(message: str) -> bool:
    said = normalise(message)
    return bool(_WANTS.search(said)) and not _ABOUT_A_PLAN.search(said)


def wants_to_stop(message: str) -> bool:
    return bool(_STOPS.fullmatch(normalise(message).strip(" .!")))


def not_from_sprout(message: str) -> bool:
    """Somebody whose food is for the people who look after them."""
    return bool(_NOT_FROM_SPROUT.search(normalise(message)))


def new() -> dict:
    return {"wake": "", "bed": "", "avoid": [], "cannot": [], "meals": [], "personal": False, "at": _now()}


def still(plan: dict | None) -> dict | None:
    """The day being planned, unless it was left lying since yesterday."""
    if not plan:
        return None
    return plan if datetime.now(timezone.utc) - datetime.fromisoformat(plan["at"]) < KEPT_FOR else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- the clock -----------------------------------------------------------------------------

def _minutes(clock: str | None) -> int | None:
    found = _CLOCK.fullmatch((clock or "").strip())
    return int(found[1]) * 60 + int(found[2]) if found else None


_HOURS = {word: at for at, word in enumerate("twelve one two three four five six seven eight nine ten eleven".split())} | {"noon": 0, "midnight": 0}


def _hours(message: str) -> set[int]:
    """The hours a message names, on a twelve hour clock."""
    return {_HOURS[word] if word in _HOURS else int(word) % 12 for word in re.findall(rf"(?<![:.\d])\b(?:\d{{1,2}}(?=\D|$)|{'|'.join(_HOURS)})", normalise(message))}


def _written(minutes: int) -> str:
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def with_times(plan: dict) -> dict:
    """Every meal's time: the one they asked for, or worked out from the one
    before it. Without a time to get up there is nothing to count from."""
    wake = _minutes(plan["wake"])
    upcoming = wake + FIRST_AFTER_WAKING if wake is not None else None
    meals = []
    for meal in plan["meals"]:
        asked = _minutes(meal["time"]) if meal["asked"] else None
        at = asked if asked is not None else upcoming
        if asked is None and at is not None and at > _end(plan) - BEFORE_BED:
            continue      # the day is over before this one
        meals.append({**meal, "time": _written(at) if at is not None else "", "asked": asked is not None})
        upcoming = at + AFTER[meal["size"]] if at is not None else None
    meals.sort(key=lambda meal: meal["time"] or "99")
    return {**plan, "meals": meals}


def _end(plan: dict) -> int:
    """When the day is over: their bedtime, or an ordinary one while they have
    not said."""
    wake, bed = _minutes(plan["wake"]), _minutes(plan["bed"])
    return USUAL_BEDTIME if bed is None else 24 * 60 if wake is not None and bed < wake else bed


def next_time(plan: dict) -> str | None:
    """When they would eat next, or None: not known, or the day is over."""
    timed = [meal for meal in plan["meals"] if meal["time"]]
    if len(timed) != len(plan["meals"]):
        return None
    wake = _minutes(plan["wake"])
    at = (_minutes(timed[-1]["time"]) or 0) + AFTER[timed[-1]["size"]] if timed else wake + FIRST_AFTER_WAKING if wake is not None else None
    return _written(at) if at is not None and at <= _end(plan) - BEFORE_BED else None


# ---- what they cannot have -----------------------------------------------------------------

def cannot_have(message: str) -> list[str]:
    """The foods a message says they cannot have, read by rule: an allergy is
    not left to a model to remember."""
    out: list[str] = []
    for found in _CANNOT_HAVE.finditer(normalise(message)):
        # "... to nuts, eggs are fine", "... to nuts but eggs are ok"
        named = re.sub(r"\w+ (?:is|are) (?:all |totally |still )?(?:fine|ok|okay|good|right)\b", " ", re.split(r",? (?:but|though|except)\b", found[1])[0])
        for word in re.split(r"[ ,]+", named.strip()):
            one = _one(word)
            if one not in _FILLER and len(one) > 2 and (one in _GROUPS or one in _ALSO_MEANS or foods.about_food(one)):
                out.append(one)
    return list(dict.fromkeys(out))


def _one(word: str) -> str:
    word = word.strip(" .!'")
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    return word[:-1] if word.endswith("s") and not word.endswith("ss") and word not in ("hummus", "asparagus") else word


def _pattern(avoided: str) -> re.Pattern[str] | None:
    words = [_one(word) for word in normalise(avoided).split() if word not in _FILLER]
    if not words:
        return None
    if len(words) > 1 and words[-1] not in _GROUPS:
        return re.compile(rf"\b{'s? '.join(map(re.escape, words[:-1]))}s? {re.escape(words[-1].removesuffix('y'))}(?:y|ies|s|es)?\b")
    kinds = _ALSO_MEANS.get(words[-1], words[-1]).split()
    return re.compile(rf"\b(?:{'|'.join([_GROUPS[kind] for kind in kinds if kind in _GROUPS] + [re.escape(words[-1][:-1] if words[-1].endswith('y') else words[-1]) + '(?:y|ies|s|es)?'])})\b")


def _breaks(eaten: str, avoided: list[str]) -> bool:
    """Is it, or has it, something they said they do not eat?"""
    plain = _NOT_REALLY.sub(" ", normalise(eaten))
    return any(pattern.search(plain) for word in avoided if (pattern := _pattern(word)) is not None)


def _without(eaten: str, avoided: list[str]) -> tuple[str, list[str]]:
    """The meal without what they cannot have, and what was taken out. One food
    alone is not a meal: it is left for them to fill."""
    parts = [part for part in re.split(r"\s*[,;]\s*", eaten) if part]
    out = [part for part in parts if _breaks(part, avoided)]
    if not out:
        return eaten, []
    kept = [part for part in parts if part not in out]
    return (_started(", ".join(kept)) if len(kept) > 1 else ""), [part.lower() for part in out]


def _good_choices(eaten: str, wanted: str) -> str:
    """The day that Sprout decides is made of Veye's good choices: a food to have
    less often is only in it when they named it."""
    theirs = {item for item, _, _ in foods.named(wanted)}
    parts = [part for part in re.split(r"\s*[,;]\s*", eaten) if part]
    kept = [part for part in parts if not (found := foods.named(part)) or any(stands not in _LESS_OFTEN or item in theirs for item, stands, _ in found)]
    return _started(", ".join(kept))


def _started(line: str) -> str:
    return line[:1].upper() + line[1:]


# ---- reading what came back -----------------------------------------------------------------

def _food(text: str) -> str:
    """The foods of a meal, without an amount or anything that is no food."""
    line = " ".join(text.replace("{", " ").replace("}", " ").split())
    if _NOT_FOOD.search(line) or CONDITION_RE.search(line) or gives_medical_direction(line):
        kept = [part for part in re.split(r"\s*[,;]\s*", line) if not (_NOT_FOOD.search(part) or CONDITION_RE.search(part) or gives_medical_direction(part))]
        line = ", ".join(kept)
    line = _COUNTED.sub("", foods.without_portions(line)).strip(" ,.;")
    line = re.sub(r"^some ", "", line, flags=re.IGNORECASE)
    if len(line) > FOOD_CHARS:
        line = line[:FOOD_CHARS].rsplit(" ", 1)[0]
    return _started(line)


def _only_what_was_settled(meals: list[dict], before: dict, message: str) -> list[dict]:
    """A model likes to fill in the day at once. Unless they asked for that, the
    day grows by one meal for each thing they say, and not at all while they
    have only said when."""
    said = normalise(message)
    filled = {(meal["kind"], meal["foods"]) for meal in before["meals"] if meal["foods"]}
    more = 0 if wants_to_plan(message) and not foods.about_food(said) or _NO_FOOD_YET.fullmatch(said) else 1
    out: list[dict] = []
    for meal in meals:
        if meal["foods"] and (meal["kind"], meal["foods"]) not in filled:
            was = next((old for old in before["meals"] if old["kind"] == meal["kind"] and old["foods"]), None)
            if was is None:
                if more <= 0:
                    continue
                more -= 1
        elif not meal["foods"] and any(not kept["foods"] for kept in out):
            continue        # one open meal at a time
        out.append(meal)
    return out


def checked(answer: _Answer, before: dict, message: str) -> tuple[str, dict]:
    """What Sprout says, and the day, once Veye has gone over it."""
    cannot = list(dict.fromkeys([*before["cannot"], *cannot_have(message)]))[:MOST_AVOIDED]
    avoid = list(dict.fromkeys(word for said in answer.avoid if (word := " ".join(normalise(said).split())[:40])))[:MOST_AVOIDED]
    worked_out = {meal["time"] for meal in before["meals"] if not meal["asked"]}
    hours = _hours(message)
    if len(hours) == 1 and _minutes(answer.wake) is not None and answer.wake != before["wake"]:
        hours = set()       # the one time they gave is when they get up
    asked_before = {meal["time"] for meal in before["meals"] if meal["asked"]}
    decides = bool(_DECIDE.search(normalise(message)))
    eaten_before = " ".join(meal["foods"] for meal in before["meals"])
    meals, taken_out = [], []
    for meal in answer.meals[:MOST_MEALS]:
        eaten = _food(meal.foods)
        if decides:
            eaten = _good_choices(eaten, f"{message} {eaten_before}")
        eaten, refused = _without(eaten, [*cannot, *avoid])
        taken_out += refused
        at = _minutes(meal.time)
        time = _written(at) if at is not None else ""
        # Copied from what Veye worked out, or made up: not a time they asked for.
        meals.append({"kind": meal.kind, "size": meal.size, "foods": eaten, "time": time, "asked": bool(time) and (time in asked_before or (time not in worked_out and int(time[:2]) % 12 in hours))})
    if not decides:
        meals = _only_what_was_settled(meals, before, message)
    # A time nobody said is a time the model made up.
    timed = bool(_A_TIME.search(normalise(message)))
    wake, bed = (_minutes(answer.wake), _minutes(answer.bed)) if timed else (None, None)
    plan = with_times({**before, "wake": _written(wake) if wake is not None else before["wake"], "bed": _written(bed) if bed is not None else before["bed"],
                       "avoid": avoid, "cannot": cannot, "meals": meals, "at": _now()})
    say = answer.say.strip()
    if taken_out:
        left_open = " What would you like there instead?" if any(not meal["foods"] for meal in plan["meals"]) else ""
        say = f"{say} I took out the {' and the '.join(dict.fromkeys(taken_out))}, because of what you told me.{left_open}"
    return say, plan


def read(reply: str, before: dict, message: str) -> tuple[str, dict] | None:
    """None: that was not an answer to show anybody."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (reply or "").strip())
    try:
        answer = _Answer.model_validate(json.loads(text))
    except (ValueError, ValidationError):
        # Plain words, from a provider that cannot be asked for a shape: they
        # are said, and the day stays as it is.
        return (text, {**before, "at": _now()}) if text and text[0] not in "{[" else None
    return checked(answer, before, message) if answer.say.strip() else None


# ---- in the prompt --------------------------------------------------------------------------

def lines(plan: dict) -> list[str]:
    out = [f"- gets up: {plan['wake'] or 'not known yet'}", f"- goes to bed: {plan['bed'] or 'not known yet'}"]
    avoided = list(dict.fromkeys([*plan["cannot"], *plan["avoid"]]))
    if avoided:
        out.append(f"- never offer or put in: {', '.join(avoided)}, or anything made with it")
    for meal in plan["meals"]:
        when = f"{meal['time']} ({'they asked for this time' if meal['asked'] else 'worked out by Veye: leave `time` empty'})" if meal["time"] else "no time yet"
        out.append(f"- {meal['kind']}, {meal['size']}, {when}: {meal['foods'] or 'not decided yet'}")
    if not plan["meals"]:
        out.append("- nothing planned yet")
    after = next_time(plan)
    if after:
        out.append(f"- they would eat next at {after}")
    elif plan["meals"] and plan["bed"]:
        out.append("- nothing more is needed before bed: the day is complete once each meal has its foods")
    return out


# ---- for the member --------------------------------------------------------------------------

def complete(plan: dict) -> bool:
    return bool(plan["meals"]) and all(meal["foods"] for meal in plan["meals"])


def as_meals(plan: dict) -> list[dict[str, str]]:
    """The day in the shape Meal Planning keeps (meal_plans/routes.py)."""
    day = [{"name": meal["kind"], "type": meal["kind"], "time": meal["time"], "notes": meal["foods"]} for meal in plan["meals"] if meal["foods"]]
    if plan["wake"]:
        day.insert(0, {"name": "Wake up", "type": "Routine", "time": plan["wake"], "notes": ""})
    if plan["bed"]:
        day.append({"name": "Bed", "type": "Routine", "time": plan["bed"], "notes": ""})
    return day


def shown(plan: dict | None) -> dict | None:
    plan = still(plan)
    if plan is None:
        return None
    return {"wake": plan["wake"], "bed": plan["bed"], "complete": complete(plan), "can_save": any(meal["foods"] for meal in plan["meals"]),
            "meals": [{"kind": meal["kind"], "time": meal["time"], "foods": meal["foods"]} for meal in plan["meals"]]}
