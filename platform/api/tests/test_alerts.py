"""The team hears that Veye itself is not well: once for each thing, never with
anything of a person in it, and never instead of answering that person."""

from datetime import datetime, timedelta, timezone

import pytest

from app.alerts import service
from app.alerts.models import SystemAlert
from app.core.runtime import get_runtime
from app.db.session import SessionLocal
from app.jobs import runner
from app.jobs.models import ScheduledJobRun
from app.notifications.models import Notification, NotificationOutbox
from app.observability.models import AiTraceEvent

ALERTS = "/api/v1/admin/alerts"


def watch() -> dict:
    with SessionLocal() as db:
        out = service.watch(db, get_runtime())
        db.commit()
        return out


def emails() -> list[Notification]:
    with SessionLocal() as db:
        return db.query(Notification).filter(Notification.kind == "system_alert").order_by(Notification.created_at).all()


def open_rows() -> list[SystemAlert]:
    with SessionLocal() as db:
        return db.query(SystemAlert).filter(SystemAlert.settled_at.is_(None)).all()


def later(**by) -> None:
    """Move every alert back, as if that much time had gone by."""
    with SessionLocal() as db:
        for row in db.query(SystemAlert).all():
            row.first_at, row.last_at = row.first_at - timedelta(**by), row.last_at - timedelta(**by)
            row.told_at = row.told_at - timedelta(**by) if row.told_at else None
            row.settled_at = row.settled_at - timedelta(**by) if row.settled_at else None
        db.commit()


@pytest.fixture
def breaks(monkeypatch):
    """A route that fails with somebody's words in the error."""
    from app.members import bell

    def fail(*args, **kwargs):
        raise ValueError("Aditya wrote: my Health Number is 7")

    monkeypatch.setattr(bell, "_bell", fail)


def test_a_failed_request_is_answered_and_noted_without_anything_of_the_person(member_client, breaks):
    for _ in range(3):
        assert member_client.get("/api/v1/members/me/bell").status_code == 500
    [row] = open_rows()
    assert (row.kind, row.place, row.detail, row.times) == ("request_failed", "GET /api/v1/members/me/bell", "ValueError", 3)
    assert watch()["told"] == 1 and watch()["told"] == 0, "one email, not one for each look"
    [mail] = emails()
    assert "3 times" in mail.body_text and "Aditya" not in mail.body_text + mail.body_html and "Health Number" not in mail.body_text


def test_the_place_never_carries_an_id_a_token_or_an_address():
    assert service.place_of("GET", "/api/v1/admin/members/0f1e2d3c-aaaa-4bbb-8ccc-123456789abc/photo") == "GET /api/v1/admin/members/\u2026/photo"
    assert "maya" not in service.place_of("GET", "/api/v1/x/Maya.Demo@veye.test")
    assert service.place_of("POST", "/api/v1/prospects/Zk3-9fQ_tokenvalue") == "POST /api/v1/prospects/\u2026"


def test_an_alert_that_cannot_be_kept_still_leaves_the_person_their_answer(member_client, breaks, monkeypatch):
    def no_database():
        raise RuntimeError("no database")

    monkeypatch.setattr(service, "SessionLocal", no_database)
    answer = member_client.get("/api/v1/members/me/bell")
    assert answer.status_code == 500 and "Something went wrong on our side" in answer.json()["detail"]


def test_a_failed_job_is_told_once_closes_by_itself_and_is_told_again_after_a_day(client):
    def run(status):
        with SessionLocal() as db:
            db.add(ScheduledJobRun(job="housekeeping", status=status, error="OperationalError: secret words" if status == "error" else None))
            db.commit()

    run("error")
    assert watch() == {"found": 1, "stopped": 0, "told": 1}
    [row] = open_rows()
    assert (row.kind, row.place, row.detail) == ("job_failed", "housekeeping", "OperationalError")
    later(hours=25)
    assert watch()["told"] == 1, "it still goes on a day later"
    run("ok")
    assert watch() == {"found": 0, "stopped": 1, "told": 0} and open_rows() == []
    run("error")
    assert watch()["told"] == 0, "back within six hours: the same story"
    later(hours=7)
    run("ok")
    watch()
    run("error")
    assert watch()["told"] == 1


def test_emails_that_do_not_leave_sprout_without_an_answer_and_nothing_for_what_is_no_fault(client):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        mail = Notification(kind="welcome", subject="s", body_text="t")
        db.add(mail)
        db.flush()
        db.add(NotificationOutbox(notification_id=mail.id, to_email="a@demo.veye.test", provider="memory", status="retry", attempts=1))
        for _ in range(5):
            db.add(AiTraceEvent(trace_id="t", environment="test", member_ref="m", session_ref="s", policy_outcome="allow", safety_result="x",
                                error_category="daily_limit", payload={}, created_at=now))
        db.commit()
    assert watch()["found"] == 0, "one refused try and a spent limit are ordinary"
    with SessionLocal() as db:
        db.query(NotificationOutbox).filter(NotificationOutbox.attempts == 1).update({"status": "failed"})
        for _ in range(3):
            db.add(AiTraceEvent(trace_id="t", environment="test", member_ref="m", session_ref="s", policy_outcome="allow", safety_result="x",
                                error_category="provider_timeout", payload={}, created_at=now))
        db.commit()
    assert watch()["told"] == 2
    assert {row.kind for row in open_rows()} == {"email_stuck", "sprout_silent"}
    [mail] = emails()
    assert "and 1 more" in mail.subject, "one email for both"


def test_the_console_sees_settles_and_decides_who_is_told(admin_client, member_client, breaks):
    member_client.get("/api/v1/members/me/bell")
    seen = admin_client.get(ALERTS).json()
    [alert] = seen["open"]
    assert alert["title"] and alert["advice"] and not alert["closes_itself"] and seen["email_on"] and "@" in seen["email"]

    saved = admin_client.put(f"{ALERTS}/settings", json={"email_on": False, "email": "Tech@Demo.Veye.Test"}).json()
    assert (saved["email_on"], saved["email"]) == (False, "tech@demo.veye.test")
    assert watch()["told"] == 0 and emails() == []
    admin_client.put(f"{ALERTS}/settings", json={"email_on": True, "email": "tech@demo.veye.test"})
    assert watch()["told"] == 1
    with SessionLocal() as db:
        assert db.query(NotificationOutbox).join(Notification).filter(Notification.kind == "system_alert").one().to_email == "tech@demo.veye.test"

    after = admin_client.post(f"{ALERTS}/{alert['id']}/settle").json()
    assert after["open"] == [] and after["settled"][0]["settled_by"]
    member_client.get("/api/v1/members/me/bell")
    assert len(admin_client.get(ALERTS).json()["open"]) == 1, "it happened again: a new one"
    assert admin_client.post(f"{ALERTS}/test").json() == {"to": "tech@demo.veye.test"}


def test_nobody_but_an_administrator(member_client):
    for method, path in (("get", ALERTS), ("post", f"{ALERTS}/test"), ("put", f"{ALERTS}/settings")):
        assert getattr(member_client, method)(path).status_code in (401, 403)


def test_the_look_comes_after_the_jobs_it_judges_and_before_the_email_goes():
    assert runner.SCHEDULE[-2:] == ("watch", "deliver-outbox")
