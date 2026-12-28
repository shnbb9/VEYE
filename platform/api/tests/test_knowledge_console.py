"""Knowledge Sources and Retrieval Diagnostics as the administrator meets them:
upload, look, approve, ask, replace, withdraw. Through the API, with the made-up
documents in app/seed/qa_fixtures.py. No network, no provider key."""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.core.runtime import get_runtime
from app.companion.providers.llm import ProviderNotConfigured
from app.seed.qa_fixtures import TITLE_PREFIX, fixtures

SOURCES = "/api/v1/admin/companion/knowledge-sources"
DIAGNOSTICS = "/api/v1/admin/companion/advanced/retrieval-diagnostics"


@pytest.fixture
def qa_stack(monkeypatch):
    monkeypatch.setattr(settings, "qa_synthetic_fixtures", True)


def make(admin, title=f"{TITLE_PREFIX}: lantern", scope="health_number") -> str:
    made = admin.post(SOURCES, json={"title": title, "type": "FAQ / Help", "scope_key": scope, "description": ""})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def listed(admin, source_id: str) -> dict:
    """The source as the console's list shows it: the screen has no other way to read one."""
    return next(source for source in admin.get(SOURCES).json() if source["id"] == source_id)


def attach(admin, source_id: str, name: str, *, data: bytes | None = None, filename: str | None = None):
    fixture = fixtures()[name]
    return admin.post(f"{SOURCES}/{source_id}/document",
                      files={"file": (filename or fixture.filename, fixture.data if data is None else data, fixture.content_type)})


def ask(member, message: str) -> dict:
    answered = member.post("/api/v1/companion/messages", json={"message": message})
    assert answered.status_code == 201, answered.text
    return answered.json()


def test_each_step_on_the_way_to_an_answer_is_said_apart(admin_client):
    source = make(admin_client)
    assert listed(admin_client, source)["availability"] == "no_document"
    read = attach(admin_client, source, "lantern-v1").json()
    assert (read["availability"], read["index_ready"], read["retrievable"]) == ("ready_to_activate", True, False)
    active = admin_client.post(f"{SOURCES}/{source}/activate").json()
    assert (active["availability"], active["retrievable"]) == ("answering", True) and active["indexed_at"]
    assert admin_client.post(f"{SOURCES}/{source}/archive").json()["availability"] == "archived"


@pytest.mark.parametrize("name", ["lantern-v1", "harbour", "driftwood", "paperclip"])
def test_every_kind_of_document_can_be_looked_at_and_tried_before_it_is_approved(admin_client, name):
    """Markdown, Word, PDF and plain text, each with a fact nothing else holds."""
    fixture = fixtures()[name]
    source = make(admin_client)
    attached = attach(admin_client, source, name)
    assert attached.status_code == 201, attached.text
    shown = admin_client.get(f"{SOURCES}/{source}/passages").json()
    assert shown["total"] == attached.json()["current_document"]["chunk_count"] and fixture.expects in " ".join(p["text"] for p in shown["passages"])
    tried = admin_client.post(f"{SOURCES}/{source}/test", json={"query": fixture.question}).json()
    assert any(hit["used"] for hit in tried) and tried[0]["source_id"] == source
    # Trying it answers no member: it is not approved yet.
    assert listed(admin_client, source)["retrievable"] is False


def test_a_new_version_waits_for_approval_and_then_replaces_the_old_answer(admin_client, member_client):
    """The old words are never said again once the new ones are approved, and
    neither are said in between."""
    old, new = fixtures()["lantern-v1"], fixtures()["lantern-v2"]
    source = make(admin_client)
    attach(admin_client, source, "lantern-v1")
    admin_client.post(f"{SOURCES}/{source}/activate")
    first = ask(member_client, old.question)
    assert old.expects in first["reply"] and first["sources"][0]["source_version"] == 1
    replaced = attach(admin_client, source, "lantern-v2").json()
    assert (replaced["version"], replaced["status"], replaced["retrievable"]) == (2, "Inactive", False)
    between = ask(member_client, old.question)
    assert between["sources"] == [] and new.expects not in between["reply"]
    kept = admin_client.post(f"{SOURCES}/{source}/activate").json()["documents"]
    after = ask(member_client, new.question)
    assert new.expects in after["reply"] and old.expects not in after["reply"] and after["sources"][0]["source_version"] == 2
    assert [d["source_version"] for d in kept] == [2, 1], "the earlier version is kept as a record"


