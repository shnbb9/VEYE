"""Veye's own food lists, for Sprout to answer from.

"Is pasta bad for me?" used to be met with "look in Food Choices", though the
approved list says exactly where pasta stands (live run, 28 Dec 2026). The
lists are the client's: the four checklists members see (checklist.py), and
the foods that only her fuller list has (catalog.py: oatmeal, barley, okra...).
Where both have a food they agree, and a test holds them to it. Nothing is
added here: a food on neither has no rating, and Sprout says so. No portion and
no amount goes with a food, because Sprout never gives one.
"""

from __future__ import annotations

import re
from functools import lru_cache

from app.companion.distress import normalise
from app.food_choices import catalog
from app.food_choices.checklist import CATEGORIES

MOST_NAMED = 6
# What a food is made from that somebody with an allergy would want to know.
_MADE_FROM = {"Tahini": "It is made from sesame seeds; some people with a nut allergy react to sesame.", "Hummus": "It has sesame (tahini) in it.",
              "Slow cooked oatmeal": "That is slow cooked oatmeal; instant oats have no rating."}
STANDS = {"best": "rated Best", "fair": "rated Fair", "poor": "rated Limit", "avoid": "one to avoid"}
# The two carbohydrate portals are named for where their foods stand.
PORTAL_STANDS = {"favorable_carbs": "favorable", "unfavorable_carbs": "unfavorable, to eat in moderation"}
# The same, where a member is told about a meal and not about the list.
_PLAINLY = {STANDS["best"]: "a good choice", STANDS["fair"]: "fine now and then", STANDS["poor"]: "one to have less often", STANDS["avoid"]: "one to avoid",
            PORTAL_STANDS["favorable_carbs"]: "a good choice", PORTAL_STANDS["unfavorable_carbs"]: "one to have less often"}

# Names that share a word between their foods. Taken apart at the stroke, "Soy
# burgers/dogs/sausage" said that any sausage is rated Best (28 Dec 2026).
_JOINED: dict[str, tuple[str, ...]] = {
    "Soy burgers/dogs/sausage": ("soy burger", "soy dog", "soy sausage"),
    "Pork/beef bacon": ("bacon", "pork bacon", "beef bacon"),
    "Chicken/turkey dark meat": ("dark meat", "chicken thigh", "chicken leg", "turkey leg"),
    "Green/wax beans": ("green bean", "wax bean", "waxed bean", "string bean"),
}
# Foods of the fuller list that the checklists do not have, by her name for
# them, and how they are said. A test finds any that is missing here.
_ONLY_IN_FULL: dict[str, tuple[str, ...]] = {
    "Leeks": ("leek",), "Okra": ("okra",), "Sauerkraut": ("sauerkraut",),
    "Collard greens": ("collard green", "collards"), "Radishes": ("radish",), "Swiss chard": ("swiss chard", "chard"), "Turnips": ("turnip",),
    "Yellow (summer) squash": ("yellow squash", "summer squash"), "Barley": ("barley",),
    "Slow cooked oatmeal": ("slow cooked oatmeal", "slow cooked oats", "steel cut oats", "oatmeal", "oats", "porridge"),
    "Lemon": ("lemon",), "Lime": ("lime",), "Cornstarch": ("cornstarch", "corn starch"),
    "Fruit cocktail": ("fruit cocktail",), "Corned beef (lean)": ("corned beef",),
}
# What people call a food that the list names differently.
_ALSO: dict[str, tuple[str, ...]] = {
    "Pasta": ("spaghetti", "noodle", "macaroni", "lasagna", "penne"),
    "Whole eggs": ("egg",), "Fish": ("salmon", "tuna", "cod", "sardine", "trout", "tilapia"),
    "Chicken breast, skinless": ("chicken",), "Turkey breast, skinless": ("turkey",),
    "Chicken/turkey dark meat": ("chicken", "turkey"),      # with the breast: it depends on the cut
    "Beef (lean cuts/ground)": ("beef", "steak"), "Fatty cuts of beef": ("beef", "steak"), "Hard or full-fat cheese": ("cheese",),
    "Cake / Cookies / Baked goods": ("cake", "cookie", "pastry", "pastries"),
    "Sugary drinks": ("soda", "cola"), "French fries": ("fries",), "Peanuts & peanut butter": ("peanut",),
    "Croissants / Doughnuts": ("croissant", "donut", "doughnut"), "Rice / Rice cakes": ("rice",), "Bread": ("toast",),
    "Fruit juice": ("orange juice", "apple juice", "grape juice", "pineapple juice", "juice"), "Vegetable juice": ("tomato juice",),
    "Alcohol": ("vodka", "whiskey", "whisky", "cocktail", "gin", "rum", "tequila"), "Cream (half & half)": ("half and half",),
}
# Words of eating that are no food of the list's: the talk is about food all
# the same, with no rating to give.
_EATING = re.compile(r"(?<![a-z])(?:starving|starved|famished|peckish|crav\w+|munchies|appetite|pizza|burgers?|sandwich(?:es)?|salads?|soups?|chocolate|coffee|"
                     r"tea|yog(?:h)?urt|milk|cheese|smoothies?|desserts?|ice cream|kombucha|sushi|shrimp|prawns?|seafood|curry|tacos?|burritos?|ramen|seeds?|herbs?|"
                     r"takeaway|takeout|drinks?|sugar|nuts?|vegan|vegetarian|cooking|"
                     r"cenar?|desayun\w+|almuerzo|almorzar|comida|comer|merienda|hambre|manger|d[iî]ner|repas|d[eé]jeuner|faim)(?![a-z])")
