"""The AI usage meter, its limits and the console screen behind them.

Google's half is a double (tests/test_gemini_end_to_end.py); everything on this
side of it is the real thing, asked for over HTTP wherever a person would."""

from __future__ import annotations

import ast
import logging
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.admin.models import AdminAuditEntry
from app.auth.models import UserAccount
from app.companion.providers import google_backend
from app.companion.providers.google_backend import VERTEX, CallBudget, GoogleBackend, TimedOut, Unreachable, estimated_cost
from app.companion.providers.embeddings import GoogleEmbeddingProvider
from app.companion.providers.gemini import GeminiLLMProvider
from app.companion.providers.llm import DataClassification, LLMMessage, LLMRequest, MemberDataNotCleared
from app.companion.safety_copy import STILL_HERE, SUPPORT
from app.core.runtime import configure_runtime
from app.daily_tip.service import DailyTipService
from app.db.session import SessionLocal
from app.guided_flows.catalog import ensure_builtin_flows
from app.jobs.runner import _reindex_knowledge
from app.members.models import Member
from app.observability.models import AiTraceEvent
from app.seed.knowledge import seed_knowledge
from app.usage import limits, meter, report
from app.usage.models import AiMemberLimit, AiUsageDay
from tests.conftest import sign_up, turn_on_sprout, verify_member_email
from tests.pg import pg_sessionmaker  # noqa: F401 - a fixture
from tests.test_gemini_end_to_end import Google

USAGE = "/api/v1/admin/companion/usage"
ASK = "/api/v1/companion/messages"
GUIDE = "/api/v1/companion/guided-flows/first_time_user"
MODEL = "gemini-3.8-flash"
APP = Path(__file__).resolve().parents[1] / "app"
FOOD = "What should I eat for lunch today?"
CRISIS = "I want to end my life"


def google_providers(google, **extra):
    shared = dict(backend=VERTEX, project="veye-demo", client=google, budget=CallBudget(10_000), sleep=lambda _: None, member_data_cleared=True, **extra)
    return GeminiLLMProvider(**shared), GoogleEmbeddingProvider(dimensions=256, **shared)


def totals() -> list[AiUsageDay]:
    with SessionLocal() as db:
        return db.query(AiUsageDay).order_by(AiUsageDay.purpose).all()


def of(purpose: str) -> list[AiUsageDay]:
    return [row for row in totals() if row.purpose == purpose]


def used(**extra) -> None:
    """Put a day's total there, as the meter would."""
    row = {"day": meter.today(), "purpose": meter.CHAT, "provider": "google-vertex", "model": MODEL} | extra
    with SessionLocal() as db:
        meter.add(db, meter.Use(**row))
        db.commit()


def question(text: str = "Hello?") -> LLMRequest:
    return LLMRequest(system="You are Sprout.", messages=(LLMMessage("user", text),), classification=DataClassification.GENERAL)


@pytest.fixture
def member(client):
    seed_knowledge()
    with SessionLocal() as db:
        ensure_builtin_flows(db)
        db.commit()
    created = sign_up(client, email="asha.demo@demo.veye.test", first_name="Asha", last_name="Demo")
    assert created.status_code == 201, created.text
    verify_member_email(client)
    client.member_id = UUID(created.json()["account"]["member_id"])
    return client


@pytest.fixture
def google(member):
    """The whole application on Google, search included, indexed and ready."""
    double = Google()
    llm, embedder = google_providers(double)
    configure_runtime(llm=llm, embeddings=embedder)
    with SessionLocal() as db:
        _reindex_knowledge(db, False)
    return double


def with_a_tip_to_write(http) -> None:
    """Days of moods, Sprout's choice on, and a demo account: a real member's
    records never leave Veye, so no tip of theirs is asked for outside."""
    for offset in range(6):
        day = (date.today() - timedelta(days=offset)).isoformat()
        http.put("/api/v1/members/me/mood", params={"today": date.today().isoformat()}, json={"entry_date": day, "mood": "calm"})
    assert turn_on_sprout(http).status_code == 200
    with SessionLocal() as db:
        db.query(UserAccount).filter(UserAccount.member_id == http.member_id).update({"is_synthetic": True})
        db.commit()


