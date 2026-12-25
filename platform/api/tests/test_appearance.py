"""Appearance: Light, Dark or Match device, chosen per account (owner, 25 Dec 2026).

  * every account starts on "device", and /auth/me says so for both portals;
  * a member sets their own in the member app, an administrator their own in
    the console, and nothing else is accepted;
  * it is one choice per account: a dual-access person sets it in one portal
    and the other portal reads the same;
  * it belongs to the person who is signed in. No route takes an account id,
    so nobody — an administrator included — can set somebody else's.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.auth.models import UserAccount
from app.db.session import SessionLocal
from app.main import app
from tests.conftest import admin_sign_in, me, sign_in, sign_up

MEMBER_ROUTE = "/api/v1/members/me/appearance"
ADMIN_ROUTE = "/api/v1/admin/account/appearance"


def _stored(email: str) -> str:
    with SessionLocal() as db:
        return db.query(UserAccount).filter(UserAccount.email == email).one().appearance


def test_every_account_starts_on_match_device(member_client, admin_client):
    assert member_client.account["appearance"] == "device"
    assert me(member_client)["member"]["appearance"] == "device"
    assert admin_client.account["appearance"] == "device"
    assert me(admin_client)["admin"]["appearance"] == "device"


@pytest.mark.parametrize("choice", ["light", "dark", "device"])
def test_a_member_sets_their_own(member_client, choice):
    response = member_client.put(MEMBER_ROUTE, json={"appearance": choice})
    assert response.status_code == 200, response.text
    assert response.json()["appearance"] == choice
    assert me(member_client)["member"]["appearance"] == choice
    assert _stored(member_client.account["email"]) == choice


@pytest.mark.parametrize("choice", ["light", "dark", "device"])
def test_an_administrator_sets_their_own(admin_client, choice):
    response = admin_client.put(ADMIN_ROUTE, json={"appearance": choice})
    assert response.status_code == 200, response.text
    assert response.json()["appearance"] == choice
    assert me(admin_client)["admin"]["appearance"] == choice


@pytest.mark.parametrize("body", [
    {"appearance": "Dark"}, {"appearance": "system"}, {"appearance": ""}, {"appearance": None}, {},
    {"appearance": "dark", "user_id": "00000000-0000-0000-0000-000000000000"},
    {"appearance": "dark", "email": "cara.hogue@demo.veye.test"},
])
def test_only_the_three_choices_are_accepted(member_client, admin_client, body):
    assert member_client.put(MEMBER_ROUTE, json=body).status_code == 422
    assert admin_client.put(ADMIN_ROUTE, json=body).status_code == 422
    assert me(member_client)["member"]["appearance"] == "device"
    assert me(admin_client)["admin"]["appearance"] == "device"


def test_each_portal_door_needs_its_own_session(member_client, admin_client):
    # A member session is no console session, and the other way round.
    assert member_client.put(ADMIN_ROUTE, json={"appearance": "dark"}).status_code in (401, 403)
    assert admin_client.put(MEMBER_ROUTE, json={"appearance": "dark"}).status_code in (401, 403)
    with TestClient(app) as anonymous:
        assert anonymous.put(MEMBER_ROUTE, json={"appearance": "dark"}).status_code in (401, 403)
        assert anonymous.put(ADMIN_ROUTE, json={"appearance": "dark"}).status_code in (401, 403)
    assert me(member_client)["member"]["appearance"] == "device"
    assert me(admin_client)["admin"]["appearance"] == "device"


def test_one_person_does_not_change_another(member_client, admin_client):
    with TestClient(app) as other:
        assert sign_up(other, email="other.appearance@demo.veye.test").status_code == 201
        assert other.put(MEMBER_ROUTE, json={"appearance": "light"}).status_code == 200
    assert member_client.put(MEMBER_ROUTE, json={"appearance": "dark"}).status_code == 200
    assert admin_client.put(ADMIN_ROUTE, json={"appearance": "light"}).status_code == 200
    assert _stored("other.appearance@demo.veye.test") == "light"
    assert _stored(member_client.account["email"]) == "dark"
    assert _stored("cara.hogue@demo.veye.test") == "light"


def test_a_dual_access_person_has_one_choice_in_both_portals():
    from app.seed.users import DUAL, seed_users

    seed_users()
    with TestClient(app) as browser:
        assert sign_in(browser, DUAL.email, DUAL.password).status_code == 200
        assert admin_sign_in(browser, DUAL.email, DUAL.password).status_code == 200
        assert browser.put(MEMBER_ROUTE, json={"appearance": "dark"}).status_code == 200
        both = me(browser)
        assert both["member"]["appearance"] == both["admin"]["appearance"] == "dark"
        assert browser.put(ADMIN_ROUTE, json={"appearance": "light"}).status_code == 200
        both = me(browser)
        assert both["member"]["appearance"] == both["admin"]["appearance"] == "light"


def test_it_follows_the_person_to_another_browser(member_client):
    assert member_client.put(MEMBER_ROUTE, json={"appearance": "dark"}).status_code == 200
    with TestClient(app) as elsewhere:
        assert sign_in(elsewhere, member_client.account["email"]).status_code == 200
        assert me(elsewhere)["member"]["appearance"] == "dark"


def test_the_export_carries_the_choice(member_client):
    member_client.put(MEMBER_ROUTE, json={"appearance": "light"})
    exported = member_client.get("/api/v1/members/me/export")
    assert exported.status_code == 200, exported.text
    assert exported.json()["account"]["appearance"] == "light"
