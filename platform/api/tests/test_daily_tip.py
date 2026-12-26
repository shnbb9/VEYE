"""The Daily Health tip switch (owner, 22 Dec 2026): the team writes it, a model
drafts it for the team to publish, or a model writes and publishes it.

Members keep reading the Member copy entry `daily_health_tip`; these tests are
about what reaches it, and what never may."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.companion.providers.llm import DataClassification, LLMResponse
from app.core.config import Settings
from app.core.runtime import build_tip_llm, configure_runtime, get_runtime
from app.daily_tip.models import DailyTip
from app.daily_tip.service import DailyTipService, rejection
from app.db.session import SessionLocal

STATE = "/api/v1/admin/daily-tip"
GOOD = "Fill half of your lunch plate with vegetables today, and notice how steady your energy feels afterwards."


class Scripted:
    name = "scripted"
    model = "scripted-1"

    def __init__(self, *texts: str):
        self.texts = list(texts) or [GOOD]
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return LLMResponse(text=text, provider=self.name, model=self.model, finish_reason="stop")

    def describe(self):
        return {"provider": self.name, "model": self.model, "configured": True, "external": True}


@pytest.fixture
def writer():
    before = get_runtime().tip_llm
    provider = Scripted()
    configure_runtime(tip_llm=provider)
    yield provider
    configure_runtime(tip_llm=before)


def _entry(client):
    return next((e for e in client.get("/api/v1/content/member_copy").json() if e["key"] == "daily_health_tip"), None)


def test_the_switch_starts_with_the_team_and_records_who_moved_it(admin_client):
    state = admin_client.get(STATE).json()
    assert state["mode"] == "team" and [m["key"] for m in state["modes"]] == ["team", "ai_review", "ai_auto"]
    moved = admin_client.put(f"{STATE}/mode", json={"mode": "ai_review"}).json()
    assert moved["mode"] == "ai_review" and moved["updated_by"]
    assert admin_client.put(f"{STATE}/mode", json={"mode": "everything"}).status_code == 422
    from app.admin.models import AdminAuditEntry

    with SessionLocal() as db:
        assert db.query(AdminAuditEntry).filter(AdminAuditEntry.action == "daily_tip.mode").count() == 1


def test_review_mode_keeps_a_draft_away_from_members_until_it_is_published(admin_client, client, writer):
    admin_client.put(f"{STATE}/mode", json={"mode": "ai_review"})
    tip = admin_client.post(f"{STATE}/write").json()
    assert tip["status"] == "draft" and tip["body"] == GOOD and tip["provider"] == "scripted"
    assert _entry(client) is None or _entry(client)["body"] != GOOD
    published = admin_client.post(f"{STATE}/{tip['id']}/publish")
    assert published.status_code == 200 and published.json()["status"] == "published"
    assert _entry(client)["body"] == GOOD
    # the model's request carried nobody's data
    assert writer.requests[-1].classification is DataClassification.GENERAL


def test_auto_mode_publishes_and_a_discarded_draft_never_reaches_members(admin_client, client, writer):
    admin_client.put(f"{STATE}/mode", json={"mode": "ai_auto"})
    tip = admin_client.post(f"{STATE}/write").json()
    assert tip["status"] == "published" and _entry(client)["body"] == GOOD

    admin_client.put(f"{STATE}/mode", json={"mode": "ai_review"})
    other = "Keep a glass of water beside you this morning, and take a few sips whenever you finish a task."
    writer.texts = [other]
    draft = admin_client.post(f"{STATE}/write").json()
    assert admin_client.post(f"{STATE}/{draft['id']}/discard").json()["status"] == "discarded"
    assert _entry(client)["body"] == GOOD
    assert admin_client.post(f"{STATE}/{draft['id']}/publish").status_code == 409


@pytest.mark.parametrize("text", [
    "Take 1000mg of omega-3 with breakfast to protect your heart.",
    "If you have diabetes, swap white rice for brown today.",
    "Eat 1,500 kcal today for steady weight loss.",
    "Hello! Drink more water today.",
    "Could you add a vegetable to dinner tonight?",
    "Green tea helps prevent illness, so have a cup this afternoon.",
    "Walk.",
])
def test_a_tip_that_breaks_a_rule_is_never_kept(admin_client, client, writer, text):
    writer.texts = [text]
    admin_client.put(f"{STATE}/mode", json={"mode": "ai_auto"})
    tip = admin_client.post(f"{STATE}/write").json()
    assert tip["status"] == "failed" and tip["body"] == "" and tip["note"]
    assert _entry(client) is None or _entry(client)["body"] != text


def test_a_repeat_of_a_recent_tip_is_refused():
    assert rejection(GOOD, [GOOD.upper()]) == "repeats a recent tip"
    assert rejection(GOOD, []) is None


def test_the_stand_in_writer_always_has_a_fresh_tip_that_keeps_the_rules():
    """The local stack keeps every tip it ever wrote; with fewer stand-in tips
    than the recent window, every one was soon "recent" and nothing could be
    written (found 24 Dec 2026, after a day of browser runs)."""
    from app.companion.providers.llm import MOCK_TIPS
    from app.daily_tip.service import RECENT

    assert len(set(MOCK_TIPS)) > RECENT
    assert [t for t in MOCK_TIPS if rejection(t, [])] == []
    for start in range(len(MOCK_TIPS)):
        recent = [MOCK_TIPS[(start + i) % len(MOCK_TIPS)] for i in range(RECENT)]
        fresh = next((t for t in MOCK_TIPS if t not in recent), None)
        assert fresh is not None and rejection(fresh, recent) is None


def test_the_first_dashboard_of_the_day_writes_one_tip_once(admin_client, member_client, writer):
    admin_client.put(f"{STATE}/mode", json={"mode": "ai_review"})
    # The member's dashboard read triggers it after the response.
    member_client.get("/api/v1/content/member_copy")
    member_client.get("/api/v1/content/member_copy")
    with SessionLocal() as db:
        daily = db.query(DailyTip).filter(DailyTip.origin == "daily").all()
    assert len(daily) == 1 and daily[0].status == "draft"
    assert len(writer.requests) == 1


def test_team_mode_never_asks_a_model(admin_client, member_client, writer):
    member_client.get("/api/v1/content/member_copy")
    with SessionLocal() as db:
        assert DailyTipService(db, writer).ensure_today() is None
    assert writer.requests == []


def test_a_failed_day_is_asked_again_only_after_an_hour(admin_client, writer):
    admin_client.put(f"{STATE}/mode", json={"mode": "ai_review"})
    writer.texts = ["Walk."]
    with SessionLocal() as db:
        row = DailyTipService(db, writer).ensure_today()
        assert row.status == "failed"
        assert DailyTipService(db, writer).ensure_today() is None
        row = db.get(DailyTip, row.id)
        row.updated_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.commit()
        writer.texts = [GOOD]
        again = DailyTipService(db, writer).ensure_today()
        assert again is not None and again.id == row.id and again.status == "draft"


def test_the_developer_key_reaches_a_hosted_deployment_only_for_the_tip():
    hosted = dict(environment="production", database_url="sqlite://", gemini_api_key="k" * 39,
                  daily_tip_provider="gemini-developer")
    refused = build_tip_llm(Settings(**hosted))
    assert refused.describe().get("configured") is False
    allowed = build_tip_llm(Settings(**hosted, daily_tip_hosted_developer_key=True))
    assert allowed.describe().get("configured") is True and allowed.describe().get("model") == "gemini-3.5-flash-lite"
    # Nothing else is allowed by it: the Companion's own provider never takes the key off a laptop.
    assert build_tip_llm(Settings(**{**hosted, "daily_tip_provider": "companion"}, daily_tip_hosted_developer_key=True)) is None


def test_members_cannot_reach_the_switch(member_client):
    assert member_client.get(STATE).status_code in (401, 403)
    assert member_client.post(f"{STATE}/write").status_code in (401, 403)


def test_a_stuck_tip_taken_over_is_stamped_so_nobody_else_takes_it(admin_client, writer):
    """A tip left "writing" past the hour is claimed again once: the claim
    refreshes its time, so the next request does not see it stale too."""
    admin_client.put(f"{STATE}/mode", json={"mode": "ai_review"})
    with SessionLocal() as db:
        today = datetime.now(timezone.utc).date()
        stale = datetime.now(timezone.utc) - timedelta(hours=2)
        db.add(DailyTip(written_for=today, origin="daily", claim="day", status="writing", prompt_version="x",
                        created_at=stale, updated_at=stale))
        db.commit()
        service = DailyTipService(db, writer)
        claimed = service._claim("daily", today, None)
        assert claimed is not None
        db.commit()
        assert service._claim("daily", today, None) is None


def test_the_model_is_shown_every_tip_it_may_not_repeat():
    """The repeat check refuses the published tip plus the RECENT newest rows;
    the prompt once listed only RECENT of them, so the oldest could be written
    again and refused (browser suite, 26 Dec 2026)."""
    from app.companion.providers.llm import MOCK_TIPS, MockLLMProvider
    from app.daily_tip.service import RECENT, ask_model

    recent = list(MOCK_TIPS[:RECENT + 1])          # the published entry and RECENT rows
    tip, why_not = ask_model(MockLLMProvider(), recent)
    assert why_not in ("", None) and tip is not None, why_not
    assert tip not in recent
    assert rejection(tip, recent) is None
