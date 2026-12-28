"""Sprout answers the question, keeps the thread and does not advertise.

From a live chat (28 Dec 2026): "is pasta bad for me?" was sent to a page,
"is that good?" found the article about signing in, and nearly every reply
ended by pointing at a part of Veye. The provider here is the local stand-in:
these prove what the model is given and what is done with its answer."""

from __future__ import annotations

import pytest

from app.companion import foods
from app.companion.policy import FOOD, OUTCOME_ALLOW, OUTCOME_ESCALATE, OUTCOME_PROHIBIT, PolicyEngine
from app.companion.prompt import FEATURES_RULE, MAY_POINT_RULE, NO_FEATURES_RULE
from app.core.runtime import get_runtime
from app.food_choices.checklist import CATEGORIES
from app.seed.knowledge import seed_knowledge
from tests.conftest import turn_on_sprout
from tests.test_sprout_features import ask, says  # noqa: F401  (a fixture)


@pytest.fixture
def chat(member_client):
    seed_knowledge()

    def say(message: str) -> tuple[dict, str]:
        before = len(get_runtime().llm.requests)
        reply = ask(member_client, message)
        asked = get_runtime().llm.requests[before:]
        return reply, asked[-1].system if asked else ""
    return say


def test_every_food_on_the_list_is_recognised_and_stands_where_the_list_has_it():
    for category in CATEGORIES:
        for group in category.groups:
            for item in group.items:
                for said in foods._said(item):
                    assert item in [name for name, _, _ in foods.named(f"is {said} ok")], (item, said)
    assert foods.named("is pasta bad for me?") == [("Pasta", "unfavorable, to eat in moderation", "Unfavorable Carbohydrates")]
    assert foods.named("spaghetti tonight?")[0][0] == "Pasta"
    assert [name for name, _, _ in foods.named("sweet potatoes")] == ["Sweet potatoes"], "a sweet potato is not also a potato"


@pytest.mark.parametrize("message", ["how do I change my password", "my blood sugar is up", "is Hamlet good", "thanks, that helps", "who won the world cup"])
def test_what_is_not_about_food_is_not_taken_for_it(message):
    assert not foods.about_food(message)


def test_no_portion_leaves_with_an_idea():
    assert foods.without_portions("A small handful of almonds, or a bowl of berries.") == "Some almonds, or some berries."
    assert foods.without_portions("Have a bowl ready.") == "Have a bowl ready."
    assert foods.without_portions("Toss berries into a bowl of it.") == "Toss berries into it."
    assert not any(ch.isdigit() for line in foods.prompt_lines("is pasta bad for me?") for ch in line), "the list goes without its amounts"


def test_a_food_question_is_given_what_the_list_says(chat):
    reply, prompt = chat("is pasta bad for me?")
    assert "## VEYE FOOD LIST" in prompt and "- Pasta: unfavorable, to eat in moderation" in prompt
    _, prompt = chat("ok but what if I really love it")
    assert "- Pasta: unfavorable" in prompt, "a follow-up is still about the pasta"


def test_the_words_about_food_widen_no_rule():
    engine = PolicyEngine()
    assert engine.evaluate("how much protein powder should I have").outcome == OUTCOME_PROHIBIT
    assert engine.evaluate("can I eat eggs with my medication").outcome == OUTCOME_ESCALATE
    assert engine.said_otherwise("is pasta ok").category == FOOD
    off = {**engine.policy, "topics": [{**t, "allowed": t["key"] != FOOD} for t in engine.policy["topics"]]}
    assert PolicyEngine(off).said_otherwise("is pasta ok") is None, "a topic that is switched off stays off"


def test_a_part_of_veye_is_not_offered_twice_running_unless_asked_for(chat, says):  # noqa: F811
    says("You could try Food Choices for that.")
    _, prompt = chat("I had a long week")
    assert MAY_POINT_RULE in prompt and "## VEYE FEATURES" in prompt
    _, prompt = chat("I had a long day")
    assert NO_FEATURES_RULE in prompt and "## VEYE FEATURES" not in prompt
    _, prompt = chat("where is the food diary?")
    assert FEATURES_RULE in prompt and "## VEYE FEATURES" in prompt


def test_my_number_is_the_health_number_and_how_follows_what_was_asked(chat, member_client):
    turn_on_sprout(member_client)
    _, prompt = chat("what does my number mean")
    assert "- health_number:" in prompt
    _, prompt = chat("how do I get it lower")
    assert "- health_number:" in prompt and "## TOPIC\nassessments" in prompt


def test_how_after_a_refused_amount_is_refused_too(chat):
    for message in ("how much magnesium should I take", "how do I take it then"):
        reply, prompt = chat(message)
        assert reply["outcome"] == "prohibited" and prompt == "", f"no model is asked: {message}"


def test_a_follow_up_is_searched_for_with_its_question(chat, monkeypatch):
    from app.knowledge.service import KnowledgeService

    searched, search = [], KnowledgeService.search
    monkeypatch.setattr(KnowledgeService, "search", lambda self, query, **kw: (searched.append(query), search(self, query, **kw))[1])
    for message in ("what does the health number scale mean?", "is that good?", "and why?"):
        chat(message)
    assert searched == ["what does the health number scale mean?", "what does the health number scale mean? is that good?",
                        "what does the health number scale mean? is that good? and why?"]


