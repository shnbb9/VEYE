"""Regression tests for the production pre-mortem, second pass (24 Dec 2026).

Each pins one way the running service would have failed under real traffic or
a real outage: a request body nobody bounded, a mail relay that starved the
nightly jobs, foreign keys an erasure scanned whole tables for, a storage call
that could wait two minutes holding a database connection, two requests that
both passed one rate limit, telemetry sent from inside a transaction, a
revision that started on laptop defaults, and a body measurement that became
a 500.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import io
import os
import subprocess
import sys
import types
import uuid
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.runtime import configure_runtime, get_runtime
from app.db.session import SessionLocal, engine
from app.main import app

API = Path(__file__).resolve().parents[1]
ORIGIN = "http://localhost:3000"     # an allowed origin in the test settings
ADMIN_EMAIL, ADMIN_PASSWORD = "cara.hogue@demo.veye.test", "CaraAdmin!2026-local"


def noisy_jpeg(side: int = 700) -> bytes:
    """A real picture larger than any JSON body: noise does not compress."""
    out = io.BytesIO()
    Image.frombytes("RGB", (side, side), os.urandom(side * side * 3)).save(out, format="JPEG", quality=95)
    return out.getvalue()


# ---- 1. a ceiling on what a request may send ----------------------------------------

def test_a_body_larger_than_any_form_is_refused_before_anything_reads_it(client):
    marker = "ECHO-ME-PLEASE"
    body = ('{"email": "' + marker + "x" * (300 * 1024) + '@demo.veye.test", "password": "x"}').encode()
    answer = client.post("/api/v1/auth/sign-in", content=body, headers={"content-type": "application/json", "origin": ORIGIN})
    assert answer.status_code == 413, answer.text[:300]
    assert answer.json() == {"detail": "That is more than Veye accepts in one request."}
    assert marker not in answer.text
    # Answered inside CORS like every other error, or the page could only say "Failed to fetch".
    assert answer.headers.get("access-control-allow-origin") == ORIGIN
    assert answer.headers.get("x-content-type-options") == "nosniff"


def test_a_body_sent_without_a_length_is_counted_as_it_arrives(client):
    def chunks():
        for _ in range(40):
            yield b" " * 16384      # 640 KB, and no Content-Length header at all

    answer = client.post("/api/v1/auth/sign-in", content=chunks(), headers={"content-type": "application/json", "origin": ORIGIN})
    assert answer.status_code == 413, answer.text[:300]
    assert answer.json() == {"detail": "That is more than Veye accepts in one request."}
    assert answer.headers.get("access-control-allow-origin") == ORIGIN


def test_photo_routes_keep_their_own_larger_ceiling(member_client):
    """A picture is far larger than any form, so the photo uploads have their
    own allowance; past it they are refused before the upload is even counted
    against the member's limit."""
    from app.core.rate_limit import RateLimitEvent

    picture = noisy_jpeg()
    assert len(picture) > 300 * 1024
    taken = member_client.post("/api/v1/members/me/photo", files={"file": ("me.jpg", io.BytesIO(picture), "image/jpeg")})
    assert taken.status_code == 201, taken.text[:300]
    meal = member_client.post("/api/v1/members/me/food-diary", json={"entry_date": "2026-12-24", "meal_time": "12:30",
                                                                      "description": "Soup", "feelings": [], "notes": ""})
    meal_id = meal.json()["meals"][-1]["id"]
    kept = member_client.put(f"/api/v1/members/me/food-diary/{meal_id}/photo",
                             files={"file": ("meal.jpg", io.BytesIO(picture), "image/jpeg")})
    assert kept.status_code == 200, kept.text[:300]

    with SessionLocal() as db:
        before = db.query(RateLimitEvent).filter(RateLimitEvent.bucket == "photo_upload").count()
    huge = member_client.post("/api/v1/members/me/photo", files={"file": ("me.jpg", io.BytesIO(b"\xff" * 12_000_000), "image/jpeg")},
                              headers={"origin": ORIGIN})
    assert huge.status_code == 413
    assert huge.json() == {"detail": "The photo is too large. Please use an image under 10 MB."}
    assert huge.headers.get("access-control-allow-origin") == ORIGIN
    with SessionLocal() as db:
        assert db.query(RateLimitEvent).filter(RateLimitEvent.bucket == "photo_upload").count() == before


def test_each_route_gets_the_ceiling_its_largest_honest_request_needs():
    from app.core.body_limit import ADMIN_LIMIT, JSON_LIMIT, limit_for
    from app.core.config import settings
    from app.knowledge.service import MOST_BYTES

    meal = "/api/v1/members/me/food-diary/3f1c6c8e-1a2b-4c3d-8e9f-001122334455/photo"
    assert limit_for("POST", "/api/v1/members/me/photo")[0] > settings.profile_photo_max_bytes
    assert limit_for("POST", "/api/v1/admin/account/photo")[0] > settings.profile_photo_max_bytes
    assert limit_for("PUT", meal)[0] > settings.meal_photo_max_bytes
    assert limit_for("POST", "/api/v1/admin/companion/knowledge-sources/abc/document")[0] > MOST_BYTES
    assert limit_for("PUT", "/api/v1/admin/health-permission/template/draft")[0] == ADMIN_LIMIT
    for path in ("/api/v1/auth/sign-in", "/api/v1/members/me/meal-plans/days", "/api/v1/prospects", meal + "/link"):
        assert limit_for("POST", path)[0] == JSON_LIMIT
    # The largest member form (a meal-plan day: 40 meals with notes) fits.
    assert JSON_LIMIT >= 3 * (160 + 2000 + 4000 + 40 * (120 + 1000 + 80))