def test_a_replacement_that_cannot_be_read_is_reported_and_replaces_nothing(admin_client, member_client):
    fixture = fixtures()["lantern-v1"]
    source = make(admin_client)
    attach(admin_client, source, "lantern-v1")
    admin_client.post(f"{SOURCES}/{source}/activate")
    failed = attach(admin_client, source, "driftwood", data=b"%PDF-1.4 not a pdf").json()
    assert (failed["status"], failed["version"], failed["retrievable"]) == ("Active", 1, True)
    assert failed["failed_upload"]["ingestion_error"] and failed["current_document"]["filename"] == fixture.filename
    assert fixture.expects in ask(member_client, fixture.question)["reply"]
    # A readable one afterwards clears the notice.
    assert attach(admin_client, source, "lantern-v2").json()["failed_upload"] is None


def test_uploading_the_same_file_again_changes_nothing(admin_client):
    source = make(admin_client)
    attach(admin_client, source, "lantern-v1")
    again = attach(admin_client, source, "lantern-v1")
    assert again.status_code == 409 and "nothing was changed" in again.json()["detail"]
    assert listed(admin_client, source)["version"] == 1


@pytest.mark.parametrize("filename, data, status, says", [
    ("empty.txt", b"", 422, "empty"),
    ("large.txt", b"a" * (5 * 1024 * 1024 + 1), 413, "5 MB"),
], ids=["empty", "over-5-MB"])  # short ids: Windows refuses a 5 MB test name in PYTEST_CURRENT_TEST
def test_a_file_that_is_never_taken(admin_client, filename, data, status, says):
    source = make(admin_client)
    refused = attach(admin_client, source, "paperclip", data=data, filename=filename)
    assert refused.status_code == status and says in refused.json()["detail"]
    assert listed(admin_client, source)["availability"] == "no_document"


def test_words_written_to_an_ai_are_pointed_out_before_approval(admin_client):
    source = make(admin_client, scope="companion")
    document = attach(admin_client, source, "paperclip").json()["current_document"]
    assert document["needs_checking"] and "instructions to an AI" in document["extraction_note"]
    clean = attach(admin_client, source, "lantern-v1").json()["current_document"]
    assert not clean["needs_checking"]


def test_only_a_test_stack_takes_only_the_made_up_documents_for_synthetic(admin_client, qa_stack):
    source = make(admin_client)
    assert attach(admin_client, source, "lantern-v1").json()["is_synthetic"]
    # One changed character, and it is nobody's fixture.
    changed = attach(admin_client, source, "lantern-v2", data=fixtures()["lantern-v2"].data + b"x").json()
    assert not changed["is_synthetic"]
    # Nor under another title, where it could be put among the client's own.
    assert not attach(admin_client, make(admin_client, title="Welcome guide"), "lantern-v1").json()["is_synthetic"]


def test_an_ordinary_stack_takes_nothing_for_synthetic(admin_client):
    assert not attach(admin_client, make(admin_client), "lantern-v1").json()["is_synthetic"]
    assert admin_client.get("/api/v1/admin/qa/knowledge-fixtures").json() == []
    assert admin_client.get("/api/v1/admin/qa/knowledge-fixtures/harbour").status_code == 404


