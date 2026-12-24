"""Regression tests for the production pre-mortem (21 Dec 2026).

Each test pins one thing that would have broken, or been abusable, once Veye
ran on Google Cloud with real traffic: limits that rolled themselves back,
emails given up on after one try, memory that only grew, a sign-in throttle
anyone could aim at an administrator, rows nothing ever pruned.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.runtime import get_runtime
from app.db.session import SessionLocal, engine_options
from app.main import app
from tests.conftest import MEMBER_PASSWORD, admin_sign_in, sign_in, sign_up, sign_up_request, unverified_member, verify_member_email


# ---- probes ------------------------------------------------------------------------

def test_health_is_liveness_and_ready_checks_the_database(client):
    assert client.get("/health").json()["status"] == "ok"
    ready = client.get("/ready")
    assert ready.status_code == 200 and ready.json() == {"status": "ok", "database": "ok"}


def test_ready_says_unavailable_when_the_database_does_not_answer(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "_database_answers", lambda: False)
    answer = client.get("/ready")
    assert answer.status_code == 503 and answer.json()["database"] == "unavailable"


# ---- configuration -----------------------------------------------------------------

@pytest.mark.parametrize("name", ["production", "prod", "staging", "Staging "])
def test_a_staging_deployment_runs_production_rules(name, monkeypatch):
    for var in ("K_SERVICE", "CLOUD_RUN_JOB"):
        monkeypatch.delenv(var, raising=False)
    config = Settings(database_url="sqlite://", environment=name, rate_limit_scale=50)
    assert config.is_production and config.session_cookie_secure and config.rate_limit_scale == 1.0


@pytest.mark.parametrize("name", ["development", "test", "local-docker", "ci"])
def test_local_and_ci_environments_are_not_production(name, monkeypatch):
    for var in ("K_SERVICE", "CLOUD_RUN_JOB"):
        monkeypatch.delenv(var, raising=False)
    assert Settings(database_url="sqlite://", environment=name).is_production is False


def test_anything_on_cloud_run_is_production_whatever_its_name(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "veye-api")
    assert Settings(database_url="sqlite://", environment="development").is_production


def test_postgres_gets_a_bounded_pool_and_server_side_timeouts():
    config = Settings(database_url="sqlite://", db_pool_size=4, db_max_overflow=3, db_statement_timeout_ms=1234)
    options = engine_options("postgresql+psycopg://u:p@h/db", config)
    assert options["pool_size"] == 4 and options["max_overflow"] == 3 and options["pool_timeout"] >= 1
    assert "statement_timeout=1234" in options["connect_args"]["options"]
    assert "lock_timeout=" in options["connect_args"]["options"] and options["connect_args"]["connect_timeout"] == 5
    sqlite = engine_options("sqlite:///x.db", config)
    assert "pool_size" not in sqlite and sqlite["connect_args"] == {"check_same_thread": False}


# ---- limits that count -------------------------------------------------------------

def test_a_sign_up_for_a_taken_address_still_counts_toward_the_limit(client):
    """Each "that address already has an account" used to roll its own count
    back, so probing which addresses are members was unlimited. Since 24 Dec
    2026 the answer does not say so at all; it still counts."""
    assert sign_up(client, email="taken@demo.veye.test").status_code == 201
    codes = [sign_up_request(TestClient(app), email="taken@demo.veye.test").status_code for _ in range(25)]
    assert 202 in codes and 409 not in codes and codes[-1] == 429, codes


def test_the_current_password_cannot_be_guessed_without_limit(member_client):
    codes = [member_client.post("/api/v1/members/me/password",
                                json={"current_password": f"wrong-{i:04d}-password", "new_password": "a-new-password-12"}).status_code
             for i in range(12)]
    assert codes[0] in (400, 401, 403, 422) and codes[-1] == 429, codes


def test_email_change_mail_is_limited(member_client):
    codes = [member_client.post("/api/v1/members/me/email",
                                json={"new_email": f"elsewhere{i}@demo.veye.test", "password": MEMBER_PASSWORD}).status_code
             for i in range(7)]
    assert codes[0] == 202 and codes[-1] == 429, codes


def test_one_address_failing_cannot_lock_an_identity_out_for_everyone(client, monkeypatch):
    """Ten wrong passwords for an administrator's address, from one place,
    lock that place out of that address, not the administrator."""
    from app.core.config import settings
    from app.seed.users import ensure_admin

    ensure_admin()
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    attacker = TestClient(app)
    for _ in range(12):
        attacker.post("/api/v1/auth/admin/sign-in", json={"email": "cara.hogue@demo.veye.test", "password": "not-her-password-1"},
                      headers={"X-Forwarded-For": "203.0.113.66"})
    locked = attacker.post("/api/v1/auth/admin/sign-in", json={"email": "cara.hogue@demo.veye.test", "password": "not-her-password-1"},
                           headers={"X-Forwarded-For": "203.0.113.66"})
    assert locked.status_code == 429
    owner = TestClient(app).post("/api/v1/auth/admin/sign-in",
                                 json={"email": "cara.hogue@demo.veye.test", "password": "CaraAdmin!2026-local"},
                                 headers={"X-Forwarded-For": "198.51.100.20"})
    assert owner.status_code == 200, owner.text


def test_an_unknown_address_is_refused_exactly_like_a_wrong_password(member_client):
    unknown = sign_in(TestClient(app), "nobody-here@demo.veye.test", "whatever-password-1")
    wrong = sign_in(TestClient(app), member_client.account["email"], "whatever-password-1")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


# ---- identity platform hardening (latent until it is switched on) -------------------

def test_the_console_refuses_password_sign_in_when_identity_platform_is_on(admin_client, monkeypatch):
    runtime = get_runtime()
    monkeypatch.setattr(runtime.settings, "auth_provider", "identity-platform")
    refused = admin_sign_in(TestClient(app), "cara.hogue@demo.veye.test", "CaraAdmin!2026-local")
    assert refused.status_code == 403 and "second factor" in refused.json()["detail"]


def test_linking_an_unverified_registration_ends_whoever_registered_it(client):
    """Someone registers the victim's address first. When the real owner signs
    in with Google, the squatter's password and sessions must stop working."""
    from types import SimpleNamespace

    from app.auth.models import AuthSession, UserAccount
    from app.auth.service import AuthService

    squatter = TestClient(app)
    unverified_member(squatter, email="victim@demo.veye.test")
    with SessionLocal() as db:
        auth = AuthService(db, get_runtime().auth_provider, None, get_runtime().settings)
        linked = auth._link_identity(SimpleNamespace(email="victim@demo.veye.test", email_verified=True, subject="google-uid-v"))
        db.commit()
        user = db.query(UserAccount).filter(UserAccount.email == "victim@demo.veye.test").one()
        assert linked is not None and user.email_verified_at is not None
        live = db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).count()
        assert live == 0
    assert squatter.get("/api/v1/auth/me").json()["member"] is None
    assert sign_in(TestClient(app), "victim@demo.veye.test").status_code == 401