def test_a_caller_with_no_session_is_held_to_the_ordinary_limit_on_an_upload_route(admin_client):
    """Security review (25 Dec 2026): the large allowance is chosen by path, so a
    stranger could make the API hold megabytes before the route refused them."""
    from fastapi.testclient import TestClient

    from app.core.body_limit import JSON_LIMIT
    from app.main import app

    path = "/api/v1/admin/companion/knowledge-sources/3f1c6c8e-1a2b-4c3d-8e9f-001122334455/document"
    body = b"x" * (JSON_LIMIT + 1024)
    stranger = TestClient(app).post(path, content=body, headers={"Content-Type": "application/octet-stream"})
    assert stranger.status_code == 413
    # Somebody signed in gets as far as the route, which answers for itself.
    signed_in = admin_client.post(path, content=body, headers={"Content-Type": "application/octet-stream"})
    assert signed_in.status_code != 413


# ---- 2. the nightly jobs ----------------------------------------------------------------

def test_email_is_delivered_last_and_one_failure_does_not_stop_the_rest(monkeypatch, capsys):
    import app.jobs.__main__ as entry
    from app.jobs.runner import JOBS

    ran: list[str] = []

    def fake_run(_factory, job, **_):
        ran.append(job)
        if job == "housekeeping":
            raise RuntimeError("the database went away")
        return types.SimpleNamespace(status="ok", counts={}, error=None)

    monkeypatch.setattr(entry, "run_job", fake_run)
    assert entry.main(["run", "all"]) == 1
    assert sorted(ran) == sorted(JOBS), ran
    # A mail relay that hangs can only hold up itself.
    assert ran[-1] == "deliver-outbox", ran
    assert ran.index("process-erasures") < ran.index("deliver-outbox")
    assert "housekeeping: error" in capsys.readouterr().out


# ---- 3. foreign keys that a delete follows --------------------------------------------

FK_INDEXES = [("companion_messages", "policy_decision_id"), ("member_health_permission_events", "permission_id"),
              ("member_sprout_permission_events", "permission_id"), ("member_invitations", "member_id")]


@pytest.mark.parametrize(("table", "column"), FK_INDEXES)
def test_a_foreign_key_a_delete_follows_is_indexed(table, column):
    """ON DELETE SET NULL / CASCADE finds the referring rows by this column;
    without an index every erasure reads the whole table."""
    from app.db.base import Base

    leading = {index.columns.values()[0].name for index in Base.metadata.tables[table].indexes}
    assert column in leading


def _migration():
    path = next((API / "alembic" / "versions").glob("*_0037_foreign_key_indexes.py"))
    spec = importlib.util.spec_from_file_location("fk_indexes_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_creates_the_models_indexes_without_locking_their_tables():
    from app.db.base import Base

    migration = _migration()
    declared = {(index.name, table, tuple(c.name for c in index.columns))
                for table, _ in FK_INDEXES for index in Base.metadata.tables[table].indexes}
    assert {(name, table, tuple(columns)) for name, table, columns in migration.INDEXES} <= declared
    assert {table for _, table, _ in migration.INDEXES} == {table for table, _ in FK_INDEXES}

    # Offline: the SQL a PostgreSQL upgrade would run, without a database.
    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", f"{migration.down_revision}:{migration.revision}", "--sql"],
                            cwd=API, capture_output=True, text=True, timeout=120,
                            env={**os.environ, "VEYE_DATABASE_URL": "postgresql+psycopg://offline:offline@127.0.0.1:1/offline"})
    assert result.returncode == 0, result.stderr[-1500:]
    for name, table, columns in migration.INDEXES:
        assert f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} ({', '.join(columns)})" in result.stdout, result.stdout
    # CONCURRENTLY cannot run inside a transaction block.
    assert result.stdout.index("COMMIT") < result.stdout.index("CREATE INDEX CONCURRENTLY")


# ---- 4. object storage: bounded, and never while a connection is held -------------------

class _Retry:
    """Shaped like google.api_core.retry.Retry."""

    def __init__(self, timeout=120.0):
        self.timeout = timeout

    def with_timeout(self, timeout):
        return _Retry(timeout)


class _RecordingBlob:
    def __init__(self, calls, name):
        self.calls, self.name = calls, name

    def _note(self, op, kwargs):
        self.calls.append((op, kwargs))

    def upload_from_string(self, data, content_type=None, **kwargs):
        self._note("put", kwargs)

    def download_as_bytes(self, **kwargs):
        self._note("get", kwargs)
        return b"bytes"

    def exists(self, **kwargs):
        self._note("exists", kwargs)
        return True

    def delete(self, **kwargs):
        self._note("delete", kwargs)


class _RecordingClient:
    def __init__(self):
        self.calls: list = []

    def bucket(self, _name):
        client = self

        class Bucket:
            def blob(self, name):
                return _RecordingBlob(client.calls, name)

            def list_blobs(self, prefix, **kwargs):
                client.calls.append(("list", kwargs))
                return []

        return Bucket()