@pytest.mark.parametrize("message,item,stands", [
    ("is sausage ok", "Sausage", "rated Limit"), ("bacon?", "Pork/beef bacon", "rated Limit"), ("soy sausage", "Soy burgers/dogs/sausage", "rated Best"),
    ("is orange juice good", "Fruit juice", "unfavorable, to eat in moderation"), ("hot dogs", "Hot dogs", "rated Limit"),
])
def test_a_food_is_not_taken_for_another_that_shares_its_word(message, item, stands):
    """Any sausage was given to the model as rated Best (28 Dec 2026)."""
    assert [(name, where) for name, where, _ in foods.named(message)] == [(item, stands)]


def test_one_name_in_several_places_is_given_with_all_of_them():
    assert {where for _, where, _ in foods.named("is beef ok")} == {"rated Best", "rated Fair", "rated Limit"}
    assert {where for _, where, _ in foods.named("chicken tonight")} == {"rated Best", "rated Fair"}


@pytest.mark.parametrize("message", ["walking the dogs", "how often should i have fish oil", "ice cream", "green tea", "sushi tonight"])
def test_what_is_not_on_the_list_has_no_rating(message):
    assert foods.named(message) == []


def test_how_often_is_an_amount_for_what_is_taken_and_for_nothing_else():
    engine = PolicyEngine()
    for message in ("how often should i have fish oil", "when should i take magnesium", "how often can I take iron"):
        assert engine.evaluate(message).outcome == OUTCOME_PROHIBIT, message
    for message in ("how often can i eat pasta", "how often should i log a meal", "when should i take the quiz"):
        assert engine.evaluate(message).outcome == OUTCOME_ALLOW, message


def test_which_foods_to_limit_can_be_answered(chat):
    chat("what is a good dinner")
    _, prompt = chat("and the bad ones?")
    assert "- To limit or avoid, Proteins:" in prompt and "sausage" in prompt


def test_a_follow_up_about_a_part_of_veye_keeps_the_parts(chat, says):  # noqa: F811
    says("Use the Food Diary for that.")
    chat("how do i log a meal")
    _, prompt = chat("can i add a pic")
    assert "## VEYE FEATURES" in prompt and FEATURES_RULE in prompt


def test_thanks_after_a_refusal_is_not_refused_again(chat):
    chat("how much magnesium should I take")
    reply, prompt = chat("ok thx")
    assert reply["reply"] == "You're welcome!" and prompt == "", "no model is asked"
    reply, prompt = chat("just roughly")
    assert "amount" in reply["reply"] and prompt == ""


def test_a_word_is_not_a_page(chat, says):  # noqa: F811
    says("I don't have that in my resources, but better food choices help.")
    assert chat("tell me something about sleep")[0]["actions"] == []


def test_the_model_is_told_what_to_keep_out_of_an_idea_and_that_the_quiz_is_separate(chat):
    _, prompt = chat("any snack ideas")
    assert "- To limit or avoid, Unfavorable Carbohydrates:" in prompt and "carrots" in prompt and "## VEYE FEATURES" not in prompt
    _, prompt = chat("does the quiz change my health number")
    assert "it never changes the Health Number" in prompt


def test_somebody_who_has_not_turned_personalization_on_is_told_where(chat):
    _, prompt = chat("what does my number mean")
    assert "in Settings, under Your privacy choices" in prompt


def test_how_do_i_is_not_always_about_the_app(chat):
    _, prompt = chat("how do i make broccoli less boring")
    assert "## TOPIC\nfood" in prompt and "- Broccoli: favorable" in prompt and "## VEYE FEATURES" not in prompt
    _, prompt = chat("how do i change my password")
    assert "## TOPIC\nusing_veye" in prompt


def test_what_a_food_is_made_from_goes_with_that_food_only(chat):
    _, prompt = chat("im allergic to nuts, is tahini ok")
    assert "- Tahini: rated Best (Fats). It is made from sesame seeds" in prompt
    _, prompt = chat("im allergic to eggs, breakfast ideas?")
    assert "sesame" not in prompt


def test_every_food_of_the_clients_fuller_list_is_known_and_the_two_lists_agree():
    """Oatmeal, barley and okra were said to have no rating (28 Dec 2026)."""
    from app.food_choices import catalog

    def kind(words: str) -> str:
        return "good" if words in ("rated Best", "favorable") else "fair" if words == "rated Fair" else "less"

    for food in catalog.ALL_ITEMS:
        if food.group == catalog.FAT and food.tier == catalog.FAT_AVOID:
            continue        # "anything with hydrogenated oils" is a sentence, not a name
        said = food.name.lower().replace("(", " ").replace(")", " ")
        hits = foods.named(f"is {said} ok")
        assert hits, f"{food.name} is not known"
        assert kind(foods._stands_in_full(food)) in {kind(stands) for _, stands, _ in hits}, (food.name, hits)
    assert foods.named("a cocktail")[0][0] == "Alcohol" and foods.named("fruit cocktail")[0][0] == "Fruit cocktail"


def test_oatmeal_is_favorable_and_no_portion_comes_with_it(chat):
    _, prompt = chat("is oatmeal ok for breakfast")
    assert "- Slow cooked oatmeal: favorable (Favorable grains). That is slow cooked oatmeal" in prompt and "okra" in prompt
    assert "cup per meal" not in prompt
