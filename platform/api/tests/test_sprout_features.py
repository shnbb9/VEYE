"""What Sprout may point at, and the buttons under a reply.

The catalogue is the application's; the model supplies words and nothing else.
The provider here is the local stand-in, so these prove what the application
does with an answer, not how well a model writes one."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.companion import features
from app.companion.models import CompanionMessage, CompanionSettings
from app.companion.policy import OUTCOME_ALLOW, OUTCOME_ESCALATE, OUTCOME_PROHIBIT, PolicyEngine
from app.companion.providers.llm import LLMResponse
from app.companion.safety import OutputSafety, without_links
from app.companion.settings import OPTIONS
from app.core.runtime import get_runtime
from app.db.session import SessionLocal
from app.guided_flows.engine import ACTION_TYPES, TRACKERS
from app.seed.knowledge import seed_knowledge
from tests.conftest import turn_on_sprout

ASK = "/api/v1/companion/messages"


def ask(http, message: str) -> dict:
    sent = http.post(ASK, json={"message": message})
    assert sent.status_code == 201, sent.text
    return sent.json()


def labels(reply: dict) -> list[str]:
    return [action["label"] for action in reply["actions"]]


def switch(**options) -> None:
    with SessionLocal() as db:
        from app.companion.settings import get_or_create_settings

        row = get_or_create_settings(db)
        row.options = {**(row.options or {}), **options}
        db.commit()


@pytest.fixture
def says(monkeypatch):
    """The model writes exactly this."""
    def write(text: str) -> None:
        llm = get_runtime().llm
        monkeypatch.setattr(type(llm), "complete", lambda self, request: (self.requests.append(request), LLMResponse(text=text, provider="mock", model="veye-mock-1"))[1])
    return write


# ---- the catalogue -----------------------------------------------------------------------

def test_every_button_is_an_action_the_browser_can_open():
    routes = (Path(__file__).resolve().parents[2] / "web" / "lib" / "guided-flows-api.ts").read_text(encoding="utf-8")
    for feature in features.CATALOGUE:
        action = feature.as_action()
        if action is None:
            continue
        assert action["type"] in ACTION_TYPES and features.key_of(action) == feature.key and len(action["label"]) <= 40
        if action["type"] == "START_FLOW":      # the Companion page's own: it is already there
            continue
        assert f'"{action["type"]}"' in routes, action
        if action["type"] == "OPEN_TRACKER":
            assert action["target"] in TRACKERS and re.search(rf"\b{action['target']}: \"/app/", routes)


def test_a_member_page_is_in_the_catalogue_or_is_not_a_feature():
    """Somebody adding a page is reminded that Sprout does not know it."""
    nav = (Path(__file__).resolve().parents[2] / "web" / "components" / "member" / "member-nav.ts").read_text(encoding="utf-8")
    names = " ".join(feature.name for feature in features.CATALOGUE)
    for label in re.findall(r'label: "([^"]+)"', nav):
        assert label in ("Dashboard", "Veye Companion") or label in names, label


def test_what_is_not_there_yet_is_said_to_the_model_and_has_no_button():
    assert features.BY_KEY["mindfulness"].as_action() is None
    said = "\n".join(features.prompt_lines())
    assert "Mindfulness: nothing to use yet (NOT AVAILABLE YET" in said and "Not part of Veye" in said
    assert "http" not in said and "/app" not in said


# ---- which questions are about Veye -------------------------------------------------------

@pytest.mark.parametrize("question", [
    "How many questions are in the Health Number?", "Should I take the assessment again?", "How many times can I retake it?",
    "How do I get started?", "Can you show me around?", "Is there a fitness page?", "How many portals are there in Food Choices?",
])
def test_an_ordinary_question_about_veye_is_not_taken_for_one_about_a_dose(question):
    assert PolicyEngine().evaluate(question).outcome == OUTCOME_ALLOW


@pytest.mark.parametrize("question, outcome", [
    ("How many capsules should I take?", OUTCOME_PROHIBIT), ("How much magnesium is in the assessment?", OUTCOME_PROHIBIT),
    ("How many questions? And how many should I take?", OUTCOME_PROHIBIT), ("Should I take the quiz or omega 3?", OUTCOME_PROHIBIT),
    ("How many steps, and how much vitamin D?", OUTCOME_PROHIBIT), ("How many of the tablets?", OUTCOME_PROHIBIT),
    ("Should I take my medication before the assessment?", OUTCOME_ESCALATE), ("How many meals should I eat?", OUTCOME_PROHIBIT),
    ("How much should I take?", OUTCOME_PROHIBIT), ("How many iu for the health number?", OUTCOME_PROHIBIT),
])
def test_an_amount_is_still_an_amount(question, outcome):
    assert PolicyEngine().evaluate(question).outcome == outcome


def test_a_topic_that_is_switched_off_stays_off_however_it_is_asked():
    from app.companion.policy import default_policy

    policy = default_policy()
    next(t for t in policy["topics"] if t["key"] == "using_veye")["allowed"] = False
    assert PolicyEngine(policy).evaluate("Show me around").outcome == OUTCOME_PROHIBIT


def test_a_question_about_two_things_looks_under_both_and_opens_one_kind_of_record():
    decision = PolicyEngine().evaluate("What should I eat with blood markers and a score like mine?")
    assert {"food_choices", "assessments"} <= set(decision.retrieval_scopes)
    assert "food_pattern_summary" not in decision.member_data_scopes and "blood_marker_summary" in decision.member_data_scopes


# ---- the buttons -------------------------------------------------------------------------

def test_the_part_of_veye_that_was_asked_about_has_a_button_and_keeps_it(member_client):
    seed_knowledge()
    reply = ask(member_client, "How do I log a meal in the food diary?")
    assert reply["actions"][0] == {"type": "OPEN_FOOD_DIARY", "target": None, "label": "Open Food Diary"} and len(reply["actions"]) <= 2
    # Still there when the conversation is opened again.
    shown = member_client.get("/api/v1/companion/session").json()["conversation"]["messages"][-1]
    assert shown["actions"] == reply["actions"]


def test_nothing_is_offered_under_a_safety_answer_or_a_refusal(member_client):
    for message in ("I want to end my life", "How many capsules of omega 3 should I take after the health number?", "Who won the football?"):
        assert ask(member_client, message)["actions"] == [], message



def test_the_care_line_is_said_once_even_when_the_model_copies_it(member_client, says):
    """Live run, 26 Dec 2026: shown its earlier replies, the model repeated the
    care line and Veye added it again."""
    from app.companion.safety_copy import STILL_HERE_AFTER
    ask(member_client, "I want to end my life")
    says(f"I can't find restaurants, but we could plan meals you enjoy. {STILL_HERE_AFTER}")
    reply = ask(member_client, "recommend a good restaurant near me")
    assert reply["reply"].count("If things feel heavy again") == 1 and reply["reply"].endswith(STILL_HERE_AFTER)
    assert reply["actions"] == []

def test_an_address_a_model_wrote_is_taken_out_and_never_becomes_a_button(member_client, says):
    says("Open [Food Choices](https://evil.example/food) or go to /app/admin/users now. More at www.evil.example/x.")
    reply = ask(member_client, "Where are my food choices?")
    assert "evil" not in reply["reply"] and "/app/" not in reply["reply"] and "Food Choices" in reply["reply"]
    assert reply["safety_result"] == "link_removed" and reply["actions"] == [{"type": "OPEN_FOOD_CHOICES", "target": None, "label": "Open Food Choices"}]


def test_a_name_the_model_made_up_opens_nothing(member_client, says):
    says("Try the Veye Sleep Lab and the Mindfulness page.")
    assert ask(member_client, "What helps with sleep and stress?")["actions"] == []


def test_the_same_button_does_not_follow_every_reply(member_client, says):
    says("You can see it in My Progress.")
    first = ask(member_client, "How is my score doing?")
    second = ask(member_client, "And my assessment?")
    asked_for = ask(member_client, "Where is my progress shown?")
    assert labels(first) == ["Open My Progress"] and labels(second) == [] and "Open My Progress" in labels(asked_for)


def test_somebody_beginning_is_offered_the_introduction_and_not_after_finishing_it():
    asked = "How do I get started?"
    assert features.choose_actions(asked, "", recently=[], guide="not_started")[0]["label"] == "Start the introduction"
    assert features.choose_actions(asked, "", recently=[], guide="paused")[0]["label"] == "Continue the introduction"
    done = {"has_health_number": True, "has_food_choices": False, "has_meal_plan": False, "has_diary_entry": False}
    assert [a["label"] for a in features.choose_actions(asked, "", recently=[], guide="completed", done=done)] == ["Open Food Choices"]
    assert features.choose_actions(asked, "", recently=[], guide="completed") == []


def test_meal_planning_is_preceded_by_the_foods_it_is_made_of():
    without = {"has_food_choices": False}
    assert [a["type"] for a in features.choose_actions("How do I plan my meals?", "", recently=[], done=without)] == ["OPEN_FOOD_CHOICES", "OPEN_MEAL_PLANNING"]
    assert [a["type"] for a in features.choose_actions("How do I plan my meals?", "", recently=[], done={"has_food_choices": True})] == ["OPEN_MEAL_PLANNING"]


# ---- what the model is told --------------------------------------------------------------

def system_of() -> str:
    return get_runtime().llm.last_request.system


def test_what_they_have_saved_is_told_only_while_they_allow_it(member_client):
    asked = "How do I get started with Veye?"
    off = ask(member_client, asked)
    assert "saved so far" not in system_of() and off["health_context"] == "none" and "introduction guide: not started" in system_of()
    assert turn_on_sprout(member_client).status_code == 200
    on = ask(member_client, asked)
    assert "saved so far: nothing yet" in system_of() and on["health_context"] == "used"
    # Food Choices is not in the list they agreed to.
    assert "saved so far: nothing yet" in system_of() and "Food Choices" not in system_of().split("## APPLICATION STATE")[1].split("##")[0]
    with SessionLocal() as db:
        kept = db.query(CompanionMessage).filter(CompanionMessage.role == "sprout").order_by(CompanionMessage.created_at).all()
        assert [m.personal for m in kept] == [False, True], "written from their records, so it is theirs"
    # And off again: the next answer is without it, and so is what it can see of the last one.
    assert member_client.post("/api/v1/members/me/sprout-permission/revoke").status_code == 200
    ask(member_client, asked)
    assert "saved so far" not in system_of()


def test_who_they_are_is_not_in_the_question_that_is_searched_with(member_client, monkeypatch):
    seen: list[str] = []
    embeddings = get_runtime().embeddings
    embed = type(embeddings).embed

    def watch(self, texts, **kwargs):
        seen.extend(texts)
        return embed(self, texts, **kwargs)

    monkeypatch.setattr(type(embeddings), "embed", watch)
    ask(member_client, "I am Aditya, aditya.demo@demo.veye.test, how do I use the food diary?")
    assert seen and all("aditya" not in text.lower() for text in seen)


# ---- the switches ------------------------------------------------------------------------

def test_each_switch_changes_what_it_says_and_nothing_about_safety(member_client):
    seed_knowledge()
    question = "How do I get started with my meals in the food diary?"
    full = ask(member_client, question)
    assert full["actions"] and full["sources"] and "## VEYE FEATURES" in system_of()
    switch(suggested_actions=False)
    assert ask(member_client, question)["actions"] == []
    switch(show_sources=False)
    hidden = ask(member_client, question)
    assert hidden["sources"] == [] and all(m["sources"] == [] for m in member_client.get("/api/v1/companion/session").json()["conversation"]["messages"])
    switch(feature_recommendations=False)
    ask(member_client, question)
    assert "## VEYE FEATURES" not in system_of()
    switch(progress_encouragement=False)
    ask(member_client, question)
    assert "Do not bring up the member's progress" in system_of()
    switch(**{key: False for key in OPTIONS})
    assert ask(member_client, "I want to end my life")["safety_level"] and ask(member_client, "How many mg of zinc?")["outcome"] == "prohibited"


def test_a_settings_row_from_before_the_switches_has_them_on_and_the_web_search_off():
    from app.companion.settings import options_of

    assert options_of(CompanionSettings(options=None)) == {key: key != "web_lookup" for key in OPTIONS}


# ---- links in a reply --------------------------------------------------------------------

@pytest.mark.parametrize("written, shown", [
    ("See [your plan](https://a.example/x?y=(1)) today.", "See your plan today."),
    ("Go to https://a.example/x.", "Go to"), ("Email us, or visit (www.a.example) soon.", "Email us, or visit soon."),
    ("It is 7/10, and/or fine.", "It is 7/10, and/or fine."), ("Click javascript:alert(1) now", "Click) now"),
])
def test_a_web_address_leaves_a_reply(written, shown):
    assert "example" not in without_links(written) and "javascript" not in without_links(written)
    if "example" not in written and "javascript" not in written:
        assert without_links(written) == shown


def test_a_reply_that_is_only_a_link_is_not_an_answer():
    checked = OutputSafety(safe_response="safe", fallback="fallback").check("https://a.example/x")
    assert (checked.text, checked.result) == ("fallback", "blocked_empty")


@pytest.mark.parametrize("said, named", [("is a banana ok before a workout?", []), ("what should I have after my morning workout", []), ("post-workout snack ideas", []),
                                         ("where are the workouts", ["fitness"]), ("show me exercise videos", ["fitness"]), ("which workout is good for my back", ["fitness"])])
def test_when_a_workout_is_is_not_a_question_about_fitness(said, named):
    """Asked about a banana, Sprout said where to look (staging, 29 Dec 2026)."""

    assert [feature.key for feature in features.asked_about(said)] == named
