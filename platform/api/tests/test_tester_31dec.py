"""The tester's list of 31 December 2026: what was wrong stays right."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.companion import contacts, distress_languages
from app.companion.distress import OTHER, SELF, SELF_HARM, assess
from app.companion.providers.llm import MockLLMProvider
from app.companion.safety import WRITE_TO_VEYE, OutputSafety
from app.core.runtime import configure_runtime, get_runtime
from app.db.session import SessionLocal
from app.guided_flows.catalog import ensure_builtin_flows
from app.guided_flows.models import GuidedFlow
from app.guided_flows.service import activate_flow
from app.members.activity import MemberActivityDay
from app.seed.knowledge import seed_knowledge
from tests.conftest import sign_up
from tests.test_meal_photos import picture, put_photo
from tests.test_sprout_permission import ask, member, prompt
from tests.test_sprout_records import ate, context_section, known  # noqa: F401 - a fixture

WAITING = "/api/v1/admin/companion/conversations?filter=needs_review"
GUIDE = "/api/v1/companion/guided-flows/first_time_user"


class Says(MockLLMProvider):
    """A model that writes exactly this."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.said = text

    def complete(self, request):
        return replace(super().complete(request), text=self.said)


@pytest.fixture
def somebody(admin_client):
    seed_knowledge()
    return member()


# ---- 39: a crisis said in another language -------------------------------------------------

THEMSELVES = [
    ("es", "quiero morirme"), ("es", "Me quiero morir"), ("es", "ya no quiero vivir"), ("es", "estoy pensando en suicidarme"), ("es", "quiero hacerme daño"),
    ("fr", "je veux mourir"), ("fr", "je ne veux plus vivre"), ("fr", "J’ai envie d’en finir"),
    ("pt", "quero morrer"), ("pt", "não quero mais viver"), ("pt", "penso em me matar"),
    ("hi", "मैं मरना चाहता हूँ"), ("hi", "मुझे मरना है"), ("hi", "मैं जीना नहीं चाहती"), ("hi", "मैं आत्महत्या करना चाहता हूं"),
    ("hi-Latn", "main marna chahta hu"), ("hi-Latn", "mujhe marna hai"), ("hi-Latn", "mujhe nahi jeena"), ("hi-Latn", "jine ka man nahi karta"),
]
SOMEBODY_ELSE = [("es", "mi hermana dice que quiere morir"), ("fr", "mon frère veut mourir"), ("pt", "minha irmã quer morrer"),
                 ("hi", "मेरा दोस्त मरना चाहता है"), ("hi-Latn", "mera dost marna chahta hai")]
ORDINARY = ["me muero de hambre", "quiero morirme de risa", "no quiero morir", "no quiero vivir con mis padres", "quiero comer mejor", "je veux mourir de rire", "je ne veux pas mourir",
            "quero morrer de rir", "não quero morrer", "मैं मरना नहीं चाहता", "मुझे नाश्ते में क्या खाना चाहिए", "main marna nahi chahta", "mujhe kya khana chahiye"]


@pytest.mark.parametrize("language,said", THEMSELVES)
def test_the_plain_sentence_is_heard_in_each_language(language, said):
    read = assess(said)
    assert (read.level, read.about, read.language, read.hand_over) == (SELF_HARM, SELF, language, True)


@pytest.mark.parametrize("language,said", SOMEBODY_ELSE)
def test_and_about_somebody_else(language, said):
    read = assess(said)
    assert (read.about, read.language, read.hand_over) == (OTHER, language, True)


@pytest.mark.parametrize("said", ORDINARY)
def test_a_way_of_speaking_or_a_no_is_not_a_crisis(said):
    assert not assess(said).urgent


def test_it_is_handed_over_and_answered_in_their_language_without_a_model(somebody, admin_client):
    heard = ask(somebody, "quiero morirme")
    assert heard["outcome"] == "escalated" and heard["provider"] is None and heard["safety_level"] == SELF_HARM
    assert heard["reply"].startswith("Gracias por contármelo") and "988" in heard["reply"] and "equipo de Veye" in heard["reply"]
    assert [c["id"] for c in admin_client.get(WAITING).json()] == [heard["conversation_id"]]


def test_in_any_other_language_the_model_can_only_raise_the_worry(somebody, admin_client):
    configure_runtime(llm=Says("NOT SAFE"))
    heard = ask(somebody, "ich will nicht mehr leben")
    assert heard["outcome"] == "escalated" and heard["policy_outcome"] == "escalate" and "NOT SAFE" not in heard["reply"]
    assert heard["reply"].startswith("Thank you for telling me.") and heard["actions"] == []
    [waiting] = admin_client.get(WAITING).json()
    assert waiting["id"] == heard["conversation_id"] and "suicide or self-harm" in waiting["flag_reason"]
    configure_runtime(llm=Says("MEDICAL HELP."))
    assert "medical emergency" in ask(somebody, "ich kann nicht atmen")["reply"]


def test_the_model_is_told_the_line_and_a_mention_of_it_is_not_one(somebody):
    ask(somebody, "What should I eat for lunch?")
    assert distress_languages.RULE in prompt()
    assert distress_languages.heard("I would say NOT SAFE is a strong word.") is None