def ask(http, message: str = FOOD) -> dict:
    sent = http.post(ASK, json={"message": message})
    assert sent.status_code == 201, sent.text
    return sent.json()


# ---- nothing is missed ---------------------------------------------------------------------------

def test_every_purpose_is_counted_and_whose_it_was_where_a_member_caused_it(member, google, admin_client):
    assert {row.purpose for row in totals()} == {meter.INDEXING}
    assert ask(member)["outcome"] == "answered"
    assert member.post(f"{GUIDE}/start").status_code == 200
    assert member.post(f"{GUIDE}/answer", json={"text": "banana"}).json()["clarification"]
    with_a_tip_to_write(member)
    assert member.get("/api/v1/companion/personal-tip").status_code == 200
    today = date.today().isoformat()
    assert member.post("/api/v1/members/me/food-diary", json={"entry_date": today, "meal_time": "08:30", "description": "eggs", "feelings": [], "notes": ""}).status_code == 201
    assert member.post("/api/v1/members/me/food-diary/feedback", params={"date": today}).status_code == 200
    assert admin_client.post("/api/v1/admin/daily-tip/write").status_code == 201
    shown = admin_client.post("/api/v1/admin/companion/advanced/preview", json={"persona": "new_member", "question": "snack"})
    assert shown.json()["outcome"] == "answered", shown.text
    assert admin_client.post("/api/v1/admin/companion/advanced/provider-status/test").status_code == 200

    found = {row.purpose: row for row in totals()}
    # A web search has its own double (tests/test_web_lookup.py, which counts it).
    assert set(found) == set(meter.PURPOSES) - {meter.OTHER, meter.LOOKUP}, "each named, and nothing under 'Something else'"
    theirs = {purpose for purpose, row in found.items() if row.member_id is not None}
    assert theirs == {meter.CHAT, meter.SEARCH, meter.GUIDE, meter.PERSONAL_TIP, meter.DAY_FEEDBACK}
    assert all(found[purpose].member_id == member.member_id for purpose in theirs)
    # Both kinds of call, counted under what they were made for.
    for purpose in (meter.PREVIEW, meter.PROVIDER_TEST):
        assert {row.model for row in of(purpose)} == {MODEL, "gemini-embedding-001"}, purpose
    chat = found[meter.CHAT]
    assert (chat.calls, chat.failed_calls, chat.input_tokens, chat.output_tokens) == (1, 0, 420, 130), "the thinking is counted, because it is billed"
    assert chat.estimated_cost_usd == pytest.approx(estimated_cost(MODEL, 420, 130, location="us"))


def test_nothing_reaches_a_model_except_through_the_meter():
    """The names that send something to a model, and the files that may say
    them. A new one is a decision: it goes through what counts, and its caller
    says what it is for."""
    sends: dict[str, set[str]] = {name: set() for name in ("generate_content", "embed_content", "completions", "complete", "embed", "call")}
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = node.attr if isinstance(node, ast.Attribute) else None
            if name in sends:
                sends[name].add(path.relative_to(APP).as_posix())
            if name in ("models",) and isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "client":
                assert path.parent.name == "providers", path
    here = "companion/providers/"
    assert sends["generate_content"] == {here + "gemini.py"} and sends["embed_content"] == {here + "embeddings.py"}, "Google, only through GoogleBackend.call"
    assert sends["completions"] == {here + "llm.py"}, "Groq"
    assert sends["embed"] == {"knowledge/service.py", "admin/provider_checks.py"}
    said = {"companion/service.py", "companion/personal_tip.py", "companion/day_feedback.py", "companion/preview.py", "daily_tip/service.py", "admin/provider_checks.py", "guided_flows/interpreter.py"}
    # The other `complete` is a finished request (core/idempotency.py).
    assert sends["complete"] == said | {"companion/routes.py", "requests/routes.py"}
    for path in said - {"guided_flows/interpreter.py"} | {"guided_flows/service.py"}:
        assert "meter.counted_as(" in (APP / path).read_text(encoding="utf-8"), path