# ---- email -------------------------------------------------------------------------

def test_an_account_email_that_failed_once_is_retried_not_dropped(client):
    from app.notifications.email import NoEmailProvider
    from app.core.runtime import configure_runtime
    from app.notifications.models import NotificationOutbox

    configure_runtime(email=NoEmailProvider())
    assert sign_up_request(client, email="retry.me@demo.veye.test").status_code == 202
    with SessionLocal() as db:
        rows = db.query(NotificationOutbox).filter(NotificationOutbox.to_email == "retry.me@demo.veye.test").all()
        assert rows and all(r.status == "retry" and r.next_attempt_at is not None for r in rows)


# ---- memory that only grew ---------------------------------------------------------

def test_the_mock_provider_keeps_a_bounded_history():
    from app.companion.providers.llm import DataClassification, LLMMessage, LLMRequest, MockLLMProvider

    mock = MockLLMProvider()
    for i in range(MockLLMProvider.KEEP_REQUESTS + 25):
        mock.complete(LLMRequest(system="", messages=(LLMMessage(role="user", content=f"turn {i}"),),
                                 classification=DataClassification.GENERAL))
    assert len(mock.requests) == MockLLMProvider.KEEP_REQUESTS
    assert mock.last_request.messages[-1].content == f"turn {MockLLMProvider.KEEP_REQUESTS + 24}"