def test_the_made_up_documents_are_downloaded_as_they_are_recognised(admin_client, qa_stack):
    listed = admin_client.get("/api/v1/admin/qa/knowledge-fixtures").json()
    assert {f["name"] for f in listed} == set(fixtures())
    got = admin_client.get("/api/v1/admin/qa/knowledge-fixtures/harbour")
    assert got.content == fixtures()["harbour"].data and "attachment" in got.headers["content-disposition"]
    assert admin_client.get("/api/v1/admin/qa/knowledge-fixtures/none").status_code == 404


def test_a_source_read_for_another_provider_says_so_and_can_be_indexed_from_the_console(admin_client, monkeypatch):
    source = make(admin_client)
    attach(admin_client, source, "lantern-v1")
    admin_client.post(f"{SOURCES}/{source}/activate")
    embeddings = get_runtime().embeddings
    monkeypatch.setattr(embeddings, "index", "another-index")
    waiting = listed(admin_client, source)
    assert (waiting["availability"], waiting["index_ready"], waiting["retrievable"]) == ("not_indexed", False, False)
    assert "will not answer questions in its scope" in waiting["availability_note"]
    done = admin_client.post(f"{SOURCES}/{source}/index").json()
    assert (done["availability"], done["retrievable"], done["current_document"]["chunk_count"]) == ("answering", True, waiting["current_document"]["chunk_count"])


def test_a_provider_that_refuses_changes_nothing(admin_client, monkeypatch):
    source = make(admin_client)
    attach(admin_client, source, "lantern-v1")
    admin_client.post(f"{SOURCES}/{source}/activate")

    def refuse(self, *args, **kwargs):
        raise ProviderNotConfigured("not cleared")

    monkeypatch.setattr(type(get_runtime().embeddings), "embed", refuse)
    refused = attach(admin_client, source, "lantern-v2")
    assert refused.status_code == 503 and "Nothing was changed" in refused.json()["detail"]
    kept = listed(admin_client, source)
    assert (kept["version"], kept["status"], kept["retrievable"]) == (1, "Active", True)


def test_diagnostics_say_which_passages_sprout_would_be_given(admin_client):
    from app.seed.knowledge import seed_knowledge

    seed_knowledge()
    samples = {s["key"] for s in admin_client.get(DIAGNOSTICS).json()["samples"]}
    assert {"health_number", "not_covered"} <= samples
    found = admin_client.post(f"{DIAGNOSTICS}/query", json={"sample": "health_number"}).json()
    assert found[0]["used"] and found[0]["title"] == "Health Number guide"
    nothing = admin_client.post(f"{DIAGNOSTICS}/query", json={"sample": "not_covered"}).json()
    assert not any(hit["used"] for hit in nothing) and all(hit["why_not"] for hit in nothing)
    assert admin_client.post(f"{DIAGNOSTICS}/query", json={"sample": "mine"}).status_code == 422
    assert admin_client.post(f"{DIAGNOSTICS}/query", json={"query": " "}).status_code == 422


def test_a_sample_question_is_nobodys_and_a_typed_one_may_be_a_members(admin_client, monkeypatch):
    from app.companion.providers.llm import DataClassification

    asked: list = []
    embed = type(get_runtime().embeddings).embed

    def watch(self, texts, *, purpose="document", classification, client_content=True):
        asked.append(classification)
        return embed(self, texts, purpose=purpose, classification=classification, client_content=client_content)

    monkeypatch.setattr(type(get_runtime().embeddings), "embed", watch)
    admin_client.post(f"{DIAGNOSTICS}/query", json={"sample": "sprout"})
    admin_client.post(f"{DIAGNOSTICS}/query", json={"query": "What can Sprout do?"})
    assert asked == [DataClassification.GENERAL, DataClassification.REAL_MEMBER]


def test_a_member_reaches_none_of_it(member_client):
    for method, path in (("get", SOURCES), ("post", f"{SOURCES}/00000000-0000-4000-8000-000000000000/index"),
                         ("get", "/api/v1/admin/qa/knowledge-fixtures")):
        assert getattr(member_client, method)(path).status_code in (401, 403)
