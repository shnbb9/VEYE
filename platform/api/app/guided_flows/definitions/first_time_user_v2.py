"""First-Time User, version 2: version 1 with a HOW TO that goes somewhere.

Every word of Cara's (copy_origin "client") is version 1's own, taken from it
and not copied here, so the two cannot drift. What changes is the part that was
never written: version 1 ends by saying that meal planning is not connected,
and it has been since Food Choices and Meal Planning were built. This leads
through those screens, and a question on the way is answered by Sprout with the
step kept.

It is NOT Cara's HOW TO teaching. Her document stops at "go to the HOW TO
section", so the lines below are connective wording about where things are
(copy_origin "derived"): what to press, and in what order. They say nothing
about what to eat or how much. They need her yes, and so this version is
inserted as a Draft wherever version 1 is Active: members see it when an
administrator activates it, under Companion Settings, Guided Experiences."""

from __future__ import annotations

from copy import deepcopy

from app.guided_flows.definitions.first_time_user import DEFINITION as V1

REF = "260627  Intro Decision Tree.docx ¶005, 013"


def _step(text: str, *choices: tuple[str, str, str]) -> dict:
    return {"type": "AI_TASK", "section": "how_to", "text": text, "source_ref": REF, "copy_origin": "derived", "task": "how_to_meal_planning",
            "choices": [{"key": key, "label": label, "next": to} for key, label, to in choices]}


def _open(text: str, action: str, to: str) -> dict:
    return {"type": "NAVIGATION", "section": "how_to", "text": text, "source_ref": REF, "copy_origin": "derived", "action": {"type": action}, "next": to}


FOODS = ("open_food_choices", "Open Food Choices", "how_to_nav")
MEALS = ("open_meal_planning", "Open Meal Planning", "how_to_meals_nav")
DIARY = ("open_food_diary", "Open the Food Diary", "how_to_diary_nav")
FINISH = ("finish", "Finish for now", "done")

HOW_TO = {
    "how_to": {"type": "CHECK_MEMBER_STATE", "section": "how_to", "source_ref": REF, "copy_origin": "derived",
               "check": {"state": "has_food_choices", "if_true": "how_to_plan", "if_false": "how_to_foods"}},
    "how_to_foods": _step(
        "The “how to” has three parts, at your own pace: choose your foods, put them into a day of meals, then keep a food diary. "
        "It starts in Food Choices, where you mark the foods you commonly eat in four groups: Proteins, Fats, Favorable Carbohydrates and "
        "Unfavorable Carbohydrates. Shall we begin there? You can also type a question first.",
        FOODS, MEALS, FINISH),
    "how_to_plan": _step(
        "You have already saved some food choices, so the next part of the “how to” is Meal Planning. You can create a day yourself, meal by meal, "
        "or copy one of the sample days and change it. You build the day, and you can type a question to me first.",
        MEALS, ("open_food_choices", "Change my Food Choices", "how_to_nav"), FINISH),
    "how_to_nav": _open("Opening Food Choices for you. Come back to me when you have marked your foods.", "OPEN_FOOD_CHOICES", "how_to_after_foods"),
    "how_to_after_foods": _step(
        "Welcome back. When your foods are marked, Meal Planning is next: create a day, give each meal a time, and write in the foods you chose. "
        "Where would you like to go?",
        MEALS, ("open_food_choices", "Back to Food Choices", "how_to_nav"), FINISH),
    "how_to_meals_nav": _open("Opening Meal Planning for you. Come back to me when you have a day saved.", "OPEN_MEAL_PLANNING", "how_to_after_meals"),
    "how_to_after_meals": _step(
        "Welcome back. Once a day is saved you can assign it to a date and use it again. After that, the Food Diary is where you write down what you ate "
        "and how you felt. Where would you like to go?",
        DIARY, ("open_meal_planning", "Back to Meal Planning", "how_to_meals_nav"), FINISH),
    "how_to_diary_nav": _open("Opening the Food Diary for you.", "OPEN_FOOD_DIARY", "done"),
}


def _definition() -> dict:
    data = deepcopy(V1)
    data["version"] = 2
    # Whoever is in the middle of version 1 goes on in this one: every step has
    # the same name, and what version 1 says at the how-to is a note to ourselves
    # that members were shown (tester, 31 Dec 2026).
    data["continues"] = [1]
    data["description"] = ("Cara’s Intro Decision Tree: WHY TO Basics, WHY TO Advanced science and Tips, word for word as in version 1. "
                           "HOW TO now leads through Food Choices, Meal Planning and the Food Diary.")
    data["content_meta"]["note"] += " The HOW TO steps are connective wording for Cara to confirm; they give no nutritional advice."
    for section in data["sections"]:
        if section["key"] == "how_to":
            section["title"], section["kind"] = "HOW TO — Food Choices and Meal Planning", "deterministic"
    for key in ("how_to", "how_to_nav"):
        del data["nodes"][key]
    data["nodes"].update(deepcopy(HOW_TO))
    return data


DEFINITION = _definition()