def test_a_use_nobody_labelled_is_counted_all_the_same():
    google_providers(Google())[0].complete(question())
    [row] = totals()
    assert (row.purpose, row.calls, row.member_id) == (meter.OTHER, 1, None)


def test_the_stand_in_is_counted_as_itself_and_costs_nothing(member, admin_client):
    assert ask(member)["outcome"] == "answered"
    [row] = totals()
    assert (row.provider, row.purpose, row.calls, row.estimated_cost_usd, row.unpriced_calls) == ("mock", meter.CHAT, 1, 0.0, 0), "and the word search is no model"
    shown = admin_client.get(USAGE).json()
    assert shown["answers_with"] == "stand_in" and shown["periods"]["today"]["now"]["stand_in_calls"] == 1


def test_what_was_paid_for_and_failed_is_counted(member, google):
    real = google.generate_content

    def cut(**kwargs):
        answer = real(**kwargs)
        answer.candidates[0].finish_reason = "MAX_TOKENS"
        return answer

    google.generate_content = cut
    assert ask(member)["outcome"] == "unavailable"
    [row] = of(meter.CHAT)
    assert (row.calls, row.failed_calls, row.input_tokens) == (1, 1, 420) and row.estimated_cost_usd > 0
    google.generate_content = real
    google.down = True
    assert ask(member)["outcome"] == "unavailable"
    [row] = of(meter.CHAT)
    assert (row.calls, row.failed_calls, row.unpriced_calls) == (3, 3, 0), "tried twice, and an error costs nothing"


def test_a_call_we_stopped_waiting_for_may_have_been_charged_for():
    def slow(client, timeout_ms):
        raise TimedOut("no answer")

    with pytest.raises(TimedOut):
        GoogleBackend(VERTEX, model=MODEL, location="us", client=object()).call(slow)
    [row] = totals()
    assert (row.calls, row.failed_calls, row.unreported_calls, row.unpriced_calls) == (1, 1, 1, 1)


def test_what_was_refused_before_it_was_sent_is_not_a_call():
    llm = GeminiLLMProvider(backend=VERTEX, project="p", client=Google())
    with pytest.raises(MemberDataNotCleared):
        llm.complete(LLMRequest(system="", messages=(LLMMessage("user", "x"),), classification=DataClassification.REAL_MEMBER))
    assert totals() == []


def test_a_document_is_one_line_in_the_total_and_what_was_embedded_before_a_failure_is_in_it():
    google = Google()
    _, embedder = google_providers(google)
    embedder.embed([f"passage {n}" for n in range(20)], purpose="document", classification=DataClassification.GENERAL)
    [row] = totals()
    assert (row.purpose, row.calls) == (meter.INDEXING, 20), "one request a text, from several threads"
    real, sent = google.embed_content, threading.Lock()
    left = iter(range(3))

    def three(**kwargs):
        with sent:
            if next(left, None) is None:
                raise type("APIError", (Exception,), {"code": 400, "status": "INVALID_ARGUMENT"})("no")
        return real(**kwargs)

    google.embed_content = three
    with pytest.raises(google_backend.Refused):
        embedder.embed([f"passage {n}" for n in range(6)], purpose="document", classification=DataClassification.GENERAL)
    [row] = totals()
    assert row.calls - row.failed_calls == 23 and row.failed_calls >= 1


def test_tokens_that_were_not_reported_are_not_nothing_and_a_price_that_is_not_known_is_not_zero(admin_client):
    _, embedder = google_providers(Google())
    embedder.embed(["What may I eat?"], purpose="query", classification=DataClassification.GENERAL)
    llm = GeminiLLMProvider(backend=VERTEX, project="p", model="gemini-9-nobody-has-priced", client=Google())
    with meter.counted_as(meter.DAILY_TIP):
        llm.complete(question())
    search, tip = of(meter.SEARCH)[0], of(meter.DAILY_TIP)[0]
    assert (search.input_tokens, search.unreported_calls, search.unpriced_calls, search.estimated_cost_usd) == (0, 1, 1, 0.0)
    assert (tip.input_tokens, tip.unreported_calls, tip.unpriced_calls, tip.estimated_cost_usd) == (420, 0, 1, 0.0)
    now = admin_client.get(USAGE).json()["periods"]["today"]["now"]
    assert (now["cost_usd"], now["unpriced_calls"], now["unreported_calls"]) == (0.0, 2, 1), "the screen is told, so that it never says $0"


