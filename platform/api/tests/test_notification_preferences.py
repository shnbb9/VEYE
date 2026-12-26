"""Email preferences under two quick taps (human test, 26 Dec 2026): both
requests found no row, both inserted, and the second answered 500."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.auth.models import UserAccount
from app.db.session import SessionLocal
from app.main import app
from app.notifications.models import NotificationPreference
from app.notifications.service import NotificationService
from tests.conftest import sign_up


def _member(email: str) -> UserAccount:
    assert sign_up(TestClient(app), email=email).status_code == 201
    db = SessionLocal()
    try:
        return db.query(UserAccount).filter(UserAccount.email == email).one()
    finally:
        db.close()


def test_a_preference_written_meanwhile_by_another_request_is_updated_not_duplicated(client):
    user = _member("taps.twice@demo.veye.test")
    db = SessionLocal()
    try:
        db.query(NotificationPreference).filter(NotificationPreference.user_id == user.id).delete()
        db.commit()
        service = NotificationService(db, provider=None, daily_cap=0)

        # Another request inserts the row between this one's look and its insert.
        real_query, raced = db.query, {"done": False}

        def look_then_race(*entities):
            found = real_query(*entities)
            if entities and entities[0] is NotificationPreference and not raced["done"]:
                raced["done"] = True
                other = SessionLocal()
                try:
                    other.add(NotificationPreference(user_id=user.id, kind="welcome", email_enabled=True))
                    other.commit()
                finally:
                    other.close()
            return found

        db.query = look_then_race
        try:
            service.set_preference(user.id, "welcome", False)
            db.commit()
        finally:
            db.query = real_query
        rows = (db.query(NotificationPreference)
                .filter(NotificationPreference.user_id == user.id, NotificationPreference.kind == "welcome").all())
        assert raced["done"]
        assert len(rows) == 1 and rows[0].email_enabled is False
    finally:
        db.close()


def test_saving_the_same_preference_twice_keeps_one_row(client):
    user = _member("taps.again@demo.veye.test")
    db = SessionLocal()
    try:
        service = NotificationService(db, provider=None, daily_cap=0)
        service.set_preference(user.id, "welcome", True)
        service.set_preference(user.id, "welcome", False)
        db.commit()
        rows = (db.query(NotificationPreference)
                .filter(NotificationPreference.user_id == user.id, NotificationPreference.kind == "welcome").all())
        assert len(rows) == 1 and rows[0].email_enabled is False
    finally:
        db.close()
