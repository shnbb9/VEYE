"""What Veye has, for Sprout to point at.

One list, kept by hand beside the member screens (platform/web/app/app and
components/member/member-nav.ts), used three ways: the prompt tells the model
what exists and what does not; a question in a feature's own words is
recognised as one about using Veye; and the buttons under a reply come from
here and from nowhere else. The model never supplies a button, a name for one
or an address: it writes text, and what a reply may offer is chosen below from
actions the engine already allows (guided_flows/engine.py, ACTION_TYPES).

A screen that gains a feature, or loses one, is changed here in the same commit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.companion.distress import normalise
from app.guided_flows.engine import ACTION_TYPES

READY = "ready"                  # does what its description says
PREPARING = "preparing"          # the page opens; its content is still being added
NOT_YET = "not_yet"              # a member would find nothing to use

MOST_ACTIONS = 2


@dataclass(frozen=True)
class Feature:
    key: str
    name: str
    does: str                    # one line, for the prompt
    words: tuple[str, ...]       # how a member asks for it, whole words
    status: str = READY
    action: tuple[str, str | None] | None = None      # (type, target)
    button: str = ""             # what the button says
    best_after: str | None = None    # another feature that this one builds on

    def as_action(self) -> dict | None:
        if self.action is None or self.status == NOT_YET:
            return None
        kind, target = self.action
        return {"type": kind, "target": target, "label": self.button or f"Open {self.name}"}


CATALOGUE: tuple[Feature, ...] = (
    Feature("intro_guide", "the introduction guide", "a short guided conversation about why the program works and how to begin",
            ("introduction guide", "intro guide", "show me around", "get started", "getting started", "new here", "new to veye", "where to start", "where do i start",
             "where should i start", "how do i start", "how do i begin", "what should i do first", "what do i do first", "first steps?", "take the tour", "a tour"),
            action=("START_FLOW", "first_time_user"), button="Start the introduction"),
    Feature("progress", "My Progress", "every saved assessment and tracker, with its history",
            ("my progress", "progress trackers?", "my results", "past results", "my history", "trackers?"), action=("OPEN_PROGRESS", None)),
    Feature("health_number", "the Health Number assessment", "twelve questions that give a number from 1 to 10, where lower is better; it can be re-taken",
            ("health number",), action=("OPEN_TRACKER", "health_number"), button="Open Health Number"),
    Feature("body_composition", "Body Composition", "BMI and body fat worked out from measurements the member enters",
            ("body composition", "body fat", "bmi"), action=("OPEN_TRACKER", "body_composition")),
    Feature("blood_markers", "Blood Markers", "a place to enter blood test results and see which are in range",
            ("blood markers?", "blood tests?", "blood results?", "lab results?"), action=("OPEN_TRACKER", "blood_markers")),
    Feature("health_assessment", "the Health Assessment", "a longer questionnaire about health and habits",
            ("health assessment", "health questionnaire", "health status report"), action=("OPEN_TRACKER", "health_assessment"), button="Open Health Assessment"),
    Feature("simple_quiz", "the Simple Quiz", "eight yes or no questions, counted by themselves: it never changes the Health Number", ("simple quiz", "the quiz"),
            action=("OPEN_TRACKER", "simple_quiz"), button="Open Simple Quiz"),
    Feature("mood", "the Mood Tracker", "one tap a day for how the member feels, with a calendar and a balance score",
            ("mood tracker", "log my mood", "log a mood", "track my mood", "mood calendar", "check-in", "check in"), action=("OPEN_MOOD", None), button="Open Mood Tracker"),
    Feature("food_choices", "Food Choices", "the member marks the foods they like, in four portals; each food is rated Best, Fair or Limit",
            ("food choices", "choose my foods", "pick my foods", "food lists?", "portals?"), action=("OPEN_FOOD_CHOICES", None)),
    Feature("meal_planning", "Meal Planning", "days of meals the member keeps, changes and puts on a date; they can make one there, or plan one with Sprout in this chat and save it",
            ("meal planning", "meal plans?", "plan my meals", "plan my day", "plan my week", "plan a day", "plan meals", "your days"),
            action=("OPEN_MEAL_PLANNING", None), best_after="food_choices"),
    Feature("food_diary", "the Food Diary", "a record of what the member ate and when, with photos if they like",
            ("food diary", "my diary", "the diary", "log a meal", "log my meals?", "log my food", "log what i ate", "record a meal"),
            action=("OPEN_FOOD_DIARY", None), button="Open Food Diary"),
    Feature("supplements", "Supplements", "general information about supplements; amounts are confirmed by a coach, never by Sprout",
            ("supplements page", "supplements section", "supplements screen"), status=PREPARING, action=("OPEN_SUPPLEMENTS", None)),
    Feature("fitness", "Fitness", "exercise videos, arranged by goal", ("fitness", "workouts?", "exercise videos?", "exercise library"),
            status=PREPARING, action=("OPEN_FITNESS", None)),
    Feature("resources", "Resources", "articles, blogs, lifestyle pieces and biohacks", ("resources page", "resources section", "articles", "blogs?", "biohacks?"),
            status=PREPARING, action=("OPEN_RESOURCES", None)),
    Feature("mindfulness", "Mindfulness", "nothing to use yet", ("mindfulness", "meditations?", "breathing exercises?"), status=NOT_YET),
    Feature("privacy", "Your privacy choices", "in Settings: whether Sprout may use the member's health information, and whether the Veye team may see it",
            ("privacy", "personali[sz]e sprout", "personali[sz]ation", "turn on personal", "my data", "sharing my health", "health data sharing"),
            action=("OPEN_PRIVACY_SETTINGS", None), button="Open privacy choices"),
)
BY_KEY = {feature.key: feature for feature in CATALOGUE}
# Named here because a member asks for them and none of them exists.
NOT_IN_VEYE = ("meals or a plan written by Sprout", "device or wearable syncing", "counting steps", "orders or deliveries", "booking an appointment")

_WORDS = {feature.key: re.compile(r"(?<![a-z0-9])(?:" + "|".join(feature.words) + r")(?![a-z0-9])") for feature in CATALOGUE}
_NAMES = {feature.key: re.compile(r"(?<![a-z0-9])" + re.escape(normalise(feature.name.removeprefix("the "))) + r"(?![a-z0-9])") for feature in CATALOGUE}


# "Is a banana ok before a workout?" says when, and is not about Fitness: it was
# answered with where to look instead of about the banana (staging, 29 Dec 2026).
_WHEN = re.compile(r"\b(?:before|after|during|between|pre|post)[ -](?:(?:a|an|the|my|each|every|our)[ -])?(?:(?:morning|evening|long|hard|big|gym)[ -])?(?:workouts?|exercise|exercising)\b")


def asked_about(question: str) -> list[Feature]:
    """The features a question names, in the order it names them."""
    text = _WHEN.sub(" ", normalise(question))
    found = [(hit.start(), feature) for feature in CATALOGUE if (hit := _WORDS[feature.key].search(text))]
    return [feature for _, feature in sorted(found, key=lambda item: item[0])]


# Names that are ordinary words too: "in my resources" and "better food choices"
# are not a page, and had a button to it (28 Dec 2026).
_EVERYDAY = {key: re.compile(rf"\b{re.escape(BY_KEY[key].name)}\b") for key in ("food_choices", "supplements", "fitness", "resources", "mindfulness")}


def mentioned(reply: str) -> list[Feature]:
    """The features a reply sends the member to, by name."""
    text = normalise(reply)
    found = [(hit.start(), feature) for feature in CATALOGUE if (hit := _NAMES[feature.key].search(text))
             and (feature.key not in _EVERYDAY or _EVERYDAY[feature.key].search(reply))]
    return [feature for _, feature in sorted(found, key=lambda item: item[0])]


def prompt_lines() -> list[str]:
    said = {READY: "", PREPARING: " (the page opens; its content is still being prepared)", NOT_YET: " (NOT AVAILABLE YET: say so, and do not send the member there)"}
    lines = [f"- {feature.name}: {feature.does}{said[feature.status]}"
             + (f" Works best after {BY_KEY[feature.best_after].name}." if feature.best_after else "") for feature in CATALOGUE]
    return lines + [f"- Not part of Veye: {'; '.join(NOT_IN_VEYE)}."]


def allowed(action: dict) -> bool:
    """Is it an action the application knows, exactly as the catalogue has it?"""
    return action.get("type") in ACTION_TYPES and key_of(action) is not None


# What a member could do next, in the order Veye's own FAQ gives: a baseline,
# then the foods, then a day of meals.
FIRST_STEPS = (("has_health_number", "health_number"), ("has_food_choices", "food_choices"), ("has_meal_plan", "meal_planning"), ("has_diary_entry", "food_diary"))


def next_step(done: dict[str, bool]) -> Feature | None:
    return next((BY_KEY[key] for state, key in FIRST_STEPS if state in done and not done[state]), None)


def choose_actions(question: str, reply: str, *, recently: list[str], done: dict[str, bool] | None = None, guide: str | None = None,
                   recommend: bool = True, onboarding: bool = True) -> list[dict]:
    """The buttons for one ordinary answer, two at most.

    What was asked for comes first, then what the reply sends them to. `done`
    is what the member has saved, known only while they let Sprout use it: a
    feature that builds on another is preceded by it, and somebody who asks
    where to begin is offered the step they have not taken. `guide` is where
    they are with the introduction. `recently`: feature keys just offered, so
    that the same button does not follow every reply; asking for it brings it
    back."""
    asked = asked_about(question)
    wanted = list(asked)
    if recommend:
        wanted += [feature for feature in mentioned(reply) if feature.key not in recently]
    chosen: list[Feature] = []
    for feature in wanted:
        if feature.key == "intro_guide":
            if onboarding and guide != "completed":
                chosen.append(feature)
            if onboarding and feature in asked and done is not None and (step := next_step(done)) is not None:
                chosen.append(step)
            continue
        first = BY_KEY.get(feature.best_after or "")
        if onboarding and first is not None and done is not None and done.get("has_food_choices") is False and first not in chosen:
            chosen.append(first)
        chosen.append(feature)
    actions: list[dict] = []
    for feature in dict.fromkeys(chosen):
        action = feature.as_action()
        if action is None:
            continue
        if feature.key == "intro_guide" and guide in ("in_progress", "paused"):
            action = {**action, "label": "Continue the introduction"}
        actions.append(action)
    return actions[:MOST_ACTIONS]


def key_of(action: dict) -> str | None:
    return next((f.key for f in CATALOGUE if f.action == (action.get("type"), action.get("target"))), None)
