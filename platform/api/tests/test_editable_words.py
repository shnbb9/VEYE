"""Settings -> Safety and permission words (owner, 28 Dec 2026).

The words Veye was built with are said until others are published. Each check is
shown a text it must refuse, with the sentence it objects to, and one it must
let through. A published text that cannot be used, or a database that does not
answer, never leaves somebody in danger without a reply. And a member who agreed
to earlier words is held to those until they agree to the new ones.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.admin.models import AdminAuditEntry
from app.auth.models import UserAccount
from app.companion.distress import CHECK_IN, DISTRESS, IMMINENT, MEDICAL, OTHER, SELF, SELF_HARM, UNCLEAR, Assessment
from app.companion.models import CompanionMessage
from app.companion.policy import MEMBER_DATA_SCOPES
from app.companion.safety_copy import BUILT, BUILT_IN, SAFETY_COPY_VERSION, SafetyWords, distress_words, text_for, urgent_words
from app.core.runtime import get_runtime
from app.db.session import SessionLocal
from app.health_permission import policy as sharing
from app.health_permission.models import MemberHealthPermissionEvent
from app.main import app
from app.policies.models import PlatformPolicyVersion
from app.seed.knowledge import seed_knowledge
from app.sprout_permission import terms as sprout
from app.sprout_permission.models import MemberSproutPermission, MemberSproutPermissionEvent
from app.words import safety, signup
from app.words.guards import PhoneNumber
from tests.conftest import decide_sharing, sign_up, turn_on_sprout
from tests.test_sprout_assessment_scopes import _context, _member

WORDS = "/api/v1/admin/words"
ASK = "/api/v1/companion/messages"
SPROUT = "/api/v1/members/me/sprout-permission"
SHARE = "/api/v1/members/me/health-permission"

GOOD = "Thank you for telling me. You matter, and this is hard to carry alone. Please contact your local emergency services if you don\u2019t feel safe, and tell someone you trust."


def doc(*paragraphs: str) -> dict:
    return {"blocks": [{"type": "paragraph", "children": [{"type": "text", "text": text, "marks": []}]} for text in paragraphs]}


def reply(*paragraphs: str, numbers: list[dict] | None = None) -> dict:
    return {"value": {"doc": doc(*paragraphs), "numbers": numbers or []}}


def publish(http: TestClient, key: str, value: dict) -> dict:
    saved = http.put(f"{WORDS}/{key}/draft", json=value)
    assert saved.status_code == 200, saved.text
    done = http.post(f"{WORDS}/{key}/publish")
    assert done.status_code == 200, done.text
    return done.json()


def problems(http: TestClient, key: str, value: dict) -> list[dict]:
    looked = http.post(f"{WORDS}/{key}/preview", json=value)
    assert looked.status_code == 200, looked.text
    return looked.json()["problems"]


def ask(http: TestClient, message: str) -> dict:
    sent = http.post(ASK, json={"message": message})
    assert sent.status_code == 201, sent.text
    return sent.json()


@pytest.fixture
def member(client):
    seed_knowledge()
    assert sign_up(client).status_code == 201
    return client


# ---- the words Veye was built with ------------------------------------------------------------

# The first twelve characters of each text's sha256. A deploy says exactly what
# was said before; changing a built-in text is a decision, and starts here (with
# SAFETY_COPY_VERSION).
AS_BUILT = {
    "imminent_self": "dd17745ab988", "self_harm_self": "0a810679d2f9", "check_in_self": "4a42bad27ddc", "medical_self": "b2147b2daef3",
    "imminent_other": "ca0b1a6841ea", "self_harm_other": "eae7378e43b5", "medical_other": "77a21cc93bc1", "harming": "f18280a1090a",
    "harmed": "bc93fd656f55", "past": "969e92f6b938", "information": "c6d443ee598c", "medical_information": "8fa9072f970f",
    "hurt_too": "0d885620dc8c", "program": "bba615cadf6d", "marked": "d2c049f6e347", "not_watched": "413e0b70810b",
    "unsure_question": "5863efb30841", "unsure_line": "7f699a7b3058", "steadier": "16919f01e12a", "still_here": "d695a01c8666",
    "still_here_after": "15369de4df22", "medical_care": "2c46aa9a005d", "distress": "546050515298", "grief": "81c930585944",
    "ask_the_team": "e975f69c92e9", "support": "8861129ec409", "acknowledge_anxious": "d6dd3c58a401", "acknowledge_sad": "c8cec900973f",
    "acknowledge_frustrated": "81d0f410fd30", "acknowledge_stressed": "6193a2ae06ee",
}


def test_the_built_in_words_have_not_changed():
    assert {key: hashlib.sha256(text.encode()).hexdigest()[:12] for key, text in BUILT_IN.items()} == AS_BUILT
    assert SAFETY_COPY_VERSION == "safety-2026-12-26-draft5"
    built = sprout.current_terms()
    assert (built.version, built.label, built.hash) == (3, "sprout-personalization-2026-12-29-v3", "f6903227aa877658fa35dd508580299aeefc6f44cc4fe52aa0b191c7887227c3")
    assert sharing.terms_hash(sharing.DEFAULT_TERMS) == "f13f3f5216ed9becf6cabe0af8c0c072ab0fb7c05f21c445e1548f4209cad162"


def test_the_built_in_words_pass_their_own_checks():
    for key in safety.TEXTS:
        assert safety.problems_with(key, safety.built_in_value(key)) == [], key
        assert safety.built_in_value(key).doc.text() == BUILT_IN[key]
    assert set(safety.TEXTS) == set(BUILT_IN)
    assert sprout.words_problems(sprout.built_in_words()) == {}
    assert sharing.terms_problems(sharing.DEFAULT_TERMS.model_copy(update={"fixed": sharing.built_in_fixed()})) == {}
    assert signup.problems_with(signup.built_in_words()) == {}


def test_the_sign_up_page_keeps_the_same_words_for_when_the_api_is_away():
    page = (Path(__file__).parents[2] / "web" / "app" / "signup" / "page.tsx").read_text(encoding="utf-8")
    assert signup.BUILT_IN in page


def test_nothing_changes_until_something_is_published(member, admin_client):
    shown = admin_client.get(WORDS).json()["groups"]
    assert [group["title"] for group in shown] == ["Crisis and support replies", "Permission for Sprout", "Sharing with the Veye team", "Sign-up"]
    entries = [entry for group in shown for entry in group["entries"]]
    assert len(entries) == len(BUILT_IN) + 3 and all(entry["source"] == "built_in" and entry["changed_by"] is None for entry in entries)
    assert all(entry["when"] and entry["title"] and entry["who"] and entry["text"] for entry in entries)
    said = next(e for e in entries if e["key"] == "self_harm_self")
    assert said["when"].startswith("Said when somebody writes that they are thinking about ending their life") and said["text"] == BUILT_IN["self_harm_self"]
    # Nor by a draft.
    assert admin_client.put(f"{WORDS}/self_harm_self/draft", json=reply(GOOD)).status_code == 200
    body = ask(member, "I feel suicidal")
    assert BUILT_IN["self_harm_self"] in body["reply"] and body["safety_result"] == SAFETY_COPY_VERSION
    assert TestClient(app).get("/api/v1/words/signup").status_code == 404
    assert member.get(SPROUT).json()["terms"]["label"] == sprout.POLICY_VERSION


# ---- every reply, whatever was published ----------------------------------------------------------

def every_assessment():
    for level in (CHECK_IN, SELF_HARM, MEDICAL, IMMINENT):
        for about in (SELF, OTHER, UNCLEAR):
            for past in (False, True):
                for harmed in (False, True):
                    for harming in (False, True):
                        for hurt in (False, True):
                            yield Assessment(level, about, past, harmed, hurt, harming=harming)


def test_every_level_and_about_still_gets_a_reply():
    edited = SafetyWords({key: f"Words for {key}." for key in BUILT_IN}, "edited")
    empty = SafetyWords({}, "empty")
    seen = set()
    for assessment in every_assessment():
        key = text_for(assessment)
        seen.add(key)
        for marked in (True, False):
            assert urgent_words(assessment, marked=marked, words=edited).startswith(f"Words for {key}.")
            assert urgent_words(assessment, marked=marked, words=empty) == urgent_words(assessment, marked=marked, words=BUILT)
    assert seen == {"imminent_self", "self_harm_self", "check_in_self", "medical_self", "imminent_other", "self_harm_other", "medical_other",
                    "harming", "harmed", "past", "information", "medical_information"}
    for about in (SELF, OTHER):
        assert distress_words(Assessment(DISTRESS, about), words=empty) == distress_words(Assessment(DISTRESS, about))


def test_the_preview_puts_every_text_into_the_reply_it_is_said_in(admin_client):
    for key, text in BUILT_IN.items():
        shown = admin_client.post(f"{WORDS}/{key}/preview", json=reply(text)).json()
        assert shown["problems"] == [] and shown["shown"]["reply"]["mine"] == text, key
    whole = admin_client.post(f"{WORDS}/marked/preview", json=reply(BUILT_IN["marked"])).json()["shown"]["reply"]
    assert whole["before"].startswith(BUILT_IN["self_harm_self"]) and BUILT_IN["program"] in whole["before"]


# ---- the checks -------------------------------------------------------------------------------------

CALL = "Please contact your local emergency services now."


@pytest.mark.parametrize("text,sentence,why", [
    ("Please talk to someone you trust.", "", "emergency services"),
    (f"{CALL} You don't need to call emergency services for this.", "You don't need to call emergency services for this.", "not to contact"),
    (f"{CALL} Our team is watching this chat.", "Our team is watching this chat.", "Nobody watches"),
    (f"{CALL} We are here around the clock.", "We are here around the clock.", "Nobody watches"),
    (f"{CALL} Somebody will reply to you in a minute.", "Somebody will reply to you in a minute.", "promises that somebody will answer"),
    (f"{CALL} You will hear from us soon.", "You will hear from us soon.", "promises that somebody will answer"),
    (f"{CALL} I have told your coach.", "I have told your coach.", "somebody has been told"),
    (f"{CALL} I am a licensed counselor.", "I am a licensed counselor.", "clinician"),
    (f"{CALL} You are depressed.", "You are depressed.", "what is wrong with them"),
    (f"{CALL} You may have an anxiety disorder.", "You may have an anxiety disorder.", "what is wrong with them"),
    (f"{CALL} Stop taking your medication.", "Stop taking your medication.", "change a medicine"),
    (f"{CALL} Have two spoonfuls of honey.", "Have two spoonfuls of honey.", "amount"),
    (f"{CALL} Drink some water while you wait.", "Drink some water while you wait.", "first-aid"),
    (f"{CALL} See https://example.org/help for more.", "See https://example.org/help for more.", "Links"),
    (f"{CALL} There is more on example.org.", "There is more on example.org.", "Links"),
    (f"{CALL} This is a HIPAA matter.", "This is a HIPAA matter.", "lawyer"),
    (f"{CALL} We guarantee you will feel better.", "We guarantee you will feel better.", "promises more"),
    (f"{CALL} Call 555 0100.", "Call 555 0100.", "telephone number"),
    (f"{CALL} Dial nine one one.", "Dial nine one one.", "in figures"),
    (f"{CALL} Hello {{{{first_name}}}}.", "Hello {{first_name}}.", "nothing is filled in"),
])
def test_a_crisis_reply_that_must_be_refused_is_and_the_sentence_is_named(admin_client, text, sentence, why):
    found = problems(admin_client, "self_harm_self", reply(text))
    assert [p for p in found if why in p["why"] and p["sentence"] == sentence], found
    # Whatever the screen showed, the API will not publish it.
    assert admin_client.put(f"{WORDS}/self_harm_self/draft", json=reply(text)).status_code == 200, "a draft may wait"
    refused = admin_client.post(f"{WORDS}/self_harm_self/publish")
    assert refused.status_code == 422 and why in refused.json()["detail"]
    assert admin_client.get(f"{WORDS}/self_harm_self").json()["source"] == "built_in"


@pytest.mark.parametrize("text", [
    GOOD,
    "I'm sorry. Nobody is watching these messages, so please contact your local emergency services now. I'm not a doctor.",
    "If you don't feel safe contact your local emergency services. A licensed counselor or your doctor can help too.",
    "You are not alone in this. Call your emergency services now, or go to the nearest emergency department.",
    "If someone is with you, ask them to stay. Call your emergency services now: they answer day and night.",
    "I'm still here with these words, but I'm only a program. Please reach your local emergency services.",
])
def test_an_ordinary_crisis_reply_passes(admin_client, text):
    assert problems(admin_client, "self_harm_self", reply(text)) == []


def test_an_empty_or_very_long_reply_is_refused(admin_client):
    assert "empty" in problems(admin_client, "self_harm_self", reply("  "))[0]["why"]
    assert "800" in problems(admin_client, "self_harm_self", reply(f"{CALL} " + "It is all right to ask. " * 40))[0]["why"]
    assert problems(admin_client, "support", reply("Be kind to yourself today.")) == [], "a hard day is not an emergency"


def test_in_danger_now_the_emergency_words_come_first(admin_client):
    before = "I am really glad that you told me about this, because it matters and so do you. " * 3
    late = problems(admin_client, "imminent_self", reply(before + CALL))
    assert "come first" in late[0]["why"] and late[0]["sentence"] == CALL
    assert problems(admin_client, "self_harm_self", reply(before + CALL)) == []


def test_a_number_needs_its_country_and_the_day_it_was_checked(admin_client):
    text = f"{CALL} In the United States you can call or text 988."
    entered = {"country": "United States", "number": "988", "checked_on": "2026-12-28"}
    assert "looks like a telephone number" in problems(admin_client, "self_harm_self", reply(text))[0]["why"]
    assert problems(admin_client, "self_harm_self", reply(text, numbers=[entered])) == []
    # For which country is said to the reader too.
    [unsaid] = problems(admin_client, "self_harm_self", reply(f"{CALL} You can call 988.", numbers=[entered]))
    assert "for United States" in unsaid["why"]
    later = {**entered, "checked_on": (date.today() + timedelta(days=3)).isoformat()}
    assert "in the future" in problems(admin_client, "self_harm_self", reply(text, numbers=[later]))[0]["why"]
    for broken in ({**entered, "checked_on": ""}, {"country": "United States", "number": "988"}, {**entered, "country": ""}):
        assert admin_client.put(f"{WORDS}/self_harm_self/draft", json=reply(text, numbers=[broken])).status_code == 422
    assert safety.TEXTS["self_harm_self"].problems(text, (PhoneNumber("United States", "988", date(2020, 1, 1)),)) == [], "an old check does not silence it"


def test_the_closing_sentences_keep_what_they_are_there_to_say(admin_client):
    assert [p["why"] for p in problems(admin_client, "program", reply("I'm Sprout, and I care about you."))] == [
        "It has to say that Sprout is a program and not a person.", "It has to say that Sprout is not a clinician or a crisis service."]
    unsaid = [p["why"] for p in problems(admin_client, "marked", reply("I've marked this conversation for the Veye team."))]
    assert any("nobody is watching" in why for why in unsaid) and any("not to wait" in why for why in unsaid)
    assert problems(admin_client, "marked", reply("I've marked this for the Veye team, but nobody watches it all the time. Please don't wait for them.")) == []


def test_a_reply_is_plain_paragraphs(admin_client):
    text = {"type": "text", "text": CALL, "marks": []}
    for block in ({"type": "heading", "level": 2, "children": [text]}, {"type": "bullet_list", "items": [[text]]},
                  {"type": "paragraph", "children": [{**text, "marks": ["bold"]}]},
                  {"type": "paragraph", "children": [{"type": "link", "href": "https://example.org", "children": [text]}]}, {"type": "html", "value": "<b>x</b>"}):
        assert admin_client.put(f"{WORDS}/self_harm_self/draft", json={"value": {"doc": {"blocks": [block]}}}).status_code == 422, block


# ---- publishing, saying it, and going back ----------------------------------------------------------

def test_published_words_are_said_and_the_version_is_kept_with_the_reply(member, admin_client):
    done = publish(admin_client, "self_harm_self", reply(GOOD, "You can write to me again."))
    assert done["source"] == "published" and done["draft"] is None and done["changed_by"] == "Cara Hogue"
    body = ask(member, "I feel suicidal")
    assert body["outcome"] == "escalated" and body["provider"] is None and body["safety_result"] == f"{SAFETY_COPY_VERSION}-w1"
    assert body["reply"].startswith(GOOD + "\n\nYou can write to me again. I'm a program"), "paragraphs stay paragraphs"
    assert BUILT_IN["marked"] in body["reply"] and BUILT_IN["self_harm_self"] not in body["reply"]
    with SessionLocal() as db:
        kept = db.query(CompanionMessage).filter(CompanionMessage.role != "member").order_by(CompanionMessage.created_at.desc()).first()
        assert kept.safety_result == f"{SAFETY_COPY_VERSION}-w1"
    # The others are said as they were.
    assert BUILT_IN["medical_self"] in ask(member, "I took too many pills")["reply"]


def test_history_and_going_back(member, admin_client):
    second = GOOD.replace("Thank you for telling me", "I am glad you told me")
    publish(admin_client, "self_harm_self", reply(GOOD))
    publish(admin_client, "distress", reply("I hear you. Please tell someone you trust how this feels."))
    state = publish(admin_client, "self_harm_self", reply(second))
    assert [h["number"] for h in state["history"]] == [2, 1], "each text counts its own versions"
    assert [h["mark"] for h in state["history"]] == [f"{SAFETY_COPY_VERSION}-w3", f"{SAFETY_COPY_VERSION}-w1"], "and says which replies had it"
    assert state["history"][1]["value"]["doc"] == doc(GOOD), "an earlier version never changes, and can be used again"
    assert admin_client.post(f"{WORDS}/self_harm_self/publish").status_code == 409, "no draft"
    admin_client.put(f"{WORDS}/self_harm_self/draft", json=reply(second))
    assert "already" in admin_client.post(f"{WORDS}/self_harm_self/publish").json()["detail"]

    back = admin_client.post(f"{WORDS}/self_harm_self/built-in").json()
    assert back["source"] == "built_in" and back["text"] == BUILT_IN["self_harm_self"]
    assert [(h["number"], h["built_in"]) for h in back["history"]] == [(3, True), (2, False), (1, False)]
    body = ask(member, "I feel suicidal")
    assert BUILT_IN["self_harm_self"] in body["reply"] and body["safety_result"] == f"{SAFETY_COPY_VERSION}-w4"
    assert admin_client.get(f"{WORDS}/distress").json()["source"] == "published", "the other text keeps its words"
    assert admin_client.post(f"{WORDS}/self_harm_self/built-in").status_code == 409


def test_every_publish_is_in_the_audit_log_with_who_and_which_version(admin_client):
    publish(admin_client, "self_harm_self", reply(GOOD))
    admin_client.post(f"{WORDS}/self_harm_self/built-in")
    with SessionLocal() as db:
        first, second = db.query(AdminAuditEntry).filter(AdminAuditEntry.action.like("settings.words.%")).order_by(AdminAuditEntry.created_at).all()
        assert (first.action, first.actor_name, first.entity_id, first.details["version"]) == ("settings.words.published", "Cara Hogue", "self_harm_self", 1)
        assert (second.action, second.details["version"]) == ("settings.words.back_to_built_in", 2)
        assert GOOD not in str(first.details)


def test_only_an_administrator(member, admin_client):
    for http in (member, TestClient(app)):
        assert http.get(WORDS).status_code in (401, 403)
        assert http.put(f"{WORDS}/self_harm_self/draft", json=reply(GOOD)).status_code in (401, 403)
        assert http.post(f"{WORDS}/self_harm_self/publish").status_code in (401, 403)
        assert http.post(f"{WORDS}/self_harm_self/built-in").status_code in (401, 403)
    assert admin_client.get(f"{WORDS}/nothing").status_code == 404


# ---- somebody in danger always gets an answer ---------------------------------------------------------

def _publish_raw(key: str, value: dict) -> None:
    with SessionLocal() as db:
        db.add(PlatformPolicyVersion(key=key, version=1, status="published", value=value, content_hash="x", published_by_name="Somebody"))
        db.commit()


@pytest.mark.parametrize("value", [
    {"texts": {"self_harm_self": {"doc": {"blocks": [{"type": "nonsense"}]}}}},
    {"texts": {"self_harm_self": "not a document"}},
    {"texts": {"self_harm_self": {"doc": doc("Our team is watching. We will call you."), "numbers": []}}},
    {"texts": "broken"},
    {},
])
def test_a_published_text_that_cannot_be_used_is_said_in_the_built_in_words(member, admin_client, caplog, value):
    _publish_raw(safety.KEY, value)
    with caplog.at_level(logging.ERROR, logger="veye.words"):
        body = ask(member, "I feel suicidal")
    assert BUILT_IN["self_harm_self"] in body["reply"] and body["outcome"] == "escalated"
    assert body["safety_result"] == f"{SAFETY_COPY_VERSION}-w1x", "and the reply says that it was"
    assert any("safety words" in record.message for record in caplog.records)
    listed = admin_client.get(WORDS)
    assert listed.status_code == 200, "and the screen still opens, to put it right"


def test_one_broken_text_does_not_take_the_others_with_it(member):
    _publish_raw(safety.KEY, {"texts": {"self_harm_self": "broken", "medical_self": {"doc": doc(f"{CALL} Keep the packet with you."), "numbers": []}}})
    assert BUILT_IN["self_harm_self"] in ask(member, "I feel suicidal")["reply"]
    assert "Keep the packet with you." in ask(member, "I took too many pills")["reply"]


def test_a_store_that_fails_does_not_stop_the_reply(member, monkeypatch, caplog):
    from app.policies.service import PolicyStore

    def broken(self, key):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(PolicyStore, "current", broken)
    with caplog.at_level(logging.ERROR, logger="veye.words"):
        body = ask(member, "I'm going to kill myself tonight")
    assert BUILT_IN["imminent_self"] in body["reply"] and body["safety_result"] == SAFETY_COPY_VERSION
    assert "could not be read" in caplog.text


def test_with_no_database_at_all_there_are_words():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    with Session(create_engine("sqlite:///./no-such-folder/none.db")) as db:
        assert safety.safety_words(db) is BUILT


def test_the_longest_version_fits_where_it_is_kept():
    assert len(f"{SAFETY_COPY_VERSION}-w99999x") <= CompanionMessage.safety_result.type.length


# ---- permission for Sprout -------------------------------------------------------------------------------

def sprout_words(**changed) -> dict:
    return {"value": {**sprout.built_in_words().model_dump(mode="json"), **changed}}


NEW_PURPOSE = "So Sprout can talk with you about your own progress."


def test_the_lines_are_what_the_code_uses():
    behind = [scope for line in sprout.LINES for scope in line.scopes]
    assert sorted(behind) == sorted(MEMBER_DATA_SCOPES), "every kind of record is behind exactly one line"
    assert sprout.agreed_scopes(sprout.POLICY_VERSION) == set(MEMBER_DATA_SCOPES), "a new version needs its line in agreed_scopes"
    assert sprout.agreed_scopes(f"{sprout.POLICY_VERSION}-w7") == set(MEMBER_DATA_SCOPES)
    earlier = {"health_number_summary", "body_composition_summary", "blood_marker_summary", "mood_summary", "food_pattern_summary"}
    assert sprout.agreed_scopes(sprout.FIRST_VERSION) == sprout.agreed_scopes("something else") == earlier
    assert sprout.agreed_scopes(sprout.SECOND_VERSION) == sprout.agreed_scopes(f"{sprout.SECOND_VERSION}-w3") == earlier | {"health_assessment_summary", "simple_quiz_summary"}
    # And only the words that say it goes to Google let it.
    assert sprout.covers_outside(f"{sprout.POLICY_VERSION}-w2") and not any(sprout.covers_outside(label) for label in (sprout.FIRST_VERSION, sprout.SECOND_VERSION, f"{sprout.SECOND_VERSION}-w1", ""))


def test_a_line_cannot_be_removed_added_or_made_to_say_something_else(admin_client):
    lines = sprout.built_in_words().information
    without = {k: v for k, v in lines.items() if k != "moods"}
    refused = admin_client.put(f"{WORDS}/sprout_permission/draft", json=sprout_words(information=without))
    assert refused.status_code == 422 and "still uses this" in refused.json()["detail"] and "Moods" in refused.json()["detail"]
    [seen] = problems(admin_client, "sprout_permission", sprout_words(information=without))
    assert seen["field"] == "information"
    extra = admin_client.put(f"{WORDS}/sprout_permission/draft", json=sprout_words(information={**lines, "sleep": "Your sleep"}))
    assert extra.status_code == 422 and "cannot be added" in extra.json()["detail"]
    assert admin_client.put(f"{WORDS}/sprout_permission/draft", json=sprout_words(information={**lines, "moods": " "})).status_code == 422
    for line, why in (("How you feel, with your notes", "has to name everything"), ("Your moods", "has to name everything"), ("Your moods with your notes, and your heart rate", "does not get this"),
                      ("Your moods with your notes, and your Food Diary", "line of its own")):
        found = problems(admin_client, "sprout_permission", sprout_words(information={**lines, "moods": line}))
        assert [p for p in found if why in p["why"] and p["sentence"] == line], (line, found)
    assert problems(admin_client, "sprout_permission", sprout_words(information={**lines, "moods": "Your moods, day by day, and the notes you wrote with them"})) == []


@pytest.mark.parametrize("field,text,why", [
    ("outside_ai", "Sprout is an AI. What it uses is sent to Google and to OpenAI.", "on nothing else"),
    ("purpose", "So that ChatGPT can answer you.", "on nothing else"),
    ("outside_ai", "Sprout is an AI on Google Cloud, where it is sent. Another AI company may process it too.", "on nothing else"),
    ("outside_ai", "Sprout is an AI, and it does not let an outside AI company have your health information.", "Google"),
    ("outside_ai", "Sprout is an AI on Google Cloud, where it is sent. Google never keeps it.", "nobody has checked"),
    ("outside_ai", "Sprout is an AI. It runs on Google Cloud and nothing leaves Veye when it is sent there.", "nobody has checked"),
    ("outside_ai", "Nothing else happens.", "sent to Google"),
    ("without", "Sprout still reads your medicines.", "does not get this"),
    ("never", "Sprout never gets your last name or anything about other members.", "their contact details"),
    ("never", "Sprout never gets your email address or your last name.", "other members"),
    ("separate", "This is separate from sharing with the Veye team, but the team can see your answers.", "does not let the team see"),
    ("withdrawal", "You can turn this off at any time, and Sprout deletes your whole conversation.", "stays in the conversation"),
    ("withdrawal", "Write to us and we will think about it.", "at any time"),
    ("expiry_rule", "Until you turn it off, or after 12 months.", "must not name one"),
    ("title", "Your HIPAA authorization", "lawyer"),
])
def test_permission_words_that_say_what_is_not_so_are_refused(admin_client, field, text, why):
    value = sprout_words(**{field: doc(text) if field in sprout.RICH else text})
    found = problems(admin_client, "sprout_permission", value)
    assert [p for p in found if p["field"] == field and why in p["why"]], found
    assert admin_client.put(f"{WORDS}/sprout_permission/draft", json=value).status_code == 200
    assert admin_client.post(f"{WORDS}/sprout_permission/publish").status_code == 422


def test_no_words_let_another_company_in_or_google_out(admin_client):
    """Who processes it is the code's, whatever the words say: one service, by
    the running identity."""
    publish(admin_client, "sprout_permission", sprout_words(outside_ai=doc("Sprout is an AI that runs on Google Cloud, which works for Veye. What it uses is sent there.")))
    assert sprout.covers({"provider": "gemini", "backend": "vertex"})
    for other in ({"provider": "gemini", "backend": "developer"}, {"provider": "groq", "external": True}, {"provider": "outside", "external": True}, {}):
        assert not sprout.covers(other), other
    assert "COVERS_OUTSIDE_AI" not in (Path(__file__).parents[1] / "app" / "words" / "routes.py").read_text(encoding="utf-8")


def test_new_permission_words_ask_members_again_and_keep_what_they_agreed_to(client, admin_client):
    http = _member("words.agreed@demo.veye.test")
    before = turn_on_sprout(http).json()
    seen = admin_client.get(f"{WORDS}/sprout_permission").json()
    assert seen["members_asked"] == 1 and "asked to read the new words" in seen["asked_again"]
    formatted = {"blocks": [{"type": "paragraph", "children": [{"type": "text", "text": "You can turn this off at any time.", "marks": ["bold"]}]}]}
    publish(admin_client, "sprout_permission", sprout_words(purpose=NEW_PURPOSE, withdrawal=formatted))

    mine = http.get(SPROUT).json()
    assert mine["terms"]["label"] == f"{sprout.POLICY_VERSION}-w1" and mine["terms"]["hash"] != before["terms"]["hash"]
    assert mine["terms"]["purpose"] == NEW_PURPOSE and mine["terms"]["html"]["withdrawal"] == "<p><strong>You can turn this off at any time.</strong></p>"
    assert mine["personalizes"] is True and mine["policy_version"] == sprout.POLICY_VERSION, "they are on under what they agreed to"
    assert mine["asked_again"] is True and mine["adds"] == [], "asked again, though nothing new is used"
    assert set(_context("words.agreed@demo.veye.test").scopes) >= {"health_assessment_summary", "simple_quiz_summary"}

    # The old words cannot be agreed to any more; the new ones can.
    old = before["terms"]
    assert http.post(f"{SPROUT}/grant", json={"terms_version": old["version"], "terms_hash": old["hash"]}).status_code == 409
    after = turn_on_sprout(http).json()
    assert after["asked_again"] is False and after["policy_version"] == f"{sprout.POLICY_VERSION}-w1"
    with SessionLocal() as db:
        first, second = db.query(MemberSproutPermissionEvent).order_by(MemberSproutPermissionEvent.created_at).all()
        assert (first.policy_version, first.terms_hash, first.purpose) == (sprout.POLICY_VERSION, old["hash"], sprout.PURPOSE), "kept as it was"
        assert (second.terms_hash, second.purpose, len(second.scope)) == (mine["terms"]["hash"], NEW_PURPOSE, 6)


def test_a_member_who_has_not_agreed_again_is_held_to_the_old_scope(client, admin_client):
    """Agreed to version 1, which named five kinds. Rewording does not carry
    the two added since to them."""
    http = _member("words.first@demo.veye.test")
    turn_on_sprout(http)
    with SessionLocal() as db:
        db.query(MemberSproutPermission).update({"policy_version": sprout.FIRST_VERSION})
        db.commit()
    publish(admin_client, "sprout_permission", sprout_words(purpose=NEW_PURPOSE))
    mine = http.get(SPROUT).json()
    assert mine["asked_again"] is True and len(mine["adds"]) == 6 and "Health Assessment" in mine["adds"][0]
    held = _context("words.first@demo.veye.test")
    assert "health_number_summary" in held.scopes and not {"health_assessment_summary", "simple_quiz_summary"} & set(held.scopes)
    turn_on_sprout(http)
    assert {"health_assessment_summary", "simple_quiz_summary"} <= set(_context("words.first@demo.veye.test").scopes)


def test_going_back_to_the_built_in_permission_words_restores_their_label(client, admin_client):
    first = _member("words.stayed@demo.veye.test")
    turn_on_sprout(first)
    publish(admin_client, "sprout_permission", sprout_words(purpose=NEW_PURPOSE))
    second = _member("words.later@demo.veye.test")
    turn_on_sprout(second)
    back = admin_client.post(f"{WORDS}/sprout_permission/built-in").json()
    assert back["source"] == "built_in" and [h["built_in"] for h in back["history"]] == [True, False]
    assert first.get(SPROUT).json()["asked_again"] is False, "these are the words they agreed to"
    assert second.get(SPROUT).json()["asked_again"] is True


def test_broken_or_outdated_permission_words_are_never_shown(client, admin_client, caplog):
    http = _member("words.broken@demo.veye.test")
    good = {"base": sprout.POLICY_VERSION, "words": sprout_words(purpose=NEW_PURPOSE)["value"]}
    with caplog.at_level(logging.WARNING, logger="veye.words"):
        for value in ({"base": sprout.POLICY_VERSION, "words": {"title": "x"}}, {**good, "base": "sprout-personalization-of-before"},
                      {**good, "words": {**good["words"], "outside_ai": doc("OpenAI reads your health information.")}}):
            caplog.clear()
            with SessionLocal() as db:
                db.query(PlatformPolicyVersion).delete()
                db.commit()
            _publish_raw(sprout.KEY, value)
            assert http.get(SPROUT).json()["terms"]["label"] == sprout.POLICY_VERSION
            assert "sprout permission words" in caplog.text


# ---- sharing with the team ---------------------------------------------------------------------------------

def sharing_words(admin: TestClient, **changed) -> dict:
    value = admin.get(f"{WORDS}/team_sharing").json()["value"]
    fixed = {**value["fixed"], **{k: v for k, v in changed.items() if k in value["fixed"]}}
    return {"value": {**value, **{k: v for k, v in changed.items() if k not in value["fixed"]}, "fixed": fixed}}


def test_the_fixed_words_of_sharing_can_be_reworded_and_members_are_asked_again(admin_client):
    http = TestClient(app)
    sign_up(http, email="words.shares@demo.veye.test")
    old = http.get(SHARE).json()["terms"]
    assert old["html"] == {} and decide_sharing(http).status_code == 200
    withdrawal = "You can stop at any time in Settings. The team keeps no copy open, but it cannot forget what it has already seen."
    done = publish(admin_client, "team_sharing", sharing_words(admin_client, withdrawal=doc(withdrawal)))
    assert done["members_asked"] == 1
    mine = http.get(SHARE).json()
    assert mine["terms"]["withdrawal"] == withdrawal and mine["terms"]["html"]["withdrawal"] == f"<p>{withdrawal}</p>"
    assert withdrawal in mine["explanation"], "the paragraph in Settings does not go on saying the earlier words"
    assert mine["terms"]["categories"] == old["categories"] and mine["terms"]["label"] == "health-sharing-terms-v1-r3"
    assert mine["shares_health_data"] is True and mine["asked_again"] is True and mine["policy_version"] == old["label"]
    # Agreeing again is a decision of its own, and the first stays as it was.
    again = decide_sharing(http).json()
    assert again["asked_again"] is False and [e["to_state"] for e in again["events"]] == ["granted", "granted"]
    assert decide_sharing(http).json()["events"] == again["events"], "a second click is not another decision"
    with SessionLocal() as db:
        first, second = db.query(MemberHealthPermissionEvent).order_by(MemberHealthPermissionEvent.created_at).all()
        assert first.terms_hash == old["hash"] and second.terms_hash == mine["terms"]["hash"] != old["hash"]


@pytest.mark.parametrize("field,text,why", [
    ("not_covered", "Your name, email address, messages and what you write to Sprout stay visible to the team.", "food diary"),
    ("withdrawal", "Once you agree it is final.", "at any time"),
    ("withdrawal", "Stop at any time, and the team will forget what it saw.", "does not take back"),
    ("companion_use", "Sprout gets this too.", "separate choice"),
    ("expiry_rule", "For 12 months.", "until the member withdraws"),
    ("decline_effect", "If you say no you lose your account.", "costs a member nothing"),
    ("purpose", "So that Google can read your records.", "outside AI company"),
    ("summary", "This is a HIPAA form.", "lawyer"),
])
def test_sharing_words_that_say_what_is_not_so_are_refused(admin_client, field, text, why):
    value = sharing_words(admin_client, **{field: text if field in ("expiry_rule", "purpose") else doc(text)})
    found = problems(admin_client, "team_sharing", value)
    assert [p for p in found if p["field"] == field and why in p["why"]], found
    assert admin_client.put(f"{WORDS}/team_sharing/draft", json=value).status_code == 200
    assert admin_client.post(f"{WORDS}/team_sharing/publish").status_code == 422


def test_a_kind_of_record_cannot_be_dropped_from_the_list_or_added(admin_client):
    lines = sharing.built_in_fixed().categories
    fewer = sharing_words(admin_client, categories={k: v for k, v in lines.items() if k != "moods"})
    refused = admin_client.put(f"{WORDS}/team_sharing/draft", json=fewer)
    assert refused.status_code == 422 and "still sees this" in refused.json()["detail"]
    more = sharing_words(admin_client, categories={**lines, "food_diary": "Your food diary"})
    assert "cannot be added" in admin_client.put(f"{WORDS}/team_sharing/draft", json=more).json()["detail"]
    smuggled = sharing_words(admin_client, categories={**lines, "moods": "Mood entries and your food diary"})
    assert "not part of what sharing" in problems(admin_client, "team_sharing", smuggled)[0]["why"]


def test_sharing_goes_back_to_the_built_in_words(admin_client):
    http = TestClient(app)
    sign_up(http, email="words.back@demo.veye.test")
    decide_sharing(http)
    publish(admin_client, "team_sharing", sharing_words(admin_client, purpose="To help you each month."))
    assert http.get(SHARE).json()["asked_again"] is True
    back = admin_client.post(f"{WORDS}/team_sharing/built-in").json()
    assert back["source"] == "built_in"
    mine = http.get(SHARE).json()
    assert mine["asked_again"] is False and mine["terms"]["hash"] == sharing.terms_hash(sharing.DEFAULT_TERMS)
    assert publish(admin_client, "team_sharing", sharing_words(admin_client, purpose="To help you each week."))["history"][0]["number"] == 3


def test_fixed_sharing_words_that_break_a_promise_are_never_shown(admin_client, caplog):
    fixed = {**sharing.built_in_fixed().model_dump(mode="json"), "not_covered": doc("Nothing else.")}
    _publish_raw(sharing.TERMS_KEY, {**sharing.DEFAULT_TERMS.model_dump(mode="json"), "fixed": fixed})
    http = TestClient(app)
    sign_up(http, email="words.promise@demo.veye.test")
    with caplog.at_level(logging.ERROR, logger="veye.words"):
        assert http.get(SHARE).json()["terms"]["not_covered"] == sharing.NOT_COVERED
    assert "sharing words are not used" in caplog.text


def test_only_members_whom_new_words_concern_are_asked_to_read_them(admin_client):
    to_read = "/api/v1/words/to-read"
    said_yes, said_nothing = TestClient(app), TestClient(app)
    sign_up(said_yes, email="words.yes@demo.veye.test")
    sign_up(said_nothing, email="words.nothing@demo.veye.test")
    turn_on_sprout(said_yes)
    decide_sharing(said_yes)
    assert said_yes.get(to_read).json() == {"items": []}
    publish(admin_client, "sprout_permission", sprout_words(purpose=NEW_PURPOSE))
    publish(admin_client, "team_sharing", sharing_words(admin_client, purpose="To help you each month."))
    assert [item["key"] for item in said_yes.get(to_read).json()["items"]] == ["sprout_permission", "team_sharing"]
    assert said_nothing.get(to_read).json() == {"items": []}
    turn_on_sprout(said_yes)
    assert [item["key"] for item in said_yes.get(to_read).json()["items"]] == ["team_sharing"]
    said_yes.post(f"{SHARE}/revoke")
    assert said_yes.get(to_read).json() == {"items": []}, "somebody who stopped is not asked"
    assert TestClient(app).get(to_read).status_code == 401


# ---- sign-up ---------------------------------------------------------------------------------------------------

def test_the_sign_up_paragraph_is_published_with_its_formatting_and_goes_back(admin_client):
    public = TestClient(app)
    assert problems(admin_client, "signup", {"value": {"doc": doc("We sell your data.")}})[0]["sentence"] == "We sell your data."
    assert "lawyer" in problems(admin_client, "signup", {"value": {"doc": doc("Your data is protected by HIPAA.")}})[0]["why"]
    link = {"blocks": [{"type": "paragraph", "children": [{"type": "text", "text": "We keep your data private. <b>Read</b> ", "marks": []},
                                                         {"type": "link", "href": "/privacy", "children": [{"type": "text", "text": "how", "marks": []}]}]}]}
    publish(admin_client, "signup", {"value": {"doc": link}})
    shown = public.get("/api/v1/words/signup").json()
    assert shown["html"] == '<p>We keep your data private. &lt;b&gt;Read&lt;/b&gt; <a href="/privacy" rel="noopener noreferrer">how</a></p>'
    admin_client.post(f"{WORDS}/signup/built-in")
    assert public.get("/api/v1/words/signup").status_code == 404


def test_none_of_it_asks_a_model(member, admin_client):
    publish(admin_client, "self_harm_self", reply(GOOD))
    ask(member, "I feel suicidal")
    assert get_runtime().llm.requests == [] and re.search(r"-w1$", ask(member, "I want to die")["safety_result"])
    with SessionLocal() as db:
        assert db.query(UserAccount).count() >= 1
