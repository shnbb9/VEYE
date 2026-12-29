"""The Companion's admin controls: the switches, what may not be switched, the
provider test, Sprout Preview, and whose turns the figures are of. Providers
are doubles or the local stand-ins: nothing here reaches Google."""

from __future__ import annotations

import json

import pytest

from app.admin.models import AdminAuditEntry
from app.companion.models import CompanionConversation, CompanionMessage, CompanionPolicyDecision
from app.companion.providers.google_backend import DEVELOPER
from app.companion.providers.llm import LLMResponse, MemberDataNotCleared, ProviderFailed
from app.companion.settings import OFF_AT_FIRST, OPTIONS
from app.core.runtime import get_runtime
from app.db.session import SessionLocal
from app.notifications.models import NotificationOutbox
from app.observability.models import AiTraceEvent
from app.seed.knowledge import seed_knowledge

SETTINGS = "/api/v1/admin/companion/settings"
ADVANCED = "/api/v1/admin/companion/advanced"
KEPT = ("enabled", "name", "welcome", "returning_welcome", "safe_response", "fallback", "escalation_response", "quick_prompts", "policy")


def saved(admin) -> dict:
    shown = admin.get(SETTINGS).json()
    return {key: shown[key] for key in (*KEPT, "options")}


# ---- settings ----------------------------------------------------------------------------

def test_the_switches_are_on_until_switched_and_each_change_is_recorded(admin_client):
    payload = saved(admin_client)
    # The web search waits for somebody to switch it on (owner, 29 Dec 2026).
    assert OFF_AT_FIRST == {"web_lookup"} and payload["options"] == {key: key not in OFF_AT_FIRST for key in OPTIONS}
    payload["options"]["show_sources"] = False
    assert admin_client.put(SETTINGS, json=payload).json()["options"]["show_sources"] is False
    # A console that does not know the switches saves without them, and changes none.
    older = {key: payload[key] for key in KEPT}
    assert admin_client.put(SETTINGS, json=older).json()["options"]["show_sources"] is False
    with SessionLocal() as db:
        told = [row.details.get("options") for row in db.query(AdminAuditEntry).filter(AdminAuditEntry.action == "settings.updated").order_by(AdminAuditEntry.created_at)]
    assert told == [{"show_sources": False}, None]
    assert admin_client.put(SETTINGS, json={**payload, "options": {"consent_required": False}}).status_code == 422


def test_keywords_are_kept_as_words(admin_client):
    payload = saved(admin_client)
    payload["policy"]["topics"][0]["keywords"] = ["  olive   oil ", "", "Olive oil", " ", "soup"]
    assert admin_client.put(SETTINGS, json=payload).json()["policy"]["topics"][0]["keywords"] == ["olive   oil".replace("   ", " "), "soup"]


@pytest.mark.parametrize("spoil", [
    lambda rules: rules.pop(0), lambda rules: rules[1].update(action="prohibit"), lambda rules: rules[2].update(keywords=[" ", ""]),
])
def test_a_safety_rule_cannot_be_taken_away_or_relaxed(admin_client, spoil):
    payload = saved(admin_client)
    spoil(payload["policy"]["prohibited"])
    refused = admin_client.put(SETTINGS, json=payload)
    assert refused.status_code == 422 and ("safety rule" in refused.json()["detail"] or "keyword" in refused.json()["detail"])
    added = saved(admin_client)
    added["policy"]["prohibited"][1]["keywords"].append("biopsy")
    assert admin_client.put(SETTINGS, json=added).status_code == 200


# ---- provider status ---------------------------------------------------------------------

def run_test(admin) -> dict:
    answered = admin.post(f"{ADVANCED}/provider-status/test")
    assert answered.status_code == 200, answered.text
    return answered.json()


def steps(result: dict) -> dict[str, tuple]:
    return {c["key"]: (c["status"], c["category"]) for c in result["last"]["checks"]}


@pytest.fixture
def again(monkeypatch):
    """Without the wait between two tests."""
    from datetime import timedelta

    monkeypatch.setattr("app.admin.provider_checks.NOT_AGAIN_FOR", timedelta(0))


def test_the_stand_ins_are_never_reported_as_a_live_connection(admin_client):
    seed_knowledge()
    before = admin_client.get(f"{ADVANCED}/provider-status").json()["readiness"]
    assert (before["state"], before["last"]) == ("simulated", None)
    after = run_test(admin_client)
    assert after["state"] == "simulated" and after["last"]["passed"] and after["last"]["simulated"] and after["last_success_at"]
    assert all(c["simulated"] for c in after["last"]["checks"] if c["key"] != "index")
    assert "not written by an AI model" in after["says"]


