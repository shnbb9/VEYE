"""The member's own words, looked for everywhere Sprout's turn leaves a mark.

`test_companion_pipeline.py` proves the context carries no direct identifier,
and that the summary models forbid undeclared fields. This is the other half. Since 29 Dec
2026 (owner) what a member wrote is in front of Sprout, under version 3 of the
permission words, and it goes into the prompt and nowhere else. The member
writes text nothing else would produce, grants both permissions, asks
questions about both topics, and the canaries are looked for in

  * the figures VEYE works out, which are arithmetic and never quote,
  * the prompt, where the words are and the minute of a meal is not,
  * the telemetry that is kept, which holds no prompt and no reply,
  * the reply the member is shown, and
  * the rows the console's Conversations screen reads.

Each summary is asserted to be the REAL one rather than an `UnavailableSummary`:
`context.mood is not None` is true for both, and a test that accepted the
unavailable form would be checking an object with nothing in it.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.companion.context import FoodPatternSummary, MemberContextService, MoodSummary
from app.companion.policy import PolicyEngine
from app.core.runtime import configure_runtime, get_runtime
from app.db.session import SessionLocal
from app.observability.telemetry import InMemoryTraceExporter, TelemetryRecorder
from tests.conftest import decide_sharing, turn_on_sprout, verify_member_email

MOOD_NOTE_CANARY = "qqzzx-mood-note-canary"
MEAL_CANARY = "qqzzx-meal-description-canary"
EXACT_TIME = "08:47"           # a minute nobody would bucket to
CANARIES = (MOOD_NOTE_CANARY, MEAL_CANARY, EXACT_TIME)
THEIR_WORDS = [MOOD_NOTE_CANARY, MEAL_CANARY]

# One question per scope: the policy classifies a turn to a topic, and asking
# about both at once opens only the first. The scope each one opens is asserted
# rather than assumed, so a change in classification makes this fail loudly
# instead of quietly checking an empty context.
MOOD_QUESTION = "How has my mood been this month?"
FOOD_QUESTION = "What should I eat today?"


@pytest.fixture
def memory_traces():
    """Telemetry into memory, as every deployment keeps it: without the words
    (capturing them is refused outside development, core/config.py)."""
    exporter = InMemoryTraceExporter()
    runtime = get_runtime()
    configure_runtime(telemetry=TelemetryRecorder(
        [*runtime.telemetry.exporters, exporter], pseudonym_key="test-pepper",
        environment="test", capture_content=False))
    return exporter


def _member_who_wrote_private_text_and_shares(member_client, admin_client):
    """Three days of mood notes and diary entries, with the permission granted
    so the summaries are built rather than withheld."""
    today = date.today()
    for offset in range(3):
        day = (today - timedelta(days=offset)).isoformat()
        mood = member_client.put("/api/v1/members/me/mood", params={"today": today.isoformat()},
                                 json={"entry_date": day, "mood": "calm", "note": MOOD_NOTE_CANARY})
        assert mood.status_code == 200, mood.text
        diary = member_client.post("/api/v1/members/me/food-diary",
                                   json={"entry_date": day, "meal_time": EXACT_TIME, "description": MEAL_CANARY})
        assert diary.status_code == 201, diary.text

    member_id = member_client.get("/api/v1/auth/me").json()["member"]["member_id"]
    # A member is asked only once their address is verified (architecture V2 §4.3).
    verify_member_email(member_client)
    asked = admin_client.post(f"/api/v1/admin/members/{member_id}/health-permission/request", json={})
    assert asked.status_code in (200, 201), asked.text
    granted = decide_sharing(member_client)
    assert granted.status_code in (200, 201), granted.text
    # Both choices: the summaries are built for Sprout, and the console may
    # read what Sprout wrote from them. The worst case for a leak.
    assert turn_on_sprout(member_client).status_code == 200
    return member_id


def _found_in(text: str) -> list[str]:
    return [canary for canary in CANARIES if canary in text]


def test_the_member_really_wrote_it(member_client, admin_client):
    """Otherwise every assertion below passes on an empty database."""
    _member_who_wrote_private_text_and_shares(member_client, admin_client)
    mood = member_client.get("/api/v1/members/me/mood", params={"today": date.today().isoformat()}).text
    diary = member_client.get("/api/v1/members/me/food-diary", params={"date": date.today().isoformat()}).text
    assert MOOD_NOTE_CANARY in mood
    assert MEAL_CANARY in diary and EXACT_TIME in diary


def _context_for(db, member_client, question):
    from app.auth.models import UserAccount
    from app.auth.provider import principal_for

    user = db.query(UserAccount).filter(UserAccount.email == member_client.account["email"]).one()
    principal = principal_for(user, None)
    decision = PolicyEngine().evaluate(question)
    return MemberContextService(db).build(principal, decision.member_data_scopes, decision)


def test_the_mood_summary_is_built_and_carries_none_of_the_note_which_is_with_its_day(member_client, admin_client):
    _member_who_wrote_private_text_and_shares(member_client, admin_client)
    with SessionLocal() as db:
        context = _context_for(db, member_client, MOOD_QUESTION)
        assert isinstance(context.mood, MoodSummary), (
            f"the mood scope produced {type(context.mood).__name__}, not a real summary — "
            "this test would be checking an empty object"
        )
        assert context.mood.days_logged_30d == 3, context.mood

        assert _found_in(context.mood.model_dump_json()) == [], "a figure quotes nobody"
        assert [entry.note for entry in context.mood_entries.days] == [f"“{MOOD_NOTE_CANARY}”"] * 3


def test_the_food_summary_is_built_and_carries_none_of_the_description_and_no_minute_is_ever_given(member_client, admin_client):
    _member_who_wrote_private_text_and_shares(member_client, admin_client)
    with SessionLocal() as db:
        context = _context_for(db, member_client, FOOD_QUESTION)
        assert isinstance(context.food_pattern, FoodPatternSummary), (
            f"the food scope produced {type(context.food_pattern).__name__}, not a real summary — "
            "this test would be checking an empty object"
        )
        assert context.food_pattern.entries_30d == 3, context.food_pattern
        # The logged time is rounded to a part of day, so the minute is gone.
        assert context.food_pattern.common_meal_times == ["breakfast"], context.food_pattern.common_meal_times

        assert _found_in(context.food_pattern.model_dump_json()) == [], "a figure quotes nobody"
        assert [(meal.ate, meal.when) for meal in context.food_diary.meals] == [(f"“{MEAL_CANARY}”", "breakfast")] * 3
        assert EXACT_TIME not in context.model_dump_json() + "\n".join(context.lines()), "the part of day, never the minute"


def test_no_canary_reaches_the_reply_the_trace_or_the_console(member_client, admin_client, memory_traces):
    _member_who_wrote_private_text_and_shares(member_client, admin_client)

    for question in (MOOD_QUESTION, FOOD_QUESTION):
        sent = member_client.post("/api/v1/companion/messages", json={"message": question})
        assert sent.status_code == 201, sent.text
        assert sent.json()["context_scopes"], f"no member data was used for {question!r}"
        assert _found_in(sent.text) == [], f"the reply quotes the member's own text: {_found_in(sent.text)}"
        assert _found_in(get_runtime().llm.last_request.system) == THEIR_WORDS, "in the prompt, and only there"

    captured = "\n".join(str(payload) for payload in memory_traces.payloads)
    assert captured, "no trace was captured; this test would prove nothing"
    assert "MEMBER CONTEXT" not in captured and _found_in(captured) == [], f"what is kept of the turn carries it: {_found_in(captured)}"

    conversations = admin_client.get("/api/v1/admin/companion/conversations", params={"filter": "all"})
    assert conversations.status_code == 200, conversations.text
    assert _found_in(conversations.text) == [], f"the console conversation list carries it: {_found_in(conversations.text)}"
    rows = conversations.json()
    assert rows, "no conversation reached the console, so nothing was checked there"
    detail = admin_client.get(f"/api/v1/admin/companion/conversations/{rows[0]['id']}")
    assert detail.status_code == 200, detail.text
    # The member's question is theirs and is meant to be reviewable; the mood
    # note and the meal description are no part of this turn at all.
    assert _found_in(detail.text) == [], f"the console transcript carries it: {_found_in(detail.text)}"


def test_prompts_are_never_kept_away_from_somebodys_own_machine(monkeypatch):
    """Whatever the setting says: a prompt holds what members wrote."""
    from app.core.config import Settings, settings
    from app.core.runtime import build_runtime

    asked = settings.model_copy(update={"ai_telemetry_capture_content": True})
    assert asked.is_local and build_runtime(asked).telemetry.capture_content is True
    monkeypatch.setattr(Settings, "is_local", property(lambda self: False))
    assert build_runtime(asked).telemetry.capture_content is False