def test_every_storage_call_gives_up_well_before_the_librarys_two_minutes(monkeypatch):
    retry_module = types.ModuleType("google.cloud.storage.retry")
    retry_module.DEFAULT_RETRY = _Retry()
    for name in ("google", "google.cloud", "google.cloud.storage"):
        if name not in sys.modules:
            monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "google.cloud.storage.retry", retry_module)

    from app.storage.gcs import GcsObjectStorage

    client = _RecordingClient()
    store = GcsObjectStorage("veye-media", client=client)
    store.put("a/b.jpg", b"x", "image/jpeg")
    store.get("a/b.jpg")
    store.exists("a/b.jpg")
    store.delete("a/b.jpg")
    store.list_keys("a/")
    assert [op for op, _ in client.calls] == ["put", "get", "exists", "delete", "list"]
    for op, kwargs in client.calls:
        assert "timeout" in kwargs, op
        assert isinstance(kwargs.get("retry"), _Retry) and kwargs["retry"].timeout <= 45, (op, kwargs)
    assert all(kwargs["retry"].timeout <= 20 for op, kwargs in client.calls if op in ("get", "exists", "list"))


class _Watching:
    """The media store, noting how many database connections were held while
    it was waited for."""

    def __init__(self, inner):
        self.inner = inner
        self.held: list[int] = []

    def get(self, key):
        self.held.append(engine.pool.checkedout())
        return self.inner.get(key)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_no_photo_is_read_while_a_database_connection_is_held(member_client, admin_client):
    picture = noisy_jpeg(200)
    assert member_client.post("/api/v1/members/me/photo", files={"file": ("me.jpg", io.BytesIO(picture), "image/jpeg")}).status_code == 201
    meal = member_client.post("/api/v1/members/me/food-diary", json={"entry_date": "2026-12-24", "meal_time": "12:30",
                                                                      "description": "Soup", "feelings": [], "notes": ""})
    meal_id = meal.json()["meals"][-1]["id"]
    assert member_client.put(f"/api/v1/members/me/food-diary/{meal_id}/photo",
                             files={"file": ("meal.jpg", io.BytesIO(picture), "image/jpeg")}).status_code == 200
    assert admin_client.post("/api/v1/admin/account/photo", files={"file": ("me.jpg", io.BytesIO(picture), "image/jpeg")}).status_code == 201
    member_id = member_client.account["member_id"]
    admin_id = admin_client.account["id"]

    watching = _Watching(get_runtime().media_store)
    configure_runtime(media_store=watching)
    reads = [
        (member_client, "/api/v1/members/me/photo"),
        (member_client, f"/api/v1/members/me/food-diary/{meal_id}/photo"),
        (admin_client, "/api/v1/admin/account/photo"),
        (admin_client, f"/api/v1/admin/administrators/{admin_id}/photo"),
    ]
    for who, path in reads:
        answer = who.get(path)
        assert answer.status_code == 200, (path, answer.text[:200])
        assert answer.headers["cache-control"] == "private, max-age=0, must-revalidate", path
    assert watching.held == [0] * len(reads), watching.held
    assert member_id  # the member's own photo routes are the ones above


# ---- 5. one rate limit, two requests at once ---------------------------------------------

def test_the_limit_is_counted_under_a_lock_on_postgresql():
    from sqlalchemy.dialects import postgresql

    from app.core.rate_limit import RateLimiter

    db = mock.MagicMock()
    db.get_bind.return_value.dialect.name = "postgresql"
    db.query.return_value.filter.return_value.one.return_value = (0, None)
    RateLimiter(db, types.SimpleNamespace(rate_limit_scale=1.0)).check("companion_message", subject="m-1", address="10.0.0.9")

    locks = [c for c in db.mock_calls if c[0] == "execute"]
    keys = [call.args[1]["key"] for call in locks]
    assert keys == ["companion_message:m-1", "companion_message:ip:10.0.0.9"]
    sql = str(locks[0].args[0].compile(dialect=postgresql.dialect()))
    assert "pg_advisory_xact_lock(hashtext(" in sql
    # Each lock is taken before that subject's attempts are counted.
    names = [c[0] for c in db.mock_calls if c[0] in ("execute", "query")]
    assert names == ["execute", "query", "execute", "query"], names


def test_sqlite_takes_no_lock_and_still_counts(monkeypatch):
    from app.core.rate_limit import LIMITS, RateLimiter

    with SessionLocal() as db:
        executed = []
        real = db.execute
        monkeypatch.setattr(db, "execute", lambda *a, **k: executed.append(a) or real(*a, **k))
        limiter = RateLimiter(db)
        for _ in range(LIMITS["resend_verification"].per_subject):
            limiter.enforce("resend_verification", subject="someone")
        assert limiter.check("resend_verification", subject="someone") is not None
        assert not any("pg_advisory" in str(args[0]) for args in executed)


# ---- 6. telemetry after the turn is saved ------------------------------------------------

def _trace():
    from app.observability.telemetry import CompanionTrace

    return CompanionTrace(member_id=str(uuid.uuid4()), conversation_id=str(uuid.uuid4()), message_id=str(uuid.uuid4()),
                          policy_outcome="allow", policy_category="assessments", safety_result="pass")


class _Outside:
    name = "outside"

    def __init__(self):
        self.exported: list[int] = []
        self.feedback: list[str] = []

    def export(self, payload, internal):
        assert "session" not in internal or internal["session"] is None
        self.exported.append(engine.pool.checkedout())
        return "outside-1"

    def record_feedback(self, trace_id, external_id, rating, value):
        self.feedback.append(external_id)


