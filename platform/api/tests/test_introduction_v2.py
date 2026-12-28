"""The introduction's HOW TO, version 2: through Food Choices, Meal Planning and
the Food Diary, with Sprout answering on the way. Inserted as a Draft; these
tests activate it as an administrator would."""

from __future__ import annotations

import pytest

from app.db.session import SessionLocal
from app.food_choices import checklist
from app.guided_flows.catalog import ensure_builtin_flows
from app.guided_flows.definitions.first_time_user import DEFINITION as V1
from app.guided_flows.definitions.first_time_user_v2 import DEFINITION as V2, HOW_TO
from app.guided_flows.models import GuidedFlow
from app.guided_flows.service import activate_flow
from app.seed.knowledge import seed_knowledge

FT = "/api/v1/companion/guided-flows/first_time_user"


@pytest.fixture
def introduced(member_client):
    seed_knowledge()
    with SessionLocal() as db:
        ensure_builtin_flows(db)
        activate_flow(db, db.query(GuidedFlow).filter(GuidedFlow.key == "first_time_user", GuidedFlow.version == 2).one(), by="Cara")
        db.commit()
    assert member_client.post(f"{FT}/start").json()["flow_version"] == 2
    return member_client


def answer(member, **payload) -> dict:
    answered = member.post(f"{FT}/answer", json=payload)
    assert answered.status_code == 200, answered.text
    return answered.json()


def test_every_word_of_caras_is_version_ones():
    kept = {key: node for key, node in V2["nodes"].items() if key not in HOW_TO}
    assert kept == {key: node for key, node in V1["nodes"].items() if key not in ("how_to", "how_to_nav")}
    assert {node["copy_origin"] for node in HOW_TO.values()} == {"derived"}, "nothing new is passed off as hers"
    assert V1["version"] == 1 and "not connected" in V1["nodes"]["how_to"]["text"], "version 1 is as it was published"


def test_nothing_new_gives_an_amount_or_advice_about_a_condition():
    from app.companion.policy import OUTCOME_ESCALATE, PolicyEngine
    from app.companion.safety import gives_medical_direction, states_dosage

    for node in HOW_TO.values():
        text = node.get("text", "")
        assert not states_dosage(text) and not gives_medical_direction(text) and PolicyEngine().evaluate(text).outcome != OUTCOME_ESCALATE


def test_the_how_to_leads_through_the_three_screens_and_comes_back(introduced):
    step = answer(introduced, choice="how_to")
    assert step["node"]["id"] == "how_to_foods" and "not yet" not in step["section_title"]
    step = answer(introduced, choice="open_food_choices")
    assert step["actions"] == [{"type": "OPEN_FOOD_CHOICES", "target": None}] and step["node"]["id"] == "how_to_after_foods"
    # They went to choose their foods. The guide is where they left it.
    back = introduced.post(f"{FT}/start").json()
    assert back["node"]["id"] == "how_to_after_foods" and back["actions"] == []
    step = answer(introduced, choice="open_meal_planning")
    assert step["actions"] == [{"type": "OPEN_MEAL_PLANNING", "target": None}] and step["node"]["id"] == "how_to_after_meals"
    step = answer(introduced, choice="open_food_diary")
    assert step["actions"] == [{"type": "OPEN_FOOD_DIARY", "target": None}] and step["status"] == "completed"


def test_somebody_who_has_chosen_foods_is_taken_to_meal_planning(introduced):
    foods = "/api/v1/members/me/food-choices/checklist"
    category = next(iter(checklist.ORDER))
    food = introduced.get(f"{foods}/catalog").json()
    name = next(c["groups"][0]["items"][0] for c in food["categories"] if c["key"] == category)
    assert introduced.put(foods, json={"selections": {category: [name]}}).status_code == 200
    assert answer(introduced, choice="how_to")["node"]["id"] == "how_to_plan"


@pytest.mark.parametrize("question", ["How do I use the Veye site?", "tell me about food choices", "I do not know how to set up my meals yet"])
def test_a_question_at_the_how_to_is_answered_and_the_step_waits(introduced, question):
    answer(introduced, choice="how_to")
    step = answer(introduced, text=question)
    assert step["reply"]["outcome"] == "answered" and step["reply"]["sources"] and step["actions"] == []
    assert step["node"]["id"] == "how_to_foods" and step["clarification"] is None


def test_naming_an_option_picks_it(introduced):
    answer(introduced, choice="how_to")
    assert answer(introduced, text="Open Food Choices")["node"]["id"] == "how_to_after_foods"


def test_a_choice_of_caras_still_asks_for_one_of_its_options(introduced):
    """Only the open steps are open."""
    step = answer(introduced, text="purple")
    assert step["reply"] is None and step["clarification"] and step["node"]["id"] == "intro"


def test_a_question_at_a_choice_is_answered_and_the_step_waits(introduced):
    """"What is body fat?" at a yes or no was met with "please choose one of the
    options" (staging, 29 Dec 2026)."""
    before = answer(introduced, text="purple")
    step = answer(introduced, text="What is a Health Number?")
    assert step["reply"]["outcome"] == "answered" and step["clarification"] is None
    assert (step["node"]["id"], step["steps_taken"]) == ("intro", before["steps_taken"])


@pytest.mark.parametrize("said, asks", [("what is body fat?", True), ("Why do you need that", True), ("is that safe?", True), ("yes", False), ("maybe later", False),
                                        ("i think so", False), ("what a lovely day", False), ("purple", False)])
def test_what_plainly_asks(said, asks):
    from app.guided_flows.interpreter import plainly_asks

    assert plainly_asks(said) is asks
