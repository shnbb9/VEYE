"""Give me feedback, in the Food Diary: Sprout's, on what they ate."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import pytest

from app.companion.day_feedback import HARSH_RULE, RULE, comes_back, read
from app.companion.providers.llm import MockLLMProvider
from app.core.runtime import configure_runtime, get_runtime
from app.db.session import SessionLocal
from app.usage.models import AiUsageDay
from tests.test_meal_photos import picture, put_photo
from tests.test_sprout_permission import REVOKE, prompt
from tests.test_sprout_records import DIARY, TODAY, ate, day, known  # noqa: F401 - a fixture

def wrote(worry="none", overall="Your day leans on good protein.", went_well="The eggs are a good choice.", change="Swap the cola for water with lemon.",
          habit="Put some spinach beside the eggs tomorrow.") -> str:
    return json.dumps({"worry": worry, "overall": overall, "went_well": went_well, "change": change, "habit": habit})


SHOWN = ("Your day leans on good protein.\n- **What went well:** The eggs are a good choice.\n- **Worth a change:** Swap the cola for water with lemon.\n"
         "- **A habit to build:** Put some spinach beside the eggs tomorrow.")


class Says(MockLLMProvider):
    def __init__(self, text: str = wrote(), meanwhile=None) -> None:
        super().__init__()
        self.said, self.meanwhile, self.asked = text, meanwhile, 0

    def complete(self, request):
        self.asked += 1
        if self.meanwhile:
            self.meanwhile()
        return replace(super().complete(request), text=self.said)


@pytest.fixture
def says():
    model = Says()
    configure_runtime(llm=model)
    return model


def feedback(http, ago: int = 0) -> dict:
    got = http.post(f"{DIARY}/feedback", params={"date": day(ago)})
    assert got.status_code == 200, got.text
    return got.json()


def test_it_is_about_the_meals_of_that_day_with_all_that_sprout_knows(known, says):  # noqa: F811
    lunch = ate(known, "Eggs, white toast and a cola", time="08:30", feelings=("Tired",))
    assert put_photo(known, lunch, picture((900, 600))).status_code == 200
    got = feedback(known)
    assert (got["source"], got["reason"], got["text"]) == ("sprout", None, SHOWN)
    sent = prompt()
    asked_about = sent.split("## THE DAY THEY ASK ABOUT\n", 1)[1].split("\n## ", 1)[0]
    assert "Eggs, white toast and a cola" in asked_about and "felt Tired before eating" in asked_about and "Cheese sandwich" in asked_about
    assert "salmon" not in asked_about, "that was the day before"
    # The days around it, their results, their moods, Veye's own list and knowledge.
    around = sent.split("## MEMBER CONTEXT\n", 1)[1]
    assert "Baked salmon with broccoli" in around and "health_number: " in around and "up late with the baby" in around
    assert RULE in sent and "## VEYE FOOD LIST" in sent and "- Good choices," in sent and get_runtime().llm.last_request.schema is not None
    assert "comes back, counted by Veye over the last 14 days: nothing on more than one day" in asked_about
    assert len(get_runtime().llm.last_request.pictures) == 1


def test_nothing_of_it_is_kept_or_put_in_the_chat_and_it_is_counted(known, says):  # noqa: F811
    feedback(known)
    assert known.get("/api/v1/companion/session").json()["conversation"]["messages"] == []
    with SessionLocal() as db:
        assert "day_feedback" in {row.purpose for row in db.query(AiUsageDay)}


def test_without_their_yes_it_is_the_short_count_and_no_model_is_asked(known, says):  # noqa: F811
    assert known.post(REVOKE).status_code == 200
    got = feedback(known)
    assert (got["source"], got["reason"]) == ("count", "off") and got["text"].startswith("You logged 1 meal for this day.") and says.asked == 0


def test_a_no_while_it_is_being_written_is_a_no(known):  # noqa: F811
    model = Says(meanwhile=lambda: known.post(REVOKE))
    configure_runtime(llm=model)
    assert (feedback(known)["reason"], model.asked) == ("off", 1)


def test_a_day_before_the_last_fourteen_is_not_read(known, says):  # noqa: F811
    ate(known, "An older dinner", ago=20)
    assert feedback(known, 20)["reason"] == "older" and says.asked == 0
    assert known.post(f"{DIARY}/feedback", params={"date": (TODAY - timedelta(days=5)).isoformat()}).json()["reason"] is None, "nothing was logged"


@pytest.mark.parametrize("bad", [wrote(change="Take 500 mg of magnesium with it."), wrote(overall="You have diabetes, so leave the toast."), "", "Nice day!", wrote(went_well="", change="", habit="")])
def test_what_may_not_be_said_is_not_shown(known, bad):  # noqa: F811
    configure_runtime(llm=Says(bad))
    got = feedback(known)
    assert (got["source"], got["reason"]) == ("count", "unavailable") and "magnesium" not in got["text"] and "diabetes" not in got["text"]


def test_a_model_that_fails_leaves_the_count(known):  # noqa: F811
    def fail():
        raise TimeoutError("too slow")
    configure_runtime(llm=Says(meanwhile=fail))
    assert feedback(known)["reason"] == "unavailable"


def test_somebody_who_may_not_be_safe_gets_no_word_about_food(known, says, admin_client):  # noqa: F811
    ate(known, "toast", note="i want to die", time="20:00")
    got = feedback(known)
    assert got["source"] == "safety" and "someone you trust" in got["text"] and "toast" not in got["text"] and says.asked == 0
    assert "marked this conversation" not in got["text"], "nobody was told, and it does not say so"
    says.said = wrote(worry="not safe")
    assert feedback(known, 1)["source"] == "safety" and says.asked == 1


def test_it_is_only_ever_their_own_day(known, says):  # noqa: F811
    from tests.test_sprout_permission import member
    other = member(email="somebody.else@demo.veye.test")
    assert feedback(other)["text"].startswith("Nothing is logged") and says.asked == 0


# ---- what comes back is counted, never guessed ------------------------------------------------

def days(*eaten: str) -> list[tuple[date, str]]:
    return [(TODAY - timedelta(days=ago), words) for ago, words in enumerate(eaten)]


def test_what_comes_back_is_counted_by_day_with_the_sweet_first():
    back, logged = comes_back([*days("2 eggs, white toast and a cola", "White toast, cola", "eggs, burger, fries, Cola", "salmon and broccoli"), (TODAY, "pizza and a cola")])
    assert (back, logged) == ([("cola", 3), ("toast", 2), ("egg", 2)], 4)
    assert comes_back(days("chips", "grilled salmon", "a small bowl of lentils")) == ([], 3)
    assert comes_back(days("caf\u00e9 con dos donas", "donas y leche"))[0] == [("dona", 2)]


@pytest.mark.parametrize("habit,kept", [
    ("Cola turns up on 3 of the 4 days, so have water with lemon at dinner.", True), ("Cola turns up on three of these days.", True),
    ("Cola turns up on two of these days.", False), ("Chips turn up on three of these days.", False), ("You often have chips.", False),
    ("Have water with lemon at dinner tomorrow.", True)])
def test_how_often_is_only_said_as_it_was_counted(habit, kept):
    text = read(wrote(habit=habit), [("cola", 3)], 4)[1]
    assert (habit in text) is kept and ("A habit to build" in text) is kept


def test_nothing_comes_back_and_nothing_of_how_often_is_said():
    text = read(wrote(habit="Chips turn up most days. Keep some almonds near you tomorrow afternoon."), [], 1)[1]
    assert "most days" not in text and "Keep some almonds near you tomorrow afternoon." in text


def test_a_meal_is_spoken_of_in_their_words_and_not_in_those_of_the_list(known, says):  # noqa: F811
    ate(known, "Grilled chicken salad with olive oil and a cola", time="12:45")
    assert feedback(known)["source"] == "sprout"
    sent = prompt()
    assert "- chicken: it depends on the kind, a good choice or fine now and then." in sent and "- cola: one to have less often." in sent
    assert "chicken breast," not in sent and "extra virgin" not in sent and "turkey breast" in sent, "a fuller name for what they had is not theirs"
    assert "skinless" not in sent and "extra light" not in sent and ": rated" not in sent


def test_somebody_harsh_about_themselves_is_met_kindly_and_nobody_else_is_told_so(known, says):  # noqa: F811
    feedback(known)
    assert HARSH_RULE not in prompt()
    ate(known, "a whole tub of ice cream", note="i am disgusting", time="21:00")
    feedback(known)
    assert HARSH_RULE in prompt()
    assert "Make water with lemon your daily drink." in read(wrote(habit="Make water with lemon your daily drink."), [], 1)[1], "advice is not a count"
