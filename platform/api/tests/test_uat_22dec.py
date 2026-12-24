"""The colleague's UAT sheet of 22 Dec 2026: each defect that was real, held.

Rows that are design decisions (hidden nutrition figures, the Join Beta
button, the bell) are covered with their screens in the browser journeys."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.content.models import ContentEntry
from app.db.session import SessionLocal
from app.seed.care import FAQ_BODIES_BEFORE, SEED_BY, seed_care
from tests.conftest import MEMBER_PASSWORD, decide_sharing, sign_up, sign_up_request

BODY = "/api/v1/body-composition/calculate"
BLOOD = "/api/v1/blood-markers/calculate"
DIARY = "/api/v1/members/me/food-diary"


# ---- rows 3 and 4: impossible values are refused, and never a server error -----------

@pytest.mark.parametrize("weight, expected", [(5000, 422), (5000160, 422), (49, 422), (145, 201)])
def test_body_measurements_outside_any_body_are_refused_with_the_range(member_client, weight, expected):
    response = member_client.post(BODY, json={"input": {"sex": "Woman", "weight": weight, "height": 64, "abdomen": 30, "hips": 36.5}})
    assert response.status_code == expected, response.text
    if expected == 422:
        assert "Weight must be between 50 and 1,000 lb." in response.text


@pytest.mark.parametrize("markers, message", [
    ({"hba1c": 400}, "HbA1c must be between 3 and 20 %."),
    ({"tg": 88888}, "Triglycerides must be between 10 and 5,000 mg/dL."),
    ({"hdl": 1}, "HDL must be between 5 and 200 mg/dL."),
    ({"glucose": 5000}, "Fasting glucose must be between 20 and 1,000 mg/dL."),
])
def test_impossible_blood_values_are_refused_before_any_advice(member_client, markers, message):
    response = member_client.post(BLOOD, json={"input": markers})
    assert response.status_code == 422 and message in response.text
    assert member_client.post(BLOOD, json={"input": {"tg": 150, "hdl": 45, "hba1c": 5.5}}).status_code == 201


# ---- row 9: a meal is eaten today or earlier ------------------------------------------

def test_a_meal_cannot_be_logged_for_a_day_that_has_not_come(member_client):
    far = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
    meal = {"meal_time": "13:00", "description": "Lunch", "feelings": [], "notes": ""}
    refused = member_client.post(DIARY, json={**meal, "entry_date": far})
    assert refused.status_code == 422 and "not a day that has not happened yet" in refused.text
    today = datetime.now(timezone.utc).date().isoformat()
    added = member_client.post(DIARY, json={**meal, "entry_date": today})
    assert added.status_code == 201
    moved = member_client.put(f"{DIARY}/{added.json()['created_id']}", json={**meal, "entry_date": far})
    assert moved.status_code == 422


# ---- row 10: a password is more than a length ------------------------------------------

@pytest.mark.parametrize("weak, said", [(" " * 12, "only spaces"), ("a" * 12, "at least 5 different characters"),
                                        ("abababababab", "at least 5 different characters")])
def test_weak_passwords_are_refused_everywhere_a_password_is_chosen(client, member_client, weak, said):
    changed = member_client.post("/api/v1/members/me/password", json={"current_password": MEMBER_PASSWORD, "new_password": weak})
    assert changed.status_code == 422 and said in changed.text
    signed_up = sign_up(client, email="weak.password@demo.veye.test", password=weak)
    assert signed_up.status_code == 422 and said in signed_up.text


# ---- row 11: phone and ZIP, when given, are a phone and a ZIP ---------------------------

@pytest.mark.parametrize("phone, postal, ok", [
    ("(512) 555-0147", "78704", True), ("+44 20 7946 0958", "SW1A 1AA", True), ("", "", True),
    ("xyz!!", "78704", False), ("(512) 555-0147", "@@@@", False), ("abc", "!!zip", False), ("12", "1", False),
])
def test_phone_and_postal_code_are_checked_on_profile_and_sign_up(client, member_client, phone, postal, ok):
    saved = member_client.put("/api/v1/members/me/profile", json={"first_name": "Aditya", "last_name": "Demo",
                                                                  "phone": phone, "postal_code": postal})
    assert (saved.status_code == 200) is ok, saved.text
    signed_up = sign_up(client, email=f"contact.check.{abs(hash(phone + postal))}@demo.veye.test", phone=phone, postal_code=postal)
    assert (signed_up.status_code == 201) is ok, signed_up.text


# ---- row 12: the console says when an invitation confirms an unverified account ---------

def test_an_invitation_to_an_unverified_member_says_it_confirms_that_account(client, admin_client):
    assert sign_up_request(client, email="never.verified@demo.veye.test").status_code == 202
    sent = admin_client.post("/api/v1/admin/member-invitations",
                             json={"email": "never.verified@demo.veye.test", "first_name": "Never", "last_name": "Verified"})
    assert sent.status_code == 201 and sent.json()["confirms_existing"] is True
    fresh = admin_client.post("/api/v1/admin/member-invitations",
                              json={"email": "brand.new@demo.veye.test", "first_name": "Brand", "last_name": "New"})
    assert fresh.json()["confirms_existing"] is False
    listed = {r["email"]: r for r in admin_client.get("/api/v1/admin/member-invitations").json()["rows"]}
    assert listed["never.verified@demo.veye.test"]["confirms_existing"] is True


# ---- row 17: the Help answer about a forgotten password ---------------------------------

def test_the_seed_brings_an_untouched_password_answer_up_to_date_and_leaves_an_edited_one():
    with SessionLocal() as db:
        seed_care(db)
        row = db.query(ContentEntry).filter(ContentEntry.group == "help_faq", ContentEntry.key == "i_forgot_my_password").one()
        row.body, row.updated_by = FAQ_BODIES_BEFORE["i_forgot_my_password"], SEED_BY
        db.commit()
        seed_care(db)
        db.refresh(row)
        assert "Forgot your password?" in row.body and "until then, email us" not in row.body
        row.body, row.updated_by = "Our own words.", "Cara Hogue"
        db.commit()
        seed_care(db)
        db.refresh(row)
        assert row.body == "Our own words."


# ---- row 18: Insights says whose results it counts --------------------------------------

def test_insights_says_how_many_members_its_result_counts_include(member_client, admin_client):
    before = admin_client.get("/api/v1/admin/insights").json()["members_sharing"]
    assert decide_sharing(member_client).status_code == 200
    assert admin_client.get("/api/v1/admin/insights").json()["members_sharing"] == before + 1
