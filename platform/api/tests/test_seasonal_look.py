"""The seasonal look: off until the console turns it on, checked before it is
kept, and never more than decoration."""

import pytest

from app.admin.models import AdminAuditEntry
from app.db.session import SessionLocal
from app.product_settings.models import ProductSetting
from app.product_settings.seasonal import KEY

PUBLIC = "/api/v1/settings/seasonal"
CONSOLE = "/api/v1/admin/settings/seasonal"
CHOICE = {
    "mode": "xmas",
    "winter": {"look": "garden", "from": "11-20", "to": "02-15"},
    "xmas": {"look": "day", "from": "12-20", "to": "01-02"},
    "lights": False, "play": True, "lively": False, "site": True, "portal": True, "console": False,
}


def test_it_is_off_until_somebody_turns_it_on(client, admin_client):
    assert client.get(PUBLIC).json()["mode"] == "off"
    saved = admin_client.get(CONSOLE).json()
    assert saved["settings"]["mode"] == "off" and saved["updated_at"] is None and saved["updated_by"] is None


def test_only_the_console_changes_it_and_every_page_reads_it(client, admin_client):
    assert client.put(CONSOLE, json=CHOICE).status_code == 401
    assert client.get(CONSOLE).status_code == 401
    saved = admin_client.put(CONSOLE, json=CHOICE)
    assert saved.status_code == 200
    assert saved.json()["settings"] == CHOICE and saved.json()["updated_by"] == "Cara Hogue"
    # The pages get the choice exactly as saved, and not who made it.
    assert client.get(PUBLIC).json() == CHOICE
    off = admin_client.put(CONSOLE, json={**CHOICE, "mode": "off"})
    assert off.status_code == 200 and client.get(PUBLIC).json()["mode"] == "off"


@pytest.mark.parametrize("change", [
    {"mode": "blizzard"},
    {"winter": {"look": "tinsel", "from": "12-01", "to": "02-28"}},
    {"winter": {"look": "snow", "from": "13-01", "to": "02-28"}},
    {"winter": {"look": "snow", "from": "12-1", "to": "02-28"}},
    {"winter": {"look": "snow", "from": "12-01", "to": "02-29"}},
    {"winter": {"look": "snow", "from": "2026-12-01", "to": "02-28"}},
    {"winter": {"look": "snow", "from": "<script>", "to": "02-28"}},
    {"message": "Merry Christmas"},
])
def test_a_choice_that_makes_no_sense_is_refused(client, admin_client, change):
    assert admin_client.put(CONSOLE, json={**CHOICE, **change}).status_code == 422
    assert client.get(PUBLIC).json()["mode"] == "off"


def test_a_row_it_cannot_read_means_no_decoration(client):
    with SessionLocal() as db:
        db.add(ProductSetting(key=KEY, value={"value": {"mode": "autumn"}}))
        db.commit()
    answer = client.get(PUBLIC)
    assert answer.status_code == 200 and answer.json()["mode"] == "off"


def test_it_leaves_the_support_details_alone_and_is_on_the_record(client, admin_client):
    before = client.get("/api/v1/settings/support").json()
    admin_client.put(CONSOLE, json=CHOICE)
    assert client.get("/api/v1/settings/support").json() == before
    with SessionLocal() as db:
        entry = db.query(AdminAuditEntry).filter_by(action="settings.seasonal.update").one()
    assert entry.details == {"mode": "xmas", "winter": "garden", "xmas": "day"}