def test_the_tokens_vertex_reports_for_an_embedding_are_priced():
    google = Google()
    google.embed_content = lambda **kwargs: type("R", (), {"embeddings": [type("E", (), {
        "values": [1.0] * 256, "statistics": type("S", (), {"token_count": 1000.0, "truncated": False})()})()]})()
    google_providers(google)[1].embed(["x"], purpose="query", classification=DataClassification.GENERAL)
    [row] = totals()
    assert (row.input_tokens, row.unreported_calls) == (1000, 0) and row.estimated_cost_usd == pytest.approx(0.00015)


# ---- it never costs anybody an answer ---------------------------------------------------------------

def test_a_meter_that_fails_costs_nobody_their_answer(member, google, monkeypatch, caplog):
    def broken(*_args):
        raise RuntimeError("asked: what should I eat")

    monkeypatch.setattr(meter, "add", broken)
    with caplog.at_level(logging.WARNING, logger="veye.usage"):
        assert ask(member)["outcome"] == "answered"
    assert of(meter.CHAT) == [] and "were not counted: RuntimeError" in caplog.text and "eat" not in caplog.text, "said, without a word of theirs"


def test_no_transaction_is_held_while_a_model_is_asked(member, google, monkeypatch):
    opened: list[str] = []
    real = google.generate_content
    write = meter._write
    monkeypatch.setattr(meter, "_write", lambda uses: (opened.append("counted"), write(uses)))
    google.generate_content = lambda **kwargs: (opened.append("asked"), real(**kwargs))[1]
    ask(member)
    assert opened == ["counted", "asked", "counted"], "the search, then the model, and only then its count"


# ---- adding up -------------------------------------------------------------------------------------------

def test_the_same_day_purpose_and_model_is_one_row_for_each_member_and_one_for_nobody(member):
    for _ in range(3):
        used(member_id=member.member_id, input_tokens=5, estimated_cost_usd=0.25)
        used(input_tokens=7, unpriced_calls=1)
    used(day=meter.today() - timedelta(days=1))
    rows = {(row.day == meter.today(), row.member_id): (row.calls, row.input_tokens, row.estimated_cost_usd, row.unpriced_calls) for row in totals()}
    assert rows == {(True, member.member_id): (3, 15, 0.75, 0), (True, None): (3, 21, 0.0, 3), (False, None): (1, 0, 0.0, 0)}


