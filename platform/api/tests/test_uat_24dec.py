"""UAT sheet rows 21, 24, 25 and 26 (re-test of 24 Dec 2026)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.food.models import FoodDiaryEntry
from app.food_choices import catalog
from app.main import app
from tests.conftest import MEMBER_PASSWORD, sign_in, sign_up, verify_member_email

DIARY = "/api/v1/members/me/food-diary"
EXPORT = "/api/v1/members/me/export"
FIGURES = ("protein_g", "carbs_g", "fat_g", "kcal")


# ---------------------------------------------------------------- row 25
def test_with_the_estimate_off_no_figure_is_calculated_stored_returned_or_exported(member_client):
    """The screen hid the prototype's macro estimate on 22 Dec; the API still
    worked it out, kept it, sent it and put it in the download."""
    day = "2026-10-01"
    view = member_client.post(DIARY, json={"entry_date": day, "meal_time": "08:00", "description": "A glass of water"}).json()
    meal = view["meals"][0]
    assert all(meal[f] is None for f in FIGURES)
    assert view["totals"] is None and view["history"][0]["kcal"] is None
    with SessionLocal() as db:
        row = db.query(FoodDiaryEntry).one()
        assert (row.protein_g, row.carbs_g, row.fat_g, row.kcal, row.estimate_version) == (None, None, None, None, None)
    assert member_client.post(f"{DIARY}/estimate", json={"description": "chicken"}).json() == {"estimate": None}

    edited = member_client.put(f"{DIARY}/{meal['id']}", json={"entry_date": day, "meal_time": "08:15", "description": "Salmon"}).json()
    assert all(edited["meals"][0][f] is None for f in FIGURES)
    feedback = member_client.get(f"{DIARY}/feedback", params={"date": day}).json()["text"]
    assert "kcal" not in feedback and "You logged 1 meal" in feedback

    exported = member_client.get(EXPORT).json()["food_diary"][0]
    assert exported["description"] == "Salmon" and not set(FIGURES) & set(exported)


def test_a_figure_stored_before_the_switch_is_never_sent(member_client):
    """Rows saved while the estimate was on keep their figures in the database
    (wiping them is the owner's call) but nothing reads them out."""
    from uuid import UUID
    from datetime import date

    with SessionLocal() as db:
        db.add(FoodDiaryEntry(member_id=UUID(member_client.account["member_id"]), entry_date=date(2026, 9, 1), meal_time="09:00",
                              description="Eggs", feelings=[], notes="", protein_g=6, carbs_g=1, fat_g=5, kcal=73,
                              estimate_version="fdx-prototype-1"))
        db.commit()
    day = member_client.get(DIARY, params={"date": "2026-09-01"}).json()
    assert all(day["meals"][0][f] is None for f in FIGURES) and day["totals"] is None
    # The entry itself: "73" on the whole file also matches the time it was saved.
    exported = member_client.get(EXPORT).json()["food_diary"][0]
    assert exported["description"] == "Eggs" and not set(FIGURES) & set(exported) and 73 not in exported.values()


# ---------------------------------------------------------------- row 24
def test_the_download_carries_food_choices_and_sprout_conversations_as_the_member_saw_them(member_client):
    saved = member_client.put("/api/v1/members/me/food-choices/selections",
                              json={"sex": catalog.SEXES[0], "selections": {}, "write_ins": {}})
    assert saved.status_code == 200, saved.text
    verify_member_email(member_client)  # Sprout writes for a proved address only (24 Dec 2026)
    sent = member_client.post("/api/v1/companion/messages", json={"message": "What is a good breakfast?"})
    assert sent.status_code == 201, sent.text
    reply_id = sent.json()["reply_message_id"]
    rated = member_client.post(f"/api/v1/companion/messages/{reply_id}/feedback",
                               json={"rating": "helpful", "reason": None, "comment": "Thanks"})
    assert rated.status_code == 200, rated.text

    export = member_client.get(EXPORT).json()
    assert export["food_choices"]["selections"][0]["sex"] == catalog.SEXES[0]
    assert "how_to_plans" in export["food_choices"]
    [conversation] = export["sprout_conversations"]
    said = conversation["messages"]
    assert said[0] == {**said[0], "from": "you", "text": "What is a good breakfast?"}
    assert said[1]["from"] == "Sprout" and said[1]["text"] and said[1]["your_rating"]["comment"] == "Thanks"
    # Nothing the console adds is the member's to receive.
    flat = str(conversation)
    for console_only in ("flagged", "reviewed", "priority", "provider", "model", "latency", "safety", "outcome", "tokens"):
        assert console_only not in flat, console_only


# ---------------------------------------------------------------- row 21
def _password_mail(mailbox) -> list:
    return [m for m in mailbox.sent if m.subject == "Your Veye password was changed"]


def test_changing_the_password_in_settings_tells_the_mailbox(member_client, mailbox):
    before = len(_password_mail(mailbox))
    changed = member_client.post("/api/v1/members/me/password",
                                 json={"current_password": MEMBER_PASSWORD, "new_password": "a-brand-new-secret"})
    assert changed.status_code == 200, changed.text
    [mail] = _password_mail(mailbox)[before:]
    assert mail.to == "aditya.demo@demo.veye.test"
    words = mail.text + (mail.html or "")
    assert "a-brand-new-secret" not in words and MEMBER_PASSWORD not in words and "token" not in words.lower()


def test_a_password_reset_by_link_tells_the_mailbox_too(client, mailbox):
    import re

    sign_up(client)
    client.post("/api/v1/auth/forgot-password", json={"email": "aditya.demo@demo.veye.test"})
    token = re.search(r"reset-password\?token=([A-Za-z0-9_\-]+)", mailbox.sent[-1].text).group(1)
    assert client.post("/api/v1/auth/reset-password", json={"token": token, "password": "brand-new-password-2026"}).status_code == 200
    assert len(_password_mail(mailbox)) == 1
    assert sign_in(TestClient(app), "aditya.demo@demo.veye.test", "brand-new-password-2026").status_code == 200


def test_a_wrong_current_password_sends_nothing(member_client, mailbox):
    before = len(_password_mail(mailbox))
    assert member_client.post("/api/v1/members/me/password",
                              json={"current_password": "not-it", "new_password": "a-brand-new-secret"}).status_code == 403
    assert len(_password_mail(mailbox)) == before


# ---------------------------------------------------------------- row 26
def test_a_video_with_nothing_to_play_is_not_published(admin_client):
    made = admin_client.post("/api/v1/admin/care/items", json={"kind": "fitness", "title": "Stretch", "content_type": "video"})
    assert made.status_code == 201, made.text
    refused = admin_client.post(f"/api/v1/admin/care/items/{made.json()['id']}/publish")
    assert refused.status_code == 422 and "YouTube address" in refused.json()["detail"]
    # Copy needs no video.
    words = admin_client.post("/api/v1/admin/care/items", json={"kind": "fitness", "title": "Words", "content_type": "copy", "body": "x"})
    assert admin_client.post(f"/api/v1/admin/care/items/{words.json()['id']}/publish").status_code == 200


def test_only_the_address_of_one_youtube_video_is_accepted(admin_client):
    def tried(url: str) -> int:
        return admin_client.post("/api/v1/admin/care/items",
                                 json={"kind": "fitness", "title": "V", "content_type": "video", "youtube_url": url}).status_code

    for good in ("https://youtu.be/XLlHJ5-vHWw", "https://www.youtube.com/watch?v=7YLttuiwGvw&t=30",
                 "https://youtube.com/shorts/abcdefgh12", "https://m.youtube.com/watch?v=abcdefg"):
        assert tried(good) == 201, good
    for bad in ("https://www.youtube.com/@veye", "https://www.youtube.com/playlist?list=PL123456",
                "https://example.com/?u=youtube.com/watch?v=abcdefgh", "https://www.youtube.com/", "https://vimeo.com/1"):
        assert tried(bad) == 422, bad