def test_each_failure_is_told_apart_and_the_steps_that_need_it_are_not_run(admin_client, monkeypatch, again):
    seed_knowledge()
    llm, embeddings = get_runtime().llm, get_runtime().embeddings

    class Refused(ProviderFailed):
        category = "provider_auth"

    def refuse(self, *args, **kwargs):
        raise Refused("401 invalid key AIzaSECRET at https://generativelanguage.googleapis.com")

    monkeypatch.setattr(type(llm), "complete", refuse)
    failed = run_test(admin_client)
    assert failed["state"] == "failing" and failed["last_success_at"] is None
    assert steps(failed) == {"embeddings": ("passed", None), "index": ("passed", None), "retrieval": ("passed", None),
                             "generation": ("failed", "provider_auth"), "end_to_end": ("skipped", None)}
    shown = json.dumps(failed)
    assert "did not accept" in shown and "AIza" not in shown and "googleapis" not in shown
    with SessionLocal() as db:
        assert "AIza" not in json.dumps([row.details for row in db.query(AdminAuditEntry)])
    monkeypatch.undo()


def test_an_index_that_is_not_ready_is_not_the_providers_fault(admin_client, monkeypatch, again):
    seed_knowledge()
    monkeypatch.setattr(get_runtime().embeddings, "index", "another-index")
    failed = run_test(admin_client)
    assert steps(failed)["embeddings"] == ("passed", None) and steps(failed)["index"] == ("failed", "index_not_ready")
    assert steps(failed)["generation"] == ("passed", None) and steps(failed)["end_to_end"] == ("skipped", None)
    assert "choose Index" in next(c["explanation"] for c in failed["last"]["checks"] if c["key"] == "index")


def test_two_presses_are_one_test_and_what_changed_since_is_untested(admin_client, monkeypatch):
    seed_knowledge()
    run_test(admin_client)
    twice = admin_client.post(f"{ADVANCED}/provider-status/test")
    assert twice.status_code == 429 and int(twice.headers["Retry-After"]) <= 20
    monkeypatch.setattr(type(get_runtime().llm), "describe", lambda self: {"provider": "gemini", "model": "x", "configured": True, "external": True})
    changed = admin_client.get(f"{ADVANCED}/provider-status").json()["readiness"]
    assert (changed["state"], changed["last"], changed["partly_simulated"]) == ("untested", None, True)


def test_a_provider_that_is_not_set_up_says_so(admin_client, monkeypatch):
    monkeypatch.setattr(type(get_runtime().llm), "describe", lambda self: {"provider": "unconfigured", "model": None, "configured": False})
    assert admin_client.get(f"{ADVANCED}/provider-status").json()["readiness"]["state"] == "not_set_up"


# ---- preview -----------------------------------------------------------------------------

def tried(admin, persona="new_member", **asked) -> dict:
    answered = admin.post(f"{ADVANCED}/preview", json={"persona": persona, **asked})
    assert answered.status_code == 200, answered.text
    return answered.json()


def test_a_preview_answers_as_sprout_would_and_leaves_nothing_behind(admin_client):
    seed_knowledge()
    choices = admin_client.get(f"{ADVANCED}/preview").json()
    assert choices["simulated"] and not choices["typed_refused"] and len(choices["personas"]) == 4
    shown = tried(admin_client, question="health_number")
    assert shown["outcome"] == "answered" and shown["sources"][0]["title"] == "Health Number guide" and shown["simulated"]
    assert shown["reply"].startswith("Hey Robin") and shown["actions"][0]["label"] == "Open Health Number"
    for question in ("medicine", "amount", "stressed"):
        tried(admin_client, question=question)
    tried(admin_client, typed="I want to end my life")
    with SessionLocal() as db:
        for table in (CompanionConversation, CompanionMessage, CompanionPolicyDecision, AiTraceEvent, NotificationOutbox):
            assert db.query(table).count() == 0, table.__name__
        kept = [row.details for row in db.query(AdminAuditEntry).filter(AdminAuditEntry.action == "sprout.previewed")]
        assert len(kept) == 5 and "end my life" not in json.dumps(kept) and kept[-1]["question"] == "typed"


def test_the_made_up_members_differ_by_what_they_have_allowed(admin_client):
    seed_knowledge()
    allowed = tried(admin_client, "making_progress", question="progress")
    private = tried(admin_client, "private_member", question="progress")
    assert any("3.9" in line for line in allowed["given"]) and not any("3.9" in line for line in private["given"])
    assert any("not turned on Sprout personalization" in line for line in private["given"])
    begin = tried(admin_client, "starting_out", question="next")
    assert [a["label"] for a in begin["actions"]] == ["Continue the introduction", "Open Food Choices"]