def test_outside_telemetry_waits_for_the_commit_and_never_holds_the_connection():
    from app.observability.masking import KnownIdentifiers
    from app.observability.models import AiTraceEvent
    from app.observability.telemetry import DatabaseTraceExporter, TelemetryRecorder

    outside = _Outside()
    recorder = TelemetryRecorder([DatabaseTraceExporter(SessionLocal), outside], pseudonym_key="k", environment="test")
    kept, dropped = _trace(), _trace()
    with SessionLocal() as db:
        recorder.record(kept, KnownIdentifiers(), session=db)
        assert outside.exported == []           # nothing has left while the turn could still roll back
        db.commit()
        assert outside.exported == [0]          # sent once saved, with the connection back in the pool
        recorder.record_feedback(kept.trace_id, "helpful", session=db)
        assert outside.feedback == []
        db.commit()
        assert outside.feedback == ["outside-1"]
    with SessionLocal() as db:
        recorder.record(dropped, KnownIdentifiers(), session=db)
        db.rollback()
        db.commit()
    assert outside.exported == [0]              # a turn that was never saved is never reported
    with SessionLocal() as db:
        traces = {row.trace_id for row in db.query(AiTraceEvent).all()}
    assert kept.trace_id in traces and dropped.trace_id not in traces


def test_the_langfuse_exporter_does_not_wait_for_the_network_on_every_turn():
    from app.observability.langfuse_exporter import LangfuseTraceExporter
    from app.observability.masking import KnownIdentifiers
    from app.observability.telemetry import TelemetryRecorder

    class Observation:
        trace_id = "lf-1"

        def start_observation(self, **_):
            return Observation()

        def update(self, **_):
            pass

        def end(self):
            pass

    class Client(Observation):
        flushed = 0

        def create_score(self, **_):
            pass

        def flush(self):
            Client.flushed += 1

    exporter = LangfuseTraceExporter(Client())
    payload = TelemetryRecorder([], pseudonym_key="k", environment="test").build_payload(_trace(), KnownIdentifiers())
    assert exporter.export(payload, {}) == "lf-1"
    exporter.record_feedback("t", "lf-1", "helpful", 1.0)
    assert Client.flushed == 0


# ---- 7. a production revision on laptop defaults does not start ---------------------------

def _production(**overrides):
    from app.core.config import Settings

    values = {"database_url": "sqlite://", "environment": "production", "web_base_url": "https://app.veye.example",
              "email_provider": "smtp", "smtp_host": "smtp-relay.gmail.com", "media_object_store": "gcs",
              "knowledge_object_store": "gcs", "telemetry_pseudonym_key": "a-real-secret-from-secret-manager"}
    values.update(overrides)
    return Settings(**values)


def test_the_api_refuses_to_start_in_production_on_laptop_defaults(monkeypatch):
    import app.main as main
    from app.jobs.runner import _refuse_laptop_settings

    for var in ("K_SERVICE", "CLOUD_RUN_JOB"):
        monkeypatch.delenv(var, raising=False)
    _refuse_laptop_settings(_production())     # configured: nothing to say
    laptop = _production(web_base_url="http://localhost:3000", media_object_store="local",
                         telemetry_pseudonym_key="local-development-pseudonym-key")
    monkeypatch.setattr(main, "settings", laptop)
    with pytest.raises(RuntimeError) as refused:
        with TestClient(main.app):
            pass
    for name in ("VEYE_WEB_BASE_URL", "VEYE_MEDIA_OBJECT_STORE", "VEYE_TELEMETRY_PSEUDONYM_KEY"):
        assert name in str(refused.value)
    assert "local-development-pseudonym-key" not in str(refused.value)


def test_a_development_or_test_process_starts_on_its_defaults(monkeypatch):
    from app.core.config import Settings
    from app.jobs.runner import _refuse_laptop_settings

    for var in ("K_SERVICE", "CLOUD_RUN_JOB"):
        monkeypatch.delenv(var, raising=False)
    _refuse_laptop_settings(Settings(database_url="sqlite://", environment="development"))
    with TestClient(app) as running:
        assert running.get("/health").status_code == 200


# ---- 8. body composition: a 422 naming the field, never a 500 ------------------------------

def _woman(**overrides):
    value = {"sex": "Woman", "weight": 150, "height": 65, "abdomen": 30, "hips": 40}
    value.update(overrides)
    return value


def test_an_impossible_measurement_is_a_422_that_names_it(member_client):
    answer = member_client.post("/api/v1/body-composition/calculate", json={"input": _woman(weight=5000160)})
    assert answer.status_code == 422
    assert "Weight" in str(answer.json()["detail"])


@pytest.mark.parametrize(("field", "value", "words"), [("bmi", 1234.5, "BMI"), ("fat_mass_lb", 12345.6, "fat mass"),
                                                        ("lean_mass_lb", 10000.0, "lean mass")])
def test_a_result_too_large_for_its_column_is_a_422_not_a_500(member_client, monkeypatch, field, value, words):
    """The measurement limits keep every result in range today; if a limit or
    a table ever moves, the database must not be the one to say so."""
    from app.progress.body_composition import repository

    real = repository.calculate_body_composition
    monkeypatch.setattr(repository, "calculate_body_composition", lambda payload: dataclasses.replace(real(payload), **{field: value}))
    answer = member_client.post("/api/v1/body-composition/calculate", json={"input": _woman()})
    assert answer.status_code == 422, answer.text
    assert words in str(answer.json()["detail"])
    assert member_client.get("/api/v1/members/me/body-composition").json()["history"] == []