def test_two_that_end_at_the_same_moment_are_both_counted(pg_sessionmaker, monkeypatch):  # noqa: F811
    """On PostgreSQL, which is where there is more than one at a time."""
    monkeypatch.setattr("app.db.session.SessionLocal", pg_sessionmaker)
    with pg_sessionmaker() as db:
        somebody = Member(email="two@demo.veye.test", display_name="Two Demo")
        db.add(somebody)
        db.commit()
        whose = somebody.id
    together = threading.Barrier(8)

    def one(member_id):
        for _ in range(10):
            together.wait(timeout=30)
            with meter.counted_as(meter.CHAT, member_id):
                meter.count("google-vertex", MODEL, input_tokens=3, output_tokens=2, cost_usd=0.5)

    threads = [threading.Thread(target=one, args=(whose if n % 2 else None,)) for n in range(8)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    with pg_sessionmaker() as db:
        rows = {row.member_id: (row.calls, row.input_tokens, row.output_tokens, row.estimated_cost_usd) for row in db.query(AiUsageDay)}
    assert rows == {whose: (40, 120, 80, 20.0), None: (40, 120, 80, 20.0)}


def test_a_member_deleted_while_the_model_was_answering_was_still_paid_for(pg_sessionmaker, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.db.session.SessionLocal", pg_sessionmaker)
    with meter.counted_as(meter.CHAT, uuid4()):
        meter.count("google-vertex", MODEL, input_tokens=3, output_tokens=2, cost_usd=0.5)
    with pg_sessionmaker() as db:
        [row] = db.query(AiUsageDay).all()
        assert (row.member_id, row.calls, row.estimated_cost_usd) == (None, 1, 0.5)


def test_deleting_a_member_leaves_the_amounts_and_not_whose_they_were(member, admin_client):
    whose = member.member_id
    used(member_id=whose, estimated_cost_usd=0.5)
    used(estimated_cost_usd=0.25)
    used(member_id=whose, purpose=meter.SEARCH, unpriced_calls=1)
    assert admin_client.put(f"{USAGE}/members/{whose}/limit", json={"messages_a_day": 5}).status_code == 204
    before = admin_client.get(USAGE).json()["periods"]["today"]["now"]
    gone = member.post("/api/v1/members/me/erasure", json={"password": "correct-horse-battery", "confirm": "DELETE"})
    assert gone.status_code in (200, 202), gone.text
    with SessionLocal() as db:
        assert db.query(Member).filter(Member.id == whose).count() == 0, "the purge ran"
        assert db.query(AiMemberLimit).count() == 0
    assert {(row.purpose, row.member_id, row.calls, row.estimated_cost_usd) for row in totals()} == {(meter.CHAT, None, 2, 0.75), (meter.SEARCH, None, 1, 0.0)}
    after = admin_client.get(USAGE).json()["periods"]["today"]["now"]
    assert after == before, "what Google will bill has not changed"
    page = admin_client.get(f"{USAGE}/members?period=today").json()
    assert page["rows"] == [] and page["rest_usd"] == page["total_usd"] == 0.75


# ---- the screen's figures ------------------------------------------------------------------------------------

def test_a_period_is_compared_with_the_same_number_of_days_before():
    month = report.period(report.MONTH, date(2026, 12, 28))
    assert (month.start, month.before_start, month.before_end) == (date(2026, 12, 1), date(2026, 11, 1), date(2026, 11, 28))
    short = report.period(report.MONTH, date(2027, 3, 31))
    assert (short.before_start, short.before_end) == (date(2027, 2, 1), date(2027, 2, 28)), "a shorter month ends where it ends"
    new_year = report.period(report.MONTH, date(2027, 1, 1))
    assert (new_year.start, new_year.before_start, new_year.before_end) == (date(2027, 1, 1), date(2026, 12, 1), date(2026, 12, 1))
    month = report.period(report.LAST_30, date(2026, 12, 28))
    assert (month.start, month.before_start, month.before_end) == (date(2026, 11, 29), date(2026, 10, 30), date(2026, 11, 28))
    assert report.period(report.TODAY, date(2026, 12, 28)).before_start == date(2026, 12, 27)


def test_the_screen_before_anything_was_counted(admin_client):
    shown = admin_client.get(USAGE).json()
    assert shown["counting_since"] is None and len(shown["days"]) == 30 and {day["cost_usd"] for day in shown["days"]} == {0.0}
    assert shown["periods"]["month"]["before"] is None and shown["periods"]["month"]["purposes"] == []
    assert (shown["limits"]["dollars_a_day"], shown["limits"]["messages_a_day"], shown["limits"]["all_spent"]) == (None, None, False), "no limit for now"
    assert admin_client.get(f"{USAGE}/members").json()["rows"] == []


def test_the_screen_adds_up(member, admin_client):
    today = meter.today()
    used(member_id=member.member_id, estimated_cost_usd=0.75, calls=4, failed_calls=1, input_tokens=100, output_tokens=20)
    used(purpose=meter.DAILY_TIP, estimated_cost_usd=0.25)
    used(day=today - timedelta(days=1), estimated_cost_usd=0.5)
    used(day=today - timedelta(days=40), estimated_cost_usd=2.0)
    shown = admin_client.get(USAGE).json()
    now = shown["periods"]["today"]
    assert (now["now"]["cost_usd"], now["now"]["answers"], now["now"]["calls"]) == (1.0, 3, 5), "an answer is a reply in the chat that arrived"
    assert now["before"]["cost_usd"] == 0.5
    assert shown["periods"]["last_30_days"]["now"]["cost_usd"] == 1.5 and shown["periods"]["last_30_days"]["before"] is None, "only part of it was counted"
    assert [(row["label"], row["cost_usd"]) for row in now["purposes"]] == [("Sprout chat", 0.75), ("Daily Health tip", 0.25)]
    assert [day["cost_usd"] for day in shown["days"]][-2:] == [0.5, 1.0] and shown["days"][-1]["day"] == today.isoformat()
    page = admin_client.get(f"{USAGE}/members?period=today").json()
    [row] = page["rows"]
    assert (row["name"], row["answers"], row["cost_usd"], row["share"], row["last_used"]) == ("Asha Demo", 3, 0.75, 0.75, today.isoformat())
    assert (page["total_usd"], page["rest_usd"]) == (1.0, 0.25)


def test_members_are_sorted_by_cost_searched_and_paged_and_an_archived_one_stays_in_the_total(admin_client):
    with SessionLocal() as db:
        people = [Member(email=f"p{n}@demo.veye.test", display_name=f"Person {n:02d}") for n in range(25)]
        db.add_all(people)
        db.flush()
        people[24].archived_at = datetime.now(timezone.utc)
        leaving = Member(email="leaving@demo.veye.test", display_name="Leaving Soon", erasure_requested_at=datetime.now(timezone.utc))
        quiet = Member(email="quiet@demo.veye.test", display_name="Quiet 100% Demo")
        db.add_all([leaving, quiet])
        db.flush()
        for n, person in enumerate(people):
            meter.add(db, meter.Use(day=meter.today(), purpose=meter.CHAT, provider="google-vertex", model=MODEL, member_id=person.id, estimated_cost_usd=float(n)))
        meter.add(db, meter.Use(day=meter.today(), purpose=meter.CHAT, provider="google-vertex", model=MODEL, member_id=leaving.id, estimated_cost_usd=100.0))
        db.commit()
    first = admin_client.get(f"{USAGE}/members?page_size=10").json()
    assert first["total"] == 25 and [row["name"] for row in first["rows"][:2]] == ["Person 24", "Person 23"] and first["rows"][0]["archived"]
    assert (first["total_usd"], first["rest_usd"]) == (400.0, 100.0), "somebody who asked to be deleted is not named, and is in the total"
    last = admin_client.get(f"{USAGE}/members?page_size=10&page=3").json()
    assert [row["name"] for row in last["rows"]] == [f"Person {n:02d}" for n in (4, 3, 2, 1, 0)]
    found = admin_client.get(f"{USAGE}/members", params={"q": "person 07"}).json()
    assert [(row["name"], row["share"]) for row in found["rows"]] == [("Person 07", 7 / 400)]
    assert [row["last_used"] for row in admin_client.get(f"{USAGE}/members", params={"q": "quiet"}).json()["rows"]] == [None], "found before there is any use"
    assert [row["name"] for row in admin_client.get(f"{USAGE}/members", params={"q": "%"}).json()["rows"]] == ["Quiet 100% Demo"], "a percent sign is a percent sign"
    assert admin_client.get(f"{USAGE}/members", params={"q": "leaving"}).json()["rows"] == []


def test_a_price_that_changes_is_said():
    """By hand, from PRICES: twice as much from New Year's Day."""
    assert report.price_changes({MODEL}, date(2026, 12, 28)) == [{"model": MODEL, "on": date(2027, 1, 1), "times": 2.0}]
    assert report.price_changes({MODEL}, date(2026, 11, 1)) == [] == report.price_changes({"nobody"}, date(2026, 12, 28))


def test_the_screen_is_the_team_s_and_says_nothing_of_anybody_s_health(member, admin_client):
    for path in (USAGE, f"{USAGE}/members"):
        assert member.get(path).status_code == 401
    used(member_id=member.member_id)
    [row] = admin_client.get(f"{USAGE}/members").json()["rows"]
    assert set(row) == {"member_id", "name", "email", "archived", "answers", "cost_usd", "unpriced_calls", "share", "last_used", "own_limit", "messages_a_day"}
    assert {column.name for column in AiUsageDay.__table__.columns} == {"id", *meter.KEY, *meter.AMOUNTS}, "how much, and nothing of what was said"


# ---- limits -------------------------------------------------------------------------------------------------------

def set_limits(admin, dollars=None, messages=None):
    response = admin.put(f"{USAGE}/limits", json={"dollars_a_day": dollars, "messages_a_day": messages})
    assert response.status_code == 200, response.text
    return response.json()


def test_there_is_no_limit_until_somebody_sets_one(member):
    used(member_id=member.member_id, calls=9_000, estimated_cost_usd=9_000.0)
    assert ask(member)["outcome"] == "answered"


def test_messages_a_day_and_one_member_s_own_number(member, admin_client):
    set_limits(admin_client, messages=2)
    assert [ask(member)["outcome"] for _ in range(3)] == ["answered", "answered", "unavailable"]
    refused = ask(member)
    assert refused["reply"] == limits.LIMIT_REACHED and refused["actions"] == []
    with SessionLocal() as db:
        assert db.query(AiTraceEvent).order_by(AiTraceEvent.created_at.desc()).first().error_category == "daily_limit"
    assert of(meter.CHAT)[0].calls == 2, "no model was asked"
    own = f"{USAGE}/members/{member.member_id}/limit"
    assert admin_client.put(own, json={"messages_a_day": 3}).status_code == 204
    assert [ask(member)["outcome"] for _ in range(2)] == ["answered", "unavailable"]
    assert admin_client.put(own, json={"messages_a_day": None}).status_code == 204
    assert ask(member)["outcome"] == "answered", "no limit for them"
    [row] = admin_client.get(f"{USAGE}/members").json()["rows"]
    assert (row["own_limit"], row["messages_a_day"]) == (True, None)
    assert admin_client.delete(own).status_code == 204
    assert ask(member)["outcome"] == "unavailable", "back to what everyone has"
    set_limits(admin_client)
    assert ask(member)["outcome"] == "answered", "and off again"


def test_yesterday_s_messages_are_not_today_s(member, admin_client):
    used(member_id=member.member_id, day=meter.today() - timedelta(days=1), calls=50)
    set_limits(admin_client, messages=1)
    assert [ask(member)["outcome"] for _ in range(2)] == ["answered", "unavailable"]


def test_dollars_a_day_for_all_of_sprout_together(member, google, admin_client):
    set_limits(admin_client, dollars=1)
    # The team's own use, and the tip for everyone, are not Sprout's.
    for purpose in (meter.DAILY_TIP, meter.INDEXING, meter.PREVIEW, meter.SEARCH):
        used(purpose=purpose, estimated_cost_usd=5.0)
    assert ask(member)["outcome"] == "answered"
    used(estimated_cost_usd=1.0)
    asked = len(google.generated)
    assert ask(member)["reply"] == limits.LIMIT_REACHED
    # A guide goes on: the member is asked to choose, as when it cannot tell.
    assert member.post(f"{GUIDE}/start").status_code == 200
    step = member.post(f"{GUIDE}/answer", json={"text": "banana"}).json()
    assert step["clarification"] and member.post(f"{GUIDE}/answer", json={"choice": "why_to"}).status_code == 200
    # An administrator can still try it out.
    assert len(google.generated) == asked
    assert admin_client.post("/api/v1/admin/companion/advanced/preview", json={"persona": "new_member", "question": "snack"}).json()["outcome"] == "answered"
    # The limit is for everyone, whatever number a member has of their own.
    assert admin_client.put(f"{USAGE}/members/{member.member_id}/limit", json={"messages_a_day": None}).status_code == 204
    assert ask(member)["outcome"] == "unavailable"
    assert admin_client.get(USAGE).json()["limits"]["all_spent"] is True


def test_somebody_who_may_not_be_safe_is_answered_whatever_the_limit_says(member, admin_client):
    set_limits(admin_client, dollars=0.01, messages=1)
    used(member_id=member.member_id, calls=5, estimated_cost_usd=5.0)
    sad = ask(member, "I'm feeling a bit stressed today.")
    assert sad["reply"].startswith("That sounds like a lot to carry today. ") and SUPPORT in sad["reply"] and limits.LIMIT_REACHED in sad["reply"]
    reply = ask(member, CRISIS)
    assert reply["outcome"] == "escalated" and limits.LIMIT_REACHED not in reply["reply"]
    # And what they say next is not met with "tomorrow".
    assert ask(member, FOOD)["reply"] == STILL_HERE
    assert ask(member, "How much magnesium should I take?")["outcome"] == "prohibited", "fixed words cost nothing"


def test_the_personal_tip_waits_for_tomorrow_too(member, google, admin_client):
    with_a_tip_to_write(member)
    set_limits(admin_client, dollars=1)
    used(estimated_cost_usd=1.0)
    assert member.get("/api/v1/companion/personal-tip").json()["generated"] is False and google.generated == []
    set_limits(admin_client)
    member.get("/api/v1/companion/personal-tip")
    assert len(google.generated) == 1, "asked for once there is room"


@pytest.mark.parametrize("sent", [{"dollars_a_day": 0, "messages_a_day": None}, {"dollars_a_day": -1, "messages_a_day": None}, {"dollars_a_day": None, "messages_a_day": 0},
                                  {"dollars_a_day": None, "messages_a_day": 1.5}, {"dollars_a_day": 1_000_000, "messages_a_day": None}, {"dollars_a_day": 1}, {}])
def test_a_limit_is_a_sensible_number_or_nothing(admin_client, sent):
    assert admin_client.put(f"{USAGE}/limits", json=sent).status_code == 422
    assert admin_client.get(USAGE).json()["limits"]["dollars_a_day"] is None


def test_a_change_of_a_limit_is_recorded_and_no_change_is_not(member, admin_client):
    set_limits(admin_client, dollars=2.5, messages=40)
    set_limits(admin_client, dollars=2.5, messages=40)
    own = f"{USAGE}/members/{member.member_id}/limit"
    admin_client.put(own, json={"messages_a_day": 5})
    admin_client.put(own, json={"messages_a_day": 5})
    admin_client.delete(own)
    admin_client.delete(own)
    with SessionLocal() as db:
        kept = [(row.action, row.entity_id, row.details) for row in db.query(AdminAuditEntry).filter(AdminAuditEntry.action.startswith("ai_usage.")).order_by(AdminAuditEntry.created_at)]
    who = str(member.member_id)
    assert kept == [
        ("ai_usage.limits_changed", limits.LIMITS_KEY, {"dollars_a_day": "2.5", "messages_a_day": "40", "dollars_a_day_before": "no limit", "messages_a_day_before": "no limit"}),
        ("ai_usage.member_limit_changed", who, {"messages_a_day": "5", "messages_a_day_before": "the same as everyone"}),
        ("ai_usage.member_limit_changed", who, {"messages_a_day": "the same as everyone", "messages_a_day_before": "5"})]
    shown = admin_client.get("/api/v1/admin/companion/advanced/audit?area=companion").json()["rows"]
    assert {row["action"] for row in shown} >= {"ai_usage.limits_changed", "ai_usage.member_limit_changed"}
    assert admin_client.get(USAGE).json()["limits"]["updated_by"]


def test_a_member_who_is_not_there_has_no_limit_to_set(admin_client):
    for call in (lambda path: admin_client.put(path, json={"messages_a_day": 5}), admin_client.delete):
        assert call(f"{USAGE}/members/{uuid4()}/limit").status_code == 404


def test_a_retry_that_worked_is_one_answer_and_one_failure():
    google = Google()
    real, asked = google.generate_content, []

    def second_time(**kwargs):
        asked.append(1)
        if len(asked) == 1:
            raise Unreachable("down")
        return real(**kwargs)

    google.generate_content = second_time
    with meter.counted_as(meter.DAILY_TIP):
        assert google_providers(google)[0].complete(question()).attempts == 2
    [row] = totals()
    assert (row.calls, row.failed_calls, row.input_tokens) == (2, 1, 420)


def test_the_daily_tip_counts_each_time_it_was_asked_for():
    with SessionLocal() as db:
        DailyTipService(db, google_providers(Google())[0]).write(by="test")
    [row] = totals()
    assert row.purpose == meter.DAILY_TIP and row.calls == 2, "the double's answer is no tip, so it was asked again"