def test_telemetry_remembers_only_external_ids_and_only_so_many():
    from app.observability.telemetry import TelemetryRecorder

    class Exporter:
        def __init__(self, name):
            self.name = name

        def export(self, payload, internal):
            return "ext-" + payload["trace_id"]

    recorder = TelemetryRecorder([Exporter("database"), Exporter("langfuse")], pseudonym_key="k", environment="test")
    recorder.KEEP_EXTERNAL_IDS = 5
    recorder.build_payload = lambda trace, known: {"trace_id": trace.trace_id}
    for i in range(12):
        recorder.record(type("T", (), {"trace_id": f"t{i}", "conversation_id": "c", "message_id": "m"})(), None)
    assert list(recorder._external_ids) == [f"t{i}" for i in range(7, 12)]
    assert all(set(ids) == {"langfuse"} for ids in recorder._external_ids.values())


# ---- housekeeping ------------------------------------------------------------------

def test_the_housekeeping_job_prunes_what_only_accumulates(client):
    from app.core.idempotency import IdempotencyRecord
    from app.core.rate_limit import RateLimitEvent
    from app.jobs.runner import run_job

    old = datetime.now(timezone.utc) - timedelta(days=10)
    with SessionLocal() as db:
        db.add(RateLimitEvent(bucket="signup", subject="ip:x", created_at=old))
        db.add(RateLimitEvent(bucket="signup", subject="ip:y"))
        db.add(IdempotencyRecord(scope="s", idempotency_key="old-key-123", subject="m", created_at=old))
        db.commit()
    run = run_job(SessionLocal, "housekeeping", triggered_by="test")
    assert run.status == "ok", run.error
    assert run.counts["rate_limit_events"] == 1 and run.counts["idempotency_records"] == 1
    with SessionLocal() as db:
        assert db.query(RateLimitEvent).count() == 1 and db.query(IdempotencyRecord).count() == 0


# ---- idempotency -------------------------------------------------------------------

def test_a_failed_sprout_request_gives_its_idempotency_key_back(member_client, monkeypatch):
    from app.companion.service import CompanionError, CompanionService

    def broken(self, *args, **kwargs):
        raise CompanionError(503, "Sprout is not available right now.")

    monkeypatch.setattr(CompanionService, "ask", broken)
    verify_member_email(member_client)  # Sprout writes for a proved address only (24 Dec 2026)
    body = {"message": "What should I eat before a run?", "idempotency_key": "retry-me-0001"}
    assert member_client.post("/api/v1/companion/messages", json=body).status_code == 503
    monkeypatch.undo()
    retried = member_client.post("/api/v1/companion/messages", json=body)
    assert retried.status_code == 201, retried.text


# ---- the console's whole-table reads ------------------------------------------------

def test_newest_attempts_keeps_each_members_newest_in_order(member_client):
    from app.admin.trends import newest_attempts
    from app.assessments.models import HealthNumberAttempt

    member_id = member_client.get("/api/v1/auth/me").json()["member"]["member_id"]
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with SessionLocal() as db:
        from uuid import UUID

        for day, score in ((1, 30), (3, 20), (2, 25)):
            db.add(HealthNumberAttempt(member_id=UUID(member_id), answers={}, raw_score=score, displayed_score=score,
                                       status="ok", bucket="b", category="c", interpretation="", calculation_version="v1",
                                       completed_at=base + timedelta(days=day)))
        db.commit()
        found = newest_attempts(db, per_member=2)
    kept = found[UUID(member_id)]
    assert [float(a.displayed_score) for a in kept] == [20.0, 25.0]


def test_admin_invitation_preview_takes_the_token_in_the_body(client):
    refused = client.post("/api/v1/auth/admin-invitation/preview", json={"token": "not-a-real-invitation-token"})
    assert refused.status_code in (400, 404, 410), refused.text