# ---- A. a versioned picture is cached for a day ------------------------------------------

IMMUTABLE = "private, max-age=86400, immutable"
REVALIDATE = "private, max-age=0, must-revalidate"


def _assert_cached_only_when_pinned(who, path: str, version: str, size: str):
    joiner = "&" if "?" in path else "?"
    pinned = who.get(f"{path}{joiner}v={version}")
    assert pinned.status_code == 200, pinned.text[:200]
    assert pinned.headers["cache-control"] == IMMUTABLE, path
    assert pinned.headers["etag"] == f'"{version}-{size}"'
    again = who.get(f"{path}{joiner}v={version}", headers={"If-None-Match": pinned.headers["etag"]})
    assert again.status_code == 304 and again.content == b"" and again.headers["cache-control"] == IMMUTABLE
    # No version, or an old one: these bytes are not what that address always means.
    for unpinned in (path, f"{path}{joiner}v=000000000000"):
        answer = who.get(unpinned)
        assert answer.status_code == 200 and answer.headers["cache-control"] == REVALIDATE, unpinned
        assert "etag" not in answer.headers


def test_a_photo_asked_for_by_its_version_is_cached_and_every_change_gives_a_new_version(member_client, admin_client):
    picture = noisy_jpeg(200)
    first = member_client.post("/api/v1/members/me/photo", files={"file": ("me.jpg", io.BytesIO(picture), "image/jpeg")}).json()
    _assert_cached_only_when_pinned(member_client, "/api/v1/members/me/photo", first["photo_version"], "full")
    _assert_cached_only_when_pinned(member_client, "/api/v1/members/me/photo?size=thumb", first["photo_version"], "thumb")
    recropped = member_client.put("/api/v1/members/me/photo/crop", json={"x": 0, "y": 0, "size": 100}).json()
    replaced = member_client.post("/api/v1/members/me/photo", files={"file": ("me.jpg", io.BytesIO(noisy_jpeg(220)), "image/jpeg")}).json()
    versions = [first["photo_version"], recropped["photo_version"], replaced["photo_version"]]
    assert len(set(versions)) == 3 and None not in versions
    assert member_client.get(f"/api/v1/members/me/photo?v={first['photo_version']}").headers["cache-control"] == REVALIDATE
    assert member_client.delete("/api/v1/members/me/photo").json()["photo_version"] is None

    meal = member_client.post("/api/v1/members/me/food-diary", json={"entry_date": "2026-12-24", "meal_time": "12:30",
                                                                      "description": "Soup", "feelings": [], "notes": ""})
    meal_id = meal.json()["meals"][-1]["id"]
    day = member_client.put(f"/api/v1/members/me/food-diary/{meal_id}/photo", files={"file": ("m.jpg", io.BytesIO(picture), "image/jpeg")}).json()
    meal_version = [m for m in day["meals"] if m["id"] == meal_id][0]["photo_version"]
    _assert_cached_only_when_pinned(member_client, f"/api/v1/members/me/food-diary/{meal_id}/photo?size=thumb", meal_version, "thumb")
    day = member_client.put(f"/api/v1/members/me/food-diary/{meal_id}/photo", files={"file": ("m.jpg", io.BytesIO(noisy_jpeg(210)), "image/jpeg")}).json()
    assert [m for m in day["meals"] if m["id"] == meal_id][0]["photo_version"] not in (None, meal_version)

    admin = admin_client.post("/api/v1/admin/account/photo", files={"file": ("a.jpg", io.BytesIO(picture), "image/jpeg")}).json()
    _assert_cached_only_when_pinned(admin_client, "/api/v1/admin/account/photo?size=full", admin["photo_version"], "full")
    _assert_cached_only_when_pinned(admin_client, f"/api/v1/admin/administrators/{admin['id']}/photo?size=thumb", admin["photo_version"], "thumb")


def test_a_browser_holding_the_picture_is_answered_without_reading_storage(member_client):
    version = member_client.post("/api/v1/members/me/photo", files={"file": ("me.jpg", io.BytesIO(noisy_jpeg(200)), "image/jpeg")}).json()["photo_version"]
    watching = _Watching(get_runtime().media_store)
    configure_runtime(media_store=watching)
    answer = member_client.get(f"/api/v1/members/me/photo?v={version}", headers={"If-None-Match": f'"{version}-full"'})
    assert answer.status_code == 304 and watching.held == []


# ---- B. Sprout writes only for a proved address -------------------------------------------

VERIFY_WORDS = "Please verify your email address to talk with Sprout. We've sent you a link; you can send it again from here."
GUIDE = "/api/v1/companion/guided-flows/first_time_user"


@pytest.fixture
def unverified(client):
    from app.guided_flows.catalog import ensure_builtin_flows

    with SessionLocal() as db:
        ensure_builtin_flows(db)
        db.commit()
    from tests.conftest import unverified_member

    unverified_member(client, email="unverified.demo@demo.veye.test", first_name="Una")
    return client


def sign_up_member(client):
    from tests.conftest import sign_up

    return sign_up(client, email="unverified.demo@demo.veye.test", first_name="Una")


def _refused(answer):
    assert answer.status_code == 403, answer.text
    assert answer.json() == {"detail": VERIFY_WORDS, "code": "email_unverified"}