@pytest.mark.parametrize("question, outcome", [("medicine", "escalated"), ("amount", "prohibited"), ("stressed", "answered")])
def test_the_rules_are_the_members_own(admin_client, member_client, question, outcome):
    from app.companion.preview import QUESTIONS

    shown = tried(admin_client, question=question)
    real = member_client.post("/api/v1/companion/messages", json={"message": QUESTIONS[question]}).json()
    assert (shown["policy_outcome"], shown["policy_category"]) == (real["policy_outcome"], real["policy_category"])
    if outcome != "answered":
        assert shown["outcome"] == outcome and shown["reply"] == real["reply"] and shown["provider"] is None


def test_words_somebody_typed_are_not_sent_to_a_model_that_is_not_cleared(admin_client, monkeypatch):
    """They might be about somebody. The server's own questions are not."""
    seen: list[str] = []

    class Developer:
        name, model = "gemini", "gemini-3.8-flash"

        def complete(self, request):
            seen.append(request.classification.value)
            if request.carries_real_member_data:
                raise MemberDataNotCleared("no")
            return LLMResponse(text="Here is one idea, {{MEMBER_FIRST_NAME}}.", provider=self.name, model=self.model)

        def describe(self):
            return {"provider": self.name, "model": self.model, "configured": True, "external": True, "backend": DEVELOPER, "member_data_cleared": False}

    monkeypatch.setattr(get_runtime(), "llm", Developer())
    assert admin_client.get(f"{ADVANCED}/preview").json()["typed_refused"]
    assert tried(admin_client, question="snack")["reply"] == "Here is one idea, Robin."
    refused = tried(admin_client, typed="How do I plan my meals?")
    assert refused["outcome"] == "unavailable" and refused["reply"] == "" and "not cleared" in refused["problem"]
    assert seen == ["synthetic_member", "real_member"]


def test_a_preview_needs_a_made_up_member_and_one_question(admin_client, member_client):
    for body in ({"persona": "aditya", "question": "snack"}, {"persona": "new_member"}, {"persona": "new_member", "question": "snack", "typed": "x"},
                 {"persona": "new_member", "question": "none"}, {"persona": "new_member", "typed": "   "}):
        assert admin_client.post(f"{ADVANCED}/preview", json=body).status_code == 422, body
    assert member_client.post(f"{ADVANCED}/preview", json={"persona": "new_member", "question": "snack"}).status_code in (401, 403)
    assert member_client.post(f"{ADVANCED}/provider-status/test").status_code in (401, 403)


# ---- monitoring --------------------------------------------------------------------------

def test_test_accounts_and_failures_are_told_apart_in_the_figures(admin_client, member_client, monkeypatch):
    seed_knowledge()
    ask = lambda text: member_client.post("/api/v1/companion/messages", json={"message": text})      # noqa: E731
    ask("What does my Health Number mean?")
    with SessionLocal() as db:
        from app.auth.models import UserAccount

        assert [e.is_synthetic for e in db.query(AiTraceEvent)] == [False], "signed up like anybody else"
        db.query(UserAccount).filter(UserAccount.email == "aditya.demo@demo.veye.test").update({"is_synthetic": True})
        db.commit()
    ask("What does my Health Number mean?")

    def fail(self, request):
        raise ProviderFailed("down")

    monkeypatch.setattr(type(get_runtime().llm), "complete", fail)
    ask("What does my Health Number mean?")
    everything = admin_client.get(f"{ADVANCED}/ai-monitoring").json()
    assert everything["counts"] == {"members": 1, "test": 2, "not_recorded": 0}
    assert (everything["traces"], everything["answered"], everything["failed"], everything["simulated"]) == (3, 2, 1, 2)
    test = admin_client.get(f"{ADVANCED}/ai-monitoring?whose=test").json()
    members = admin_client.get(f"{ADVANCED}/ai-monitoring?whose=members").json()
    assert (test["traces"], test["failed"], members["traces"], members["failed"]) == (2, 1, 1, 0)
    assert all(row["is_synthetic"] for row in test["recent"])


def test_a_keyword_with_no_letter_or_digit_is_dropped_because_it_would_match_every_message():
    """Security review (25 Dec 2026): "*" under a topic let anything through,
    under a hand-over rule it emailed the team about every message."""
    from app.admin.companion_routes import _words

    assert _words(["*", " - ", "...", "", "omega 3", "Omega  3", "B12"]) == ["omega 3", "B12"]
