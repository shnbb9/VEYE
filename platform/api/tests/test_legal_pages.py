"""The Privacy Policy and Terms, editable from the console (owner, 26 Dec 2026)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

ADMIN = "/api/v1/admin/legal"
PUBLIC = "/api/v1/legal"


def doc(*paragraphs: str, heading: str | None = None) -> dict:
    blocks = ([{"type": "heading", "level": 2, "children": [{"type": "text", "text": heading}]}] if heading else [])
    blocks += [{"type": "paragraph", "children": [{"type": "text", "text": text}]} for text in paragraphs]
    return {"blocks": blocks}


def test_nothing_is_served_until_something_is_published_so_the_site_keeps_its_own_words(admin_client):
    assert TestClient(app).get(f"{PUBLIC}/privacy").status_code == 404
    page = admin_client.get(f"{ADMIN}/privacy").json()
    assert page["label"] == "Privacy Policy" and page["current"] is None and page["draft"] is None and page["history"] == []
    assert admin_client.get(f"{ADMIN}/cookies").status_code == 404


def test_draft_preview_publish_and_history(admin_client):
    body = {"title": "Privacy Policy", "doc": doc("We keep your data safe.", heading="Your data")}
    preview = admin_client.post(f"{ADMIN}/privacy/preview", json=body)
    assert preview.status_code == 200 and "<h2>Your data</h2>" in preview.json()["html"]
    assert TestClient(app).get(f"{PUBLIC}/privacy").status_code == 404          # a preview publishes nothing

    saved = admin_client.put(f"{ADMIN}/privacy/draft", json=body).json()
    assert saved["draft"]["title"] == "Privacy Policy" and saved["current"] is None
    assert TestClient(app).get(f"{PUBLIC}/privacy").status_code == 404          # nor does a draft

    published = admin_client.post(f"{ADMIN}/privacy/publish").json()
    assert published["current"]["version"] == 1 and published["draft"] is None
    live = TestClient(app).get(f"{PUBLIC}/privacy").json()
    assert live["version"] == 1 and "We keep your data safe." in live["html"]

    # A second version never changes the first.
    admin_client.put(f"{ADMIN}/privacy/draft", json={"title": "Privacy Policy", "doc": doc("Updated words.")})
    again = admin_client.post(f"{ADMIN}/privacy/publish").json()
    assert [h["version"] for h in again["history"]] == [2, 1]
    assert "Updated words." in TestClient(app).get(f"{PUBLIC}/privacy").json()["html"]
    assert admin_client.post(f"{ADMIN}/privacy/publish").status_code == 409     # no draft to publish


def test_markup_is_never_accepted_and_text_is_escaped(admin_client):
    sneaky = {"title": "Terms", "doc": doc("<script>alert(1)</script> & more")}
    html = admin_client.post(f"{ADMIN}/terms/preview", json=sneaky).json()["html"]
    assert "<script>" not in html and "&lt;script&gt;" in html
    raw_html = {"title": "Terms", "doc": {"blocks": [{"type": "html", "value": "<b>x</b>"}]}}
    assert admin_client.post(f"{ADMIN}/terms/preview", json=raw_html).status_code == 422
    assert admin_client.put(f"{ADMIN}/terms/draft", json={"title": "Terms", "doc": doc("   ")}).status_code == 422


def test_a_member_or_a_stranger_cannot_reach_the_console_routes(member_client):
    assert member_client.get(f"{ADMIN}/privacy").status_code in (401, 403)
    assert TestClient(app).put(f"{ADMIN}/privacy/draft", json={"title": "x", "doc": doc("y")}).status_code in (401, 403)