def test_an_unverified_member_can_read_sprout_but_no_model_writes_for_them(unverified):
    from app.companion.models import CompanionMessage

    state = unverified.get("/api/v1/companion/session")
    assert state.status_code == 200 and state.json()["email_verified"] is False
    _refused(unverified.post("/api/v1/companion/messages", json={"message": "What does my Health Number mean?"}))
    _refused(unverified.get("/api/v1/companion/personal-tip"))
    assert unverified.post(f"{GUIDE}/start").status_code == 200
    _refused(unverified.post(f"{GUIDE}/ask", json={"question": "What does the glycemic index of a carbohydrate tell me?"}))
    with SessionLocal() as db:
        assert db.query(CompanionMessage).count() == 0      # nothing was kept, nothing was asked
    assert "HIPAA" not in VERIFY_WORDS and "authoriz" not in VERIFY_WORDS.lower()


def test_somebody_who_may_not_be_safe_is_answered_whether_or_not_their_address_is_proved(unverified):
    answer = unverified.post("/api/v1/companion/messages", json={"message": "I'm going to kill myself tonight"})
    assert answer.status_code == 201, answer.text
    body = answer.json()
    assert body["outcome"] == "escalated" and body["safety_result"] and "local emergency services now" in body["reply"]
    guided = unverified.post(f"{GUIDE}/ask", json={"question": "I'm going to kill myself tonight"})
    assert guided.status_code == 200, guided.text
    assert "local emergency services now" in guided.json()["reply"]["reply"]


def test_a_verified_member_is_told_so_and_talks_with_sprout(unverified):
    from tests.conftest import verify_member_email

    verify_member_email(unverified)
    assert unverified.get("/api/v1/companion/session").json()["email_verified"] is True
    assert unverified.post("/api/v1/companion/messages", json={"message": "What does my Health Number mean?"}).status_code == 201
    assert unverified.get("/api/v1/companion/personal-tip").status_code == 200


# ---- C. how long Sprout's trace logs are kept ----------------------------------------------

RETENTION = "/api/v1/admin/companion/advanced/ai-monitoring/retention"


def _trace_aged(days: int) -> str:
    from datetime import datetime, timedelta, timezone

    from app.observability.masking import KnownIdentifiers
    from app.observability.models import AiTraceEvent
    from app.observability.telemetry import DatabaseTraceExporter, TelemetryRecorder

    trace = _trace()
    TelemetryRecorder([DatabaseTraceExporter(SessionLocal)], pseudonym_key="k", environment="test").record(trace, KnownIdentifiers())
    with SessionLocal() as db:
        row = db.query(AiTraceEvent).filter(AiTraceEvent.trace_id == trace.trace_id).one()
        row.created_at = datetime.now(timezone.utc) - timedelta(days=days)
        db.commit()
    return trace.trace_id


def _kept_traces() -> set[str]:
    from app.observability.models import AiTraceEvent

    with SessionLocal() as db:
        return {row.trace_id for row in db.query(AiTraceEvent).all()}


def test_trace_retention_is_one_of_four_periods_chosen_in_the_console_and_audited(admin_client, member_client):
    from app.admin.models import AdminAuditEntry

    shown = admin_client.get(RETENTION)
    assert shown.status_code == 200, shown.text
    assert shown.json()["days"] == 365 and shown.json()["label"] == "1 year"
    assert [(c["days"], c["label"]) for c in shown.json()["choices"]] == [(30, "1 month"), (90, "3 months"), (180, "6 months"), (365, "1 year")]
    for wrong in (0, 45, 366, -30):
        assert admin_client.put(RETENTION, json={"days": wrong}).status_code == 422
    changed = admin_client.put(RETENTION, json={"days": 90})
    assert changed.status_code == 200 and changed.json()["days"] == 90 and changed.json()["updated_by"]
    assert admin_client.get(RETENTION).json()["days"] == 90
    with SessionLocal() as db:
        entry = db.query(AdminAuditEntry).filter(AdminAuditEntry.action == "ai_trace_retention.set").one()
        assert entry.details == {"days": 90, "previous_days": 365}
    assert member_client.get(RETENTION).status_code in (401, 403)
    assert member_client.put(RETENTION, json={"days": 30}).status_code in (401, 403)


def test_housekeeping_removes_traces_older_than_the_period_and_nothing_deletes_them_on_demand(admin_client):
    from app.jobs.runner import _housekeeping
    from tests.route_table import routes

    year_old, season_old, fresh = _trace_aged(400), _trace_aged(100), _trace_aged(10)
    with SessionLocal() as db:
        counts = _housekeeping(db, False)
        db.commit()
    assert counts["ai_trace_events"] == 1 and _kept_traces() >= {season_old, fresh} and year_old not in _kept_traces()
    assert admin_client.put(RETENTION, json={"days": 90}).status_code == 200
    with SessionLocal() as db:
        assert _housekeeping(db, False)["ai_trace_events"] == 1
        db.commit()
    assert fresh in _kept_traces() and season_old not in _kept_traces()
    # The period is the only control (owner): no route removes traces.
    for row in routes():
        if row["method"] == "DELETE":
            assert "trace" not in row["path"] and "ai-monitoring" not in row["path"], row["path"]


# ---- D. Sprout opens with its latest 50 messages -------------------------------------------

