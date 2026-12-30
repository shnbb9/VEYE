"""Foods that members add, reviewed by the team (app/food_choices/review.py): a
yes or a no, and the list for everyone as its own step."""

from __future__ import annotations

from uuid import UUID

from app.companion.records import food_choices
from app.db.session import SessionLocal
from app.food_choices import review
from tests.test_health_sharing_requests import member

MINE = "/api/v1/members/me/food-choices/checklist"
FOODS = "/api/v1/admin/custom-foods"
BELL = "/api/v1/members/me/bell"


def add(http, *foods: tuple[str, str], category: str = "proteins") -> dict:
    now = http.get(MINE).json()
    own = [{"name": food["name"], "tier": food["tier"]} for food in now["custom"][category]] + [{"name": name, "tier": tier} for name, tier in foods]
    saved = http.put(MINE, json={"selections": now["selections"], "custom": {**{key: [{"name": f["name"], "tier": f["tier"]} for f in value] for key, value in now["custom"].items()}, category: own}, "gotit": now["gotit"]})
    assert saved.status_code == 200, saved.text
    return saved.json()


def post(admin, what: str, name: str = "Tempeh", category: str = "proteins", **more):
    return admin.post(f"{FOODS}/{what}", json={"category": category, "name": name, **more})


def own(http, category: str = "proteins") -> list[dict]:
    return http.get(MINE).json()["custom"][category]


def test_one_food_is_one_row_however_it_was_typed_and_nobody_is_named(admin_client):
    one, two = member("food.one@demo.veye.test"), member("food.two@demo.veye.test")
    add(one, ("Tempeh", "best"))
    add(two, (" tempeh ", "limit"), ("Bison jerky", "fair"))
    got = admin_client.get(FOODS)
    waiting = got.json()["waiting"]
    assert [(row["name"].lower(), row["members"], row["status"]) for row in waiting] == [("tempeh", 2, "pending"), ("bison jerky", 1, "pending")]
    assert "food.one" not in got.text and one.member_id not in got.text


def test_approved_once_is_approved_for_everybody_and_their_own_label_stays(admin_client):
    one = member("food.three@demo.veye.test")
    add(one, ("Tempeh", "limit"))
    assert post(admin_client, "decide", approve=True).json()["waiting"] == []
    assert own(one) == [{"name": "Tempeh", "tier": "limit", "status": "approved", "note": ""}]
    later = member("food.four@demo.veye.test")
    assert add(later, ("tempeh", "best"))["custom"]["proteins"] == [{"name": "tempeh", "tier": "best", "status": "approved", "note": ""}]
    # Told to the one who was waiting, and not to somebody who added it afterwards.
    assert [item["text"] for item in one.get(BELL).json()["items"]] == ["Tempeh was approved by the Veye team."]
    assert later.get(BELL).json()["items"] == []


def test_a_no_carries_the_line_for_the_member_and_can_be_changed(admin_client):
    http = member("food.five@demo.veye.test")
    add(http, ("Tofuu", "best"))
    assert post(admin_client, "decide", "Tofuu", approve=False, note="This is Tofu, on the list.").status_code == 200
    assert own(http)[0]["status"] == "declined" and own(http)[0]["note"] == "This is Tofu, on the list."
    assert "This is Tofu, on the list." in http.get(BELL).json()["items"][0]["text"]
    assert post(admin_client, "decide", "Tofuu", approve=True).status_code == 200
    assert own(http)[0] == {"name": "Tofuu", "tier": "best", "status": "approved", "note": ""}


def test_the_list_for_everyone_is_its_own_step_and_can_be_undone(admin_client):
    http, other = member("food.six@demo.veye.test"), member("food.seven@demo.veye.test")
    add(http, ("Tempeh", "fair"))
    assert post(admin_client, "list", group="Best").status_code == 409, "not before it is approved"
    post(admin_client, "decide", approve=True)
    assert post(admin_client, "list", group="No such group").status_code == 422
    assert post(admin_client, "list", group="Best").status_code == 200
    proteins = next(c for c in other.get(MINE + "/catalog").json()["categories"] if c["key"] == "proteins")
    assert "Tempeh" in next(g for g in proteins["groups"] if g["label"] == "Best")["items"]
    # Whoever added it finds it ticked on the list; anybody else can tick it.
    assert own(http) == [] and "Tempeh" in http.get(MINE).json()["selections"]["proteins"]
    assert other.put(MINE, json={"selections": {"proteins": ["Tempeh"]}}).status_code == 200
    with SessionLocal() as db:
        assert review.about(db, "is tempeh ok for dinner") == ["- Tempeh: Best (Proteins)."] and review.about(db, "is tofu ok") == []
    assert post(admin_client, "decide", approve=False).status_code == 409, "off the list first"
    assert post(admin_client, "unlist").status_code == 200
    assert own(other) == [{"name": "Tempeh", "tier": "best", "status": "approved", "note": ""}], "nobody loses a food they chose"
    assert other.put(MINE, json={"selections": {"proteins": ["Tempeh"]}}).status_code == 422


def test_a_food_already_on_the_list_is_not_added_twice(admin_client):
    http = member("food.eight@demo.veye.test")
    add(http, ("egg WHITES", "best"))
    post(admin_client, "decide", "egg whites", approve=True)
    assert "already on the Proteins list" in post(admin_client, "list", "egg whites", group="Best").json()["detail"]


def test_sprout_reads_what_the_team_said(admin_client):
    http = member("food.nine@demo.veye.test")
    add(http, ("Tempeh", "best"), ("Mystery loaf", "fair"))
    post(admin_client, "decide", approve=True)
    with SessionLocal() as db:
        lines = " ".join(food_choices(db, UUID(http.member_id)).lines())
    assert "approved by Veye: “Tempeh”" in lines and "not rated by Veye: “Mystery loaf”" in lines


def test_only_the_team_reviews(member_client, client):
    assert member_client.get(FOODS).status_code == 401 and client.post(f"{FOODS}/decide", json={"category": "fats", "name": "x", "approve": True}).status_code in (401, 403)