# "Fish oil" is a supplement; the others are not the food whose name they carry.
_NOT_THAT_FOOD = re.compile(r"\bice cream\b|\b(?:coconut|oat|almond|soy|rice) (?:milk|cream)\b|\bcream soda\b|\brice vinegar\b")
_NOT_A_FOOD = re.compile(r"\bfish oils?\b|\b(?:grape|flax ?)seed (?:oil|extract)s?\b|\bgreen tea extract\b|\bblood sugar\b|\bsugar level\w*|\borange (?:button|colou?r|bar|dot|tag)\b|\bbutton mushroom\b")


def _said(name: str) -> list[str]:
    """How a name on the list is said out loud: without its brackets, each of
    the foods it joins on its own."""
    if name in _JOINED:
        return list(_JOINED[name])
    bare = re.sub(r"\([^)]*\)", " ", name).split(",")[0]
    parts = [normalise(part).strip() for part in re.split(r"\s+(?:/|&)\s+", bare)]
    return [part for part in parts if len(part) > 2]


def _either_number(word: str) -> str:
    one = re.escape(word)
    if word.endswith("ies"):
        return re.escape(word[:-3]) + "(?:y|ies)"
    if word.endswith("oes"):
        return re.escape(word[:-2]) + "(?:es)?"
    return re.escape(word[:-1]) + "s?" if word.endswith("s") and not word.endswith("ss") else one + "(?:s|es)?"


def _stands_in_full(food: catalog.FoodItem) -> str:
    if food.group == catalog.CARBOHYDRATE:
        return PORTAL_STANDS["favorable_carbs" if food.favorable else "unfavorable_carbs"]
    return STANDS["best" if food.tier.endswith("best") and not food.tier.startswith("second") else "poor" if food.tier == "poor" else "fair"]


@lru_cache(maxsize=1)
def _table() -> tuple[tuple[re.Pattern[str], tuple[tuple[str, str, str], ...]], ...]:
    """(how it is said, what the list has by that name), longest first, so that
    "sweet potato" is not also "potato". One word can be several foods: beef
    stands in three places, by its cut."""
    rows: dict[str, list[tuple[str, str, str]]] = {}
    for category in CATEGORIES:
        for group in category.groups:
            for item in group.items:
                for word in dict.fromkeys((*_said(item), *_ALSO.get(item, ()))):
                    rows.setdefault(word, []).append((item, PORTAL_STANDS.get(category.key) or STANDS[group.tier], category.label))
    for name, words in _ONLY_IN_FULL.items():
        food = catalog.find(name)
        assert food is not None, name
        for word in words:
            rows.setdefault(word, []).append((name, _stands_in_full(food), catalog.TIER_LABELS[food.group][food.tier]))
    return tuple((re.compile(rf"(?<![a-z]){_either_number(word)}(?![a-z])"), tuple(rows[word])) for word in sorted(rows, key=lambda word: -len(word)))