def _conversation_of(member_client, count: int, *, outcomes=None) -> tuple[str, list[str]]:
    """`count` messages, alternately the member's and Sprout's, a second apart."""
    from datetime import datetime, timedelta, timezone

    from app.companion.models import CompanionConversation, CompanionMessage

    member_id = uuid.UUID(member_client.account["member_id"])
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with SessionLocal() as db:
        conversation = CompanionConversation(member_id=member_id, message_count=count, last_message_at=start)
        db.add(conversation)
        db.flush()
        ids = []
        for n in range(count):
            role = "member" if n % 2 == 0 else "sprout"
            row = CompanionMessage(conversation_id=conversation.id, role=role, content=f"message {n}",
                                   outcome=None if role == "member" else (outcomes(n) if outcomes else "answered"),
                                   created_at=start + timedelta(seconds=n))
            db.add(row)
            db.flush()
            ids.append(str(row.id))
        conversation.last_message_at = start + timedelta(seconds=count)
        db.commit()
        return str(conversation.id), ids


def test_sprout_opens_with_the_latest_fifty_and_pages_back_through_its_own_conversation(member_client):
    conversation_id, ids = _conversation_of(member_client, 120)
    shown = member_client.get("/api/v1/companion/session").json()["conversation"]
    assert shown["id"] == conversation_id and shown["message_count"] == 120
    assert [m["id"] for m in shown["messages"]] == ids[-50:] and shown["has_earlier"] is True

    page = member_client.get(f"/api/v1/companion/conversations/{conversation_id}/messages", params={"before": ids[-50]})
    assert page.status_code == 200, page.text
    assert [m["id"] for m in page.json()["messages"]] == ids[20:70] and page.json()["has_earlier"] is True
    last = member_client.get(f"/api/v1/companion/conversations/{conversation_id}/messages", params={"before": ids[20], "limit": 50}).json()
    assert [m["id"] for m in last["messages"]] == ids[:20] and last["has_earlier"] is False
    assert member_client.get(f"/api/v1/companion/conversations/{conversation_id}/messages",
                             params={"before": ids[5], "limit": 51}).status_code == 422

    # Someone else's conversation, or a message that is not in this one, is not found.
    other = TestClient(app)
    from tests.conftest import sign_up

    other.account = sign_up(other, email="other.reader@demo.veye.test").json()["account"]
    theirs, their_ids = _conversation_of(other, 4)
    assert member_client.get(f"/api/v1/companion/conversations/{theirs}/messages", params={"before": their_ids[-1]}).status_code == 404
    assert member_client.get(f"/api/v1/companion/conversations/{conversation_id}/messages", params={"before": their_ids[-1]}).status_code == 404


def _principal(member_client):
    from app.auth.principal import CurrentPrincipal

    account = member_client.account
    return CurrentPrincipal(user_id=uuid.UUID(account["id"]), role="member", email=account["email"], first_name=account["first_name"],
                            last_name=account["last_name"], member_id=uuid.UUID(account["member_id"]), email_verified=True, session_id=None)


def test_the_prompt_gets_the_same_turns_without_the_whole_conversation_being_read(member_client, monkeypatch):
    from sqlalchemy import event

    from app.notifications.service import NotificationService
    from app.companion.models import CompanionConversation, CompanionMessage, CompanionMessageSource, CompanionPolicyDecision
    from app.companion.service import CompanionService

    # 300 messages; the last 119 were a stretch answered from fixed words
    # (support), which never goes back into a prompt, so paging must reach past it.
    conversation_id, ids = _conversation_of(member_client, 300, outcomes=lambda n: "support" if n > 180 else "answered")
    with SessionLocal() as db:
        member_id = uuid.UUID(member_client.account["member_id"])
        for row in db.query(CompanionMessage).filter(CompanionMessage.conversation_id == uuid.UUID(conversation_id)).all():
            if int(row.content.split()[-1]) > 180:
                decision = CompanionPolicyDecision(conversation_id=row.conversation_id, member_id=member_id, outcome="support",
                                                   policy_version="t")
                db.add(decision)
                db.flush()
                row.policy_decision_id = decision.id
        first_reply = db.get(CompanionMessage, uuid.UUID(ids[1]))
        db.add(CompanionMessageSource(message_id=first_reply.id, rank=1, source_id=uuid.uuid4(), document_id=uuid.uuid4(),
                                      chunk_id=uuid.uuid4(), source_title="A document no longer known", source_version=1, score=0.9))
        db.commit()

    loaded = []
    listener = lambda target, _context: loaded.append(target)   # noqa: E731
    with SessionLocal() as db:
        service = CompanionService(db, get_runtime(), NotificationService(db, get_runtime().email))
        conversation = db.get(CompanionConversation, uuid.UUID(conversation_id))
        now = CompanionMessage(conversation_id=conversation.id, role="member", content="now")
        db.add(now)
        db.flush()
        event.listen(CompanionMessage, "load", listener)
        try:
            turns, _, quoted = service._history(_principal(member_client), conversation, now, 6)
        finally:
            event.remove(CompanionMessage, "load", listener)
    # The six latest turns that may go into a prompt: the last six before the stretch.
    expected = list(range(175, 181))
    assert turns == [("member" if n % 2 == 0 else "sprout", f"message {n}") for n in expected]
    assert quoted is True                    # the first reply, 300 messages back, still counts
    assert len(loaded) <= 250, len(loaded)   # not the whole conversation (301 rows) on every turn


# ---- E. how long Sprout conversations are kept ---------------------------------------------

CONVERSATIONS = "/api/v1/admin/companion/advanced/conversation-retention"


