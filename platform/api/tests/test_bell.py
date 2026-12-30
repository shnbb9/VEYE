"""The bell (app/members/bell.py): an answer from Veye and a request to share,
read from the rows they are, and only the member's own."""

from __future__ import annotations

from tests.conftest import decide_sharing
from tests.test_health_sharing_requests import ask, member

BELL = "/api/v1/members/me/bell"


def bell(http) -> dict:
    got = http.get(BELL)
    assert got.status_code == 200, got.text
    return got.json()


def answered(admin, http, words: str) -> None:
    sent = http.post("/api/v1/members/me/requests", json={"kind": "contact_us", "subject": "Hello", "message": "Is my result kept?"})
    assert admin.post(f"/api/v1/admin/requests/{sent.json()['id']}/reply", json={"body": words}).status_code == 200


def test_it_is_empty_until_somebody_at_veye_waits_for_them(admin_client):
    http = member("bell.one@demo.veye.test")
    assert bell(http) == {"items": [], "new": 0}
    answered(admin_client, http, "Yes, every result is kept.")
    now = bell(http)
    assert now["new"] == 1 and [(i["kind"], i["text"], i["is_new"]) for i in now["items"]] == [("reply", "Yes, every result is kept.", True)]
    assert "Cara" not in str(now), "a member is never told which administrator it was"


def test_opening_it_leaves_what_is_there_and_only_what_comes_later_is_new(admin_client):
    http = member("bell.two@demo.veye.test")
    answered(admin_client, http, "The first answer.")
    after = http.post(BELL + "/seen", json={}).json()
    assert after["new"] == 0 and [i["is_new"] for i in after["items"]] == [False]
    answered(admin_client, http, "The second answer.")
    assert [(i["text"], i["is_new"]) for i in bell(http)["items"]] == [("The second answer.", True), ("The first answer.", False)]


def test_a_sharing_request_is_there_until_it_is_decided(admin_client):
    http = member("bell.three@demo.veye.test")
    assert ask(admin_client, http.member_id).status_code == 200
    (item,) = bell(http)["items"]
    assert item["kind"] == "sharing_request" and item["is_new"] and len(item["ref"]) >= 20 and "Veye team" in item["title"]
    assert decide_sharing(http, "decline").status_code == 200
    assert bell(http)["items"] == []


def test_nobody_reads_another_members_bell(admin_client, client):
    one, two = member("bell.four@demo.veye.test"), member("bell.five@demo.veye.test")
    answered(admin_client, one, "Only for one.")
    assert bell(two) == {"items": [], "new": 0} and client.get(BELL).status_code == 401
    two.post(BELL + "/seen", json={})
    assert bell(one)["new"] == 1