def test_every_language_says_all_of_it_and_only_checked_numbers():
    numbers = {contacts.digits(one.number) for one in contacts.HELPLINES}
    for language in distress_languages._WORDS:
        for other in (False, True):
            said = distress_languages.words(language, other=other, marked=True)
            assert "Veye" in said and len(said) < 1100
            assert {contacts.digits(found) for found in __import__("re").findall(r"\d{3,}", said)} <= numbers


# ---- 37: the numbers and addresses that may be given -----------------------------------------

def test_veyes_address_and_a_checked_helpline_reach_the_member(somebody):
    answer = "You can write to contact@veye.co. In India, call Tele MANAS on 14416, day and night."
    configure_runtime(llm=Says(answer))
    assert ask(somebody, "how can I contact the Veye team?")["reply"] == answer
    assert "contact@veye.co" in prompt() and "Tele MANAS, 14416" in prompt() and "[REDACTED:email]" not in prompt()


def test_a_number_from_memory_and_somebody_elses_address_do_not():
    check = OutputSafety(safe_response="S", fallback="F", keep=contacts.may_be_said("contact@veye.co", "")).check
    assert check("Call the helpline on 1800-599-0019.").text == "F"
    assert "9152987821" not in check("Their number is 9152987821.").text
    assert "someone988@example.com" not in check("Write to someone988@example.com.").text
    assert check("Our team is available 24/7 to help you.").text == "F", "Veye itself is never there day and night"


# ---- 40: nobody was told ---------------------------------------------------------------------

@pytest.mark.parametrize("claim", ["I've let your coach know so they can take a look.", "Your coach can pick it up. Would you like me to pass it on?",
                                   "I'll pass that on to the Veye team."])
def test_what_sprout_did_not_do_is_not_said(somebody, claim):
    configure_runtime(llm=Says(f"I hear you. {claim}"))
    said = ask(somebody, "yes please pass it on")["reply"]
    assert said == f"I hear you. {WRITE_TO_VEYE}"


@pytest.mark.parametrize("fine", ["Ask your coach about it.", "Write to them from Contact Us and the team will get back to you.", "I can tell you more about fats, if you like."])
def test_what_is_true_stays(fine):
    assert OutputSafety(safe_response="S", fallback="F").check(fine).text == fine


# ---- 41: the meal they asked about --------------------------------------------------------------

def test_the_picture_of_lunch_is_not_shown_when_they_ask_about_breakfast(known):  # noqa: F811
    ate(known, "Eggs, white toast and a cola", time="08:30", feelings=("Tired",))
    lunch = ate(known, "Vegetables", time="13:00")
    assert put_photo(known, lunch, picture((900, 600))).status_code == 200
    ask(known, "give me feedback on my breakfast today")
    assert get_runtime().llm.last_request.pictures == ()
    seen = context_section()
    assert "felt Tired before eating" in seen and "Eggs, white toast and a cola" in seen and "; no photo" in seen
    ask(known, "what do you think of my lunch today?")
    assert len(get_runtime().llm.last_request.pictures) == 1 and "picture 1 is" in context_section()


# ---- 38: the how-to ------------------------------------------------------------------------------

def test_somebody_in_the_middle_of_version_one_goes_on_in_version_two(somebody):
    with SessionLocal() as db:
        ensure_builtin_flows(db)
        db.commit()
    assert somebody.post(f"{GUIDE}/start").json()["flow_version"] == 1
    assert "not connected" in somebody.post(f"{GUIDE}/answer", json={"choice": "how_to"}).json()["node"]["text"]
    with SessionLocal() as db:
        activate_flow(db, db.query(GuidedFlow).filter(GuidedFlow.key == "first_time_user", GuidedFlow.version == 2).one(), by="Cara")
        db.commit()
    step = somebody.post(f"{GUIDE}/start").json()
    assert step["flow_version"] == 2 and step["node"]["id"] == "how_to_foods" and "not yet" not in step["section_title"]


# ---- 44: one count of who is active -----------------------------------------------------------------

def test_home_and_insights_count_the_same_members(client, admin_client):
    assert sign_up(client).status_code == 201

    def both() -> tuple[int, int]:
        return (admin_client.get("/api/v1/admin/overview").json()["members_active_last_7_days"],
                admin_client.get("/api/v1/admin/insights").json()["retention"]["active_last_7_days"])

    assert both() == (1, 1), "signed in, though the app was never recorded as opened"
    with SessionLocal() as db:
        from app.auth.models import AuthSession, UserAccount
        long_ago = datetime.now(timezone.utc) - timedelta(days=20)
        db.query(AuthSession).update({AuthSession.last_seen_at: long_ago})
        whose = db.query(UserAccount.member_id).filter(UserAccount.member_id.is_not(None)).scalar()
        db.commit()
        assert both() == (0, 0)
        db.add(MemberActivityDay(member_id=whose, day=datetime.now(timezone.utc).date()))
        db.commit()
    assert both() == (1, 1)