def _found(text: str) -> list[tuple[str, str, str, str]]:
    """The foods of Veye's list in a text: (name, where it stands, portal, the word they used)."""
    left = _NOT_THAT_FOOD.sub(" ", _NOT_A_FOOD.sub(" ", normalise(text)))
    found: dict[str, tuple[int, str, str, str, str]] = {}
    for pattern, foods in _table():
        hit = pattern.search(left)
        if hit is None:
            continue
        for item, stands, label in foods:
            found.setdefault(item, (hit.start(), item, stands, label, hit.group()))
        left = pattern.sub(lambda m: " " * len(m.group()), left)
    return [(item, stands, label, word) for _, item, stands, label, word in sorted(found.values())][:MOST_NAMED]


def named(text: str) -> list[tuple[str, str, str]]:
    """The foods of Veye's list that a message names: (name, where it stands, portal)."""
    return [(item, stands, label) for item, stands, label, _ in _found(text)]


def about_food(text: str) -> bool:
    return bool(named(text) or _EATING.search(_NOT_A_FOOD.sub(" ", normalise(text))))


def _in_their_words(text: str) -> list[str]:
    """Where the foods of a meal stand, by the word they were logged with and
    without the list's names and ratings, because a model repeats what it is
    given ("skinless chicken breast, rated Best" to somebody who had logged a
    grilled chicken salad, 31 Dec 2026). One word can be several foods."""
    stands_for: dict[str, list[str]] = {}
    notes: dict[str, str] = {}
    for item, stands, _, word in _found(text):
        said = stands_for.setdefault(word, [])
        if _PLAINLY[stands] not in said:
            said.append(_PLAINLY[stands])
        if item in _MADE_FROM:
            notes[word] = f" {_MADE_FROM[item]}"
    return [f"- {word}: {said[0] if len(said) == 1 else 'it depends on the kind, ' + ' or '.join(said)}.{notes.get(word, '')}" for word, said in stands_for.items()]


def prompt_lines(text: str, *, plainly: bool = False) -> list[str]:
    """What the list says about the foods in play, and the foods it rates Best
    to build an idea from. `plainly`: in the words of the text (`_in_their_words`),
    and without a good choice they already had: it is no swap, and its fuller
    name was told to them as what they ate."""
    theirs = [word for *_, word in _found(text)] if plainly else []
    lines = _in_their_words(text) if plainly else [f"- {item}: {stands} ({label})." + (f" {_MADE_FROM[item]}" if item in _MADE_FROM else "") for item, stands, label in named(text)]
    for category in CATEGORIES:
        good = [_plain(item) for group in category.groups if category.key == "favorable_carbs" or group.tier == "best" for item in group.items]
        if category.key == "favorable_carbs":
            good += [_plain(name) for name in _ONLY_IN_FULL if (food := catalog.find(name)) is not None and food.favorable]
        good = [name for name in good if not any(word in name for word in theirs)]
        if good:
            lines.append(f"- Good choices, {category.label}: {', '.join(good)}.")
    # Always there: without it carrots were offered as a good snack.
    for category in CATEGORIES:
        less = [_plain(item) for group in category.groups if group.tier in ("poor", "avoid") for item in group.items]
        if less:
            lines.append(f"- To limit or avoid, {category.label}: {', '.join(less)}.")
    return lines


_A_PORTION = re.compile(r"\b(?:just )?an? (?:(?:small|little|large|big|good|generous|modest|quick) )*(?:handful|cup|bowl|spoonful|tablespoon|teaspoon|scoop|serving|portion|glass|slice|piece|splash|bit) of (?:(?P<it>(?:it|them|this|that|these|those)\b)|(?P<a>an? )|(?P<the>the ))?", re.IGNORECASE)


def without_portions(reply: str) -> str:
    """"A small handful of almonds" is "some almonds". The model is told to give
    no portion and mostly gives none; this takes out the ones it still writes."""
    # "Into a bowl of it" is "into it", not "into some it".
    def said(m: re.Match[str]) -> str:
        if m["it"] or m["a"]:     # "a bit of a change" is no portion
            return m["it"] or m.group()
        return ("Some " if m.group()[0].isupper() else "some ") + ("of the " if m["the"] else "")
    return _A_PORTION.sub(said, reply)


def _plain(name: str) -> str:
    return re.sub(r"\s*\([^)]*\)", "", name).split(",")[0].strip().lower()