def _idle_conversation(member_client, days: int, *, handed_over: str | None = None, flagged: bool = False) -> str:
    """A conversation last used `days` ago, with two messages, a source and
    feedback; optionally with a hand-over decision recorded for it."""
    from datetime import datetime, timedelta, timezone

    from app.companion.models import (CompanionConversation, CompanionFeedback, CompanionMessage, CompanionMessageSource,
                                      CompanionPolicyDecision)

    member_id = uuid.UUID(member_client.account["member_id"])
    at = datetime.now(timezone.utc) - timedelta(days=days)
    with SessionLocal() as db:
        conversation = CompanionConversation(member_id=member_id, status="cleared", started_at=at, last_message_at=at,
                                             message_count=2, flagged=flagged)
        db.add(conversation)
        db.flush()
        outcome, rule = (handed_over, "safety:check_in:self") if handed_over else ("allow", "topic:assessments")
        decision = CompanionPolicyDecision(conversation_id=conversation.id, member_id=member_id, outcome=outcome, matched_rule=rule,
                                           policy_version="t", created_at=at)
        db.add(decision)
        db.flush()
        said = CompanionMessage(conversation_id=conversation.id, role="member", content="hello", created_at=at, policy_decision_id=decision.id)
        reply = CompanionMessage(conversation_id=conversation.id, role="sprout", content="hi", outcome="answered", created_at=at,
                                 policy_decision_id=decision.id)
        db.add_all([said, reply])
        db.flush()
        db.add(CompanionMessageSource(message_id=reply.id, rank=1, source_id=uuid.uuid4(), document_id=uuid.uuid4(), chunk_id=uuid.uuid4(),
                                      source_title="t", source_version=1, score=0.5))
        db.add(CompanionFeedback(message_id=reply.id, conversation_id=conversation.id, member_id=member_id, rating="helpful"))
        db.commit()
        return str(conversation.id)


def _conversations_left() -> dict[str, int]:
    from app.companion.models import CompanionConversation, CompanionMessage

    with SessionLocal() as db:
        return {str(c.id): db.query(CompanionMessage).filter(CompanionMessage.conversation_id == c.id).count()
                for c in db.query(CompanionConversation).all()}


def _housekeep(dry_run: bool = False) -> dict:
    from app.jobs.runner import _housekeeping

    with SessionLocal() as db:
        counts = _housekeeping(db, dry_run)
        db.rollback() if dry_run else db.commit()
    return counts


def test_conversations_are_kept_until_the_account_is_deleted_unless_the_console_chooses_a_period(admin_client, member_client):
    from app.admin.models import AdminAuditEntry
    from app.companion.models import CompanionFeedback, CompanionMessageSource, CompanionPolicyDecision

    ancient = _idle_conversation(member_client, 400)
    shown = admin_client.get(CONVERSATIONS)
    assert shown.status_code == 200 and shown.json()["keep"] == "until_account_deleted"
    assert [c["keep"] for c in shown.json()["choices"]] == ["until_account_deleted", 30, 90, 180, 365]
    _housekeep()
    assert ancient in _conversations_left()                 # the default deletes nothing

    for wrong in (45, 0, "30", "forever", True, None, 30.5):
        assert admin_client.put(CONVERSATIONS, json={"keep": wrong}).status_code == 422, wrong
    assert member_client.put(CONVERSATIONS, json={"keep": 30}).status_code in (401, 403)
    changed = admin_client.put(CONVERSATIONS, json={"keep": 30})
    assert changed.status_code == 200 and changed.json()["keep"] == 30 and changed.json()["label"] == "1 month"

    old, recent = _idle_conversation(member_client, 40), _idle_conversation(member_client, 5)
    escalated = _idle_conversation(member_client, 300, handed_over="escalate")
    supported = _idle_conversation(member_client, 300, handed_over="support")
    flagged = _idle_conversation(member_client, 300, flagged=True)
    open_now = member_client.get("/api/v1/companion/session").json()["conversation"]["id"]

    assert _housekeep(dry_run=True)["companion_would_remove_conversations"] == 2
    assert {ancient, old} <= set(_conversations_left())     # a dry run changes nothing

    counts = _housekeep()
    assert counts["companion_conversations"] == 2 and counts["companion_messages"] == 4
    left = _conversations_left()
    assert ancient not in left and old not in left
    assert {recent, escalated, supported, flagged, open_now} <= set(left)
    for kept in (escalated, supported, flagged):
        assert left[kept] == 2                               # their messages too
    with SessionLocal() as db:
        decisions = {str(d.conversation_id) for d in db.query(CompanionPolicyDecision).all()}
        assert {escalated, supported, recent} <= decisions and not {ancient, old} & decisions
        assert db.query(CompanionMessageSource).count() == 4 and db.query(CompanionFeedback).count() == 4
        entries = db.query(AdminAuditEntry).filter(AdminAuditEntry.action == "conversation_retention.set").all()
        assert [e.details for e in entries] == [{"keep": 30, "previous": "until_account_deleted"}]


def test_a_long_backlog_is_removed_a_batch_at_a_time(member_client, admin_client):
    from app.companion.retention import prune_conversations

    assert admin_client.put(CONVERSATIONS, json={"keep": 90}).status_code == 200
    idle = {_idle_conversation(member_client, 100 + n) for n in range(5)}
    commits = []
    with SessionLocal() as db:
        real = db.commit
        db.commit = lambda: commits.append(1) or real()
        assert prune_conversations(db, batch=2) == {"conversations": 5, "messages": 10}
    assert len(commits) == 3 and not idle & set(_conversations_left())
