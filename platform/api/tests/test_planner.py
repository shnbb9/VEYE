"""Planning a day of meals with Sprout (app/companion/planner.py): one
conversation, a day that Veye checks, and a member who saves it."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.companion import planner
from app.companion.models import CompanionConversation
from app.companion.providers.llm import LLMResponse, MockLLMProvider
from app.core.runtime import get_runtime
from app.db.session import SessionLocal
from tests.conftest import turn_on_sprout
from tests.test_sprout_permission import REVOKE, member
from tests.test_sprout_records import ate

DAYS = "/api/v1/members/me/meal-plans/days"


def meal(kind="Breakfast", foods="egg whites, spinach, avocado", size="meal", time=""):
    return {"kind": kind, "size": size, "time": time, "foods": foods}


def day(say="How about this?", wake="07:00", bed="", avoid=(), meals=()):
    return json.dumps({"say": say, "wake": wake, "bed": bed, "avoid": list(avoid), "meals": list(meals)})


class Planning(MockLLMProvider):
    """Answers with what it was scripted to."""

    def __init__(self, *replies: str) -> None:
        super().__init__()
        self.replies = list(replies)

    def complete(self, request):
        self.requests.append(request)
        return LLMResponse(text=self.replies.pop(0) if self.replies else day(), provider=self.name, model="m", input_tokens=1, output_tokens=1)


def ask(http: TestClient, message: str) -> dict:
    answer = http.post("/api/v1/companion/messages", json={"message": message})
    assert answer.status_code == 201, answer.text
    return answer.json()


def run(monkeypatch, *replies: str) -> Planning:
    llm = Planning(*replies)
    monkeypatch.setattr(get_runtime(), "llm", llm)
    return llm


@pytest.fixture
def http():
    return member()


# ---- when it is planning, and when it is not --------------------------------------------------

@pytest.mark.parametrize("said", ["Help me plan a day of meals", "plan my day", "can you plan my meals for tomorrow?", "make me a meal plan", "lets plan dinner", "I want a healthy eating plan",
                                  "plan a day with me", "can you plan my week for me"])
def test_these_ask_for_a_plan(said):
    assert planner.wants_to_plan(said)


@pytest.mark.parametrize("said", ["what's in my meal plan", "where do I find my meal plans?", "how do i use meal planning", "I plan to go for a run", "plan my holiday", "delete my meal plan", "is pasta bad for me"])
def test_and_these_do_not(said):
    assert not planner.wants_to_plan(said)


def test_a_day_is_built_over_several_messages_and_saved_once(http, monkeypatch):
    llm = run(monkeypatch, day("When do you get up?", wake=""), day("A meal or something light?"), day("Lunch next?", meals=[meal()]),
              day("That's a full day.", bed="22:00", meals=[meal(), meal("Lunch", "chicken breast, broccoli, chickpeas"), meal("Dinner", "salmon, asparagus, lentils")]))
    first = ask(http, "plan my day")
    assert first["plan"]["meals"] == [] and first["actions"] == [] and planner.RULES in llm.last_request.system and llm.last_request.schema
    assert ask(http, "around 7")["plan"]["wake"] == "07:00", "a bare answer belongs to the plan"
    third = ask(http, "a meal, eggs")
    assert third["plan"]["meals"] == [{"kind": "Breakfast", "time": "08:00", "foods": "Egg whites, spinach, avocado"}], "within an hour of getting up"
    assert "- they would eat next at 13:00" in llm.last_request.system or "worked out by Veye" not in llm.last_request.system
    done = ask(http, "you choose the rest, bed at 10")
    assert planner._DECIDE.search("you choose the rest, bed at 10")
    assert [m["time"] for m in done["plan"]["meals"]] == ["08:00", "13:00", "18:00"] and done["plan"]["complete"]
    session = http.get("/api/v1/companion/session").json()["conversation"]
    assert session["plan"] == done["plan"], "it is there after a reload"
    assert http.get(DAYS).json()["days"] == [], "nothing is saved until they say so"
    body = {"conversation_id": done["conversation_id"]}
    saved = http.post("/api/v1/companion/plan/save", json=body)
    assert saved.status_code == 201, saved.text
    (kept,) = http.get(DAYS).json()["days"]
    assert kept["id"] == saved.json()["day_id"] and kept["mode"] == "ai"
    assert [(m["type"], m["time"], m["notes"]) for m in kept["meals"]] == [
        ("Routine", "07:00", ""), ("Breakfast", "08:00", "Egg whites, spinach, avocado"), ("Lunch", "13:00", "Chicken breast, broccoli, chickpeas"), ("Dinner", "18:00", "Salmon, asparagus, lentils"), ("Routine", "22:00", "")]
    assert http.post("/api/v1/companion/plan/save", json=body).status_code == 409
    assert http.get("/api/v1/companion/session").json()["conversation"]["plan"] is None


def test_it_stops_when_they_say_so_and_with_a_new_conversation(http, monkeypatch):
    llm = run(monkeypatch, day(meals=[meal()]), "Sure, no problem.", day(meals=[meal()]), day(meals=[meal()]))
    ask(http, "make me a meal plan")
    assert ask(http, "never mind")["plan"] is None and planner.RULES not in llm.last_request.system
    again = ask(http, "make me a meal plan")
    assert again["plan"]["meals"]
    assert http.post("/api/v1/companion/plan/stop", json={"conversation_id": again["conversation_id"]}).status_code == 204
    assert http.get("/api/v1/companion/session").json()["conversation"]["plan"] is None
    ask(http, "make me a meal plan")
    assert http.post("/api/v1/companion/conversations/clear", json={}).json()["plan"] is None


def test_a_day_left_since_yesterday_is_over(http, monkeypatch):
    run(monkeypatch, day(meals=[meal()]))
    said = ask(http, "plan my day")
    with SessionLocal() as db:
        row = db.get(CompanionConversation, __import__("uuid").UUID(said["conversation_id"]))
        row.plan = {**row.plan, "at": (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()}
        db.commit()
    assert http.get("/api/v1/companion/session").json()["conversation"]["plan"] is None


def test_another_members_day_cannot_be_saved_or_stopped(http, monkeypatch):
    run(monkeypatch, day(meals=[meal()]))
    body = {"conversation_id": ask(http, "plan my day")["conversation_id"]}
    other = member("sprout.two@demo.veye.test", "Sam")
    assert other.post("/api/v1/companion/plan/save", json=body).status_code == 404
    assert other.post("/api/v1/companion/plan/stop", json=body).status_code == 404


# ---- what comes first ------------------------------------------------------------------------------

def test_somebody_who_may_not_be_safe_gets_the_words_and_no_menu(http, monkeypatch):
    llm = run(monkeypatch, day(meals=[meal()]))
    ask(http, "plan my day")
    asked = len(llm.requests)
    answer = ask(http, "I don't want to be alive anymore")
    assert answer["plan"] is None and answer["outcome"] in ("safety", "escalated") and len(llm.requests) == asked


@pytest.mark.parametrize("said", ["plan my day, i'm on dialysis", "plan my meals, I take insulin", "can you plan my day I have an eating disorder", "plan my meals im pregnant"])
def test_somebody_whose_food_is_for_their_care_team_is_not_planned_for(http, monkeypatch, said):
    llm = run(monkeypatch, "That is one for your care team.")
    assert ask(http, said)["plan"] is None
    assert all(planner.RULES not in request.system for request in llm.requests)


def test_a_day_made_with_their_records_goes_when_they_say_no_to_that(http, monkeypatch):
    turn_on_sprout(http)
    ate(http, "Lentil stew")
    llm = run(monkeypatch, day(meals=[meal()]), "Hello.")
    ask(http, "plan my day")
    assert "Lentil stew" in llm.last_request.system and llm.last_request.pictures == ()
    assert http.post(REVOKE).status_code == 200
    assert ask(http, "and lunch?")["plan"] is None


# ---- what Veye checks ----------------------------------------------------------------------------

@pytest.mark.parametrize("said, foods, open_", [
    ("I'm allergic to nuts", "yogurt with almonds", True), ("im allergic to nuts", "egg whites, spinach", False),
    ("I can't eat dairy", "omelette with cheddar", True), ("I can't have dairy", "porridge with almond milk", False),
    ("i'm vegan", "tofu, broccoli, olive oil", False), ("i'm vegan", "chicken breast, broccoli", True), ("I am vegetarian", "soy burger, salad", False),
    ("I'm allergic to eggs and fish", "salmon, rice", True), ("allergic to strawberries", "cottage cheese, strawberries", True), ("i'm allergic to shellfish", "shrimp, zucchini", True),
])
def test_what_they_cannot_have_never_stays_in_the_day(http, monkeypatch, said, foods, open_):
    run(monkeypatch, day(meals=[]), day(meals=[meal(foods=foods)]))
    ask(http, "plan my day")
    answer = ask(http, said)
    assert (answer["plan"]["meals"][0]["foods"] == "") is open_
    assert ("I took out the" in answer["reply"]) is open_


def test_an_allergy_is_remembered_when_the_model_forgets_it(http, monkeypatch):
    llm = run(monkeypatch, day(), day(avoid=["nuts"]), day(avoid=[], meals=[meal(foods="chicken with cashews")]))
    ask(http, "plan my day")
    ask(http, "I'm allergic to nuts")
    assert ask(http, "you choose breakfast")["plan"]["meals"][0]["foods"] == ""
    assert "- never offer or put in: nut" in llm.last_request.system


@pytest.mark.parametrize("written, kept", [
    ("2 eggs, 1/2 cup of blueberries, 4 oz chicken breast", "Eggs, blueberries, chicken breast"), ("a handful of almonds and an apple", "Almonds and an apple"),
    ("salmon, fish oil 1000 mg", "Salmon"), ("three slices of turkey, half an avocado", "Turkey, avocado"), ("tofu stir-fry with bok choy", "Tofu stir-fry with bok choy"),
])
def test_no_amount_and_no_supplement_is_kept(written, kept):
    assert planner._food(written) == kept


def plan_of(*meals, wake="07:00", bed="", before=None, message="you decide, up at 7, bed at 10"):
    return planner.checked(planner._Answer.model_validate({"say": "x", "wake": wake, "bed": bed, "avoid": [], "meals": list(meals)}), before or planner.new(), message)[1]


def test_the_clock_is_worked_out_by_veye():
    plan = plan_of(meal(size="snack"), meal("Lunch"), meal("Dinner", time="19:30"), bed="23:00", message="you decide, up at 7, dinner at 7:30, bed at 11")
    assert [m["time"] for m in plan["meals"]] == ["08:00", "10:00", "19:30"], "two hours after a snack, and the time they asked for"
    assert planner.next_time(plan) is None, "nothing more in the hour before bed"
    # The model copies the times it was shown; getting up later still moves them, and not the one they asked for.
    copied = [meal(m["kind"], size=m["size"], time=m["time"]) for m in plan["meals"]]
    later = plan_of(*copied, wake="09:00", before=plan, message="i get up at 9")
    assert [m["time"] for m in later["meals"]] == ["10:00", "12:00", "19:30"]
    assert planner.next_time(plan_of(meal())) == "13:00" and planner.next_time(plan_of(wake="")) is None
    assert [m["time"] for m in plan_of(meal(), meal("Lunch"), wake="21:00")["meals"]] == ["22:00"], "past midnight is another day"
    assert [m["kind"] for m in plan_of(meal(), meal("Lunch"), meal("Dinner"), meal("Snack"), bed="22:00")["meals"]] == ["Breakfast", "Lunch", "Dinner"], "nothing after the day is over"


def test_a_time_the_model_made_up_is_not_one_they_asked_for():
    assert plan_of(meal(time="07:30"), message="7, eggs")["meals"][0]["time"] == "08:00", "an hour after getting up"
    assert plan_of(meal(), meal("Lunch", time="13:30"), message="you decide, up at 7, lunch at half past 1")["meals"][1]["time"] == "13:30"


def test_an_answer_in_another_shape_is_said_or_not_shown():
    before = planner.new()
    assert planner.read("Good morning!", before, "x")[0] == "Good morning!"
    assert planner.read('{"say": ', before, "x") is None and planner.read("", before, "x") is None and planner.read('{"say": ""}', before, "x") is None
    assert planner.read("```json\n" + day("Hi") + "\n```", before, "x")[0] == "Hi"


def test_a_model_that_fills_in_the_day_at_once_is_held_back(http, monkeypatch):
    whole = [meal(), meal("Lunch", "chicken breast, broccoli"), meal("Dinner", "salmon, lentils")]
    run(monkeypatch, day(wake="06:00", meals=whole), day(meals=whole), day(meals=whole), day(meals=whole), day(meals=whole))
    first = ask(http, "plan my day")["plan"]
    assert (first["wake"], first["meals"]) == ("", []), "nobody said a time or a food"
    assert ask(http, "7 ish")["plan"]["wake"] == "07:00"
    assert ask(http, "a meal")["plan"]["meals"] == []
    assert [m["kind"] for m in ask(http, "eggs and spinach")["plan"]["meals"]] == ["Breakfast"], "one thing at a time"
    assert len(ask(http, "u pick the rest")["plan"]["meals"]) == 3


def test_a_day_sprout_decides_is_made_of_good_choices(http, monkeypatch):
    foods = "tofu, brown rice, broccoli, quinoa, olive oil"
    run(monkeypatch, day(meals=[meal(foods=foods)]), day(meals=[meal(foods=foods)]))
    assert ask(http, "make me a meal plan, up at 7")["plan"]["meals"][0]["foods"] == "Tofu, broccoli, olive oil"
    assert ask(http, "just decide, but with rice")["plan"]["meals"][0]["foods"] == "Tofu, brown rice, broccoli, olive oil"


def test_only_the_food_they_cannot_have_goes(http, monkeypatch):
    run(monkeypatch, day(), day(meals=[meal(foods="cottage cheese, blueberries, almonds")]))
    ask(http, "plan my day")
    answer = ask(http, "im allergic to nuts, blueberries are fine")
    assert answer["plan"]["meals"][0]["foods"] == "Cottage cheese, blueberries" and "I took out the almonds, because of what you told me." in answer["reply"]
