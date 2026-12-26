"""Sprout may also know the Health Assessment and the Simple Quiz (owner,
26 Dec 2026): counts and trends only, under version 2 of the personalization
words. Somebody who agreed to version 1 keeps exactly what they agreed to."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.auth.models import UserAccount
from app.auth.provider import principal_for
from app.companion.context import HealthAssessmentSummary, MemberContextService, SimpleQuizSummary, UnavailableSummary
from app.companion.policy import PolicyEngine
from app.db.session import SessionLocal
from app.main import app
from app.sprout_permission.models import MemberSproutPermission
from app.sprout_permission.terms import FIRST_VERSION
from tests.conftest import sign_up, turn_on_sprout
from tests.test_health_assessment_simple_quiz import ha_answers, sq_answers

QUESTION = "How did my health assessment and my simple quiz go?"


def _member(email: str) -> TestClient:
    client = TestClient(app)
    assert sign_up(client, email=email).status_code == 201
    for total in (2, 1):
        assert client.post("/api/v1/health-assessment/calculate", json={"input": {"answers": ha_answers(total)}}).status_code == 201
    assert client.post("/api/v1/simple-quiz/calculate", json={"input": {"answers": sq_answers(("need_coffee",))}}).status_code == 201
    assert client.post("/api/v1/simple-quiz/calculate", json={"input": {"answers": sq_answers(("need_coffee", "crave_sweets"))}}).status_code == 201
    return client


def _context(email: str):
    with SessionLocal() as db:
        user = db.query(UserAccount).filter(UserAccount.email == email).one()
        principal = principal_for(user, None)
        decision = PolicyEngine().evaluate(QUESTION)
        return MemberContextService(db).build(principal, decision.member_data_scopes, decision)


def test_with_the_current_words_sprout_gets_the_latest_totals_and_trends_and_nothing_more(client):
    member = _member("quiz.v2@demo.veye.test")
    assert turn_on_sprout(member).status_code == 200
    context = _context("quiz.v2@demo.veye.test")

    assert {"health_assessment_summary", "simple_quiz_summary"} <= set(context.scopes)
    ha, sq = context.health_assessment, context.simple_quiz
    assert isinstance(ha, HealthAssessmentSummary) and ha.total == 11 and ha.trend == "improved" and ha.attempts == 2
    assert isinstance(sq, SimpleQuizSummary) and (sq.yes_count, sq.no_count, sq.previous_yes_count, sq.attempts) == (2, 6, 1, 2)
    rendered = "\n".join(context.lines())
    assert "health_assessment: total 11 of 33" in rendered and "simple_quiz: 2 yes and 6 no of 8" in rendered
    # Never an amount, never an answer.
    assert "epa" not in rendered.lower() and "need_coffee" not in rendered and "g " not in rendered.split("health_assessment")[1][:60]


def test_personalization_off_gives_neither(client):
    _member("quiz.off@demo.veye.test")
    context = _context("quiz.off@demo.veye.test")
    assert context.scopes == ()
    assert isinstance(context.health_assessment, UnavailableSummary) and isinstance(context.simple_quiz, UnavailableSummary)


def test_somebody_who_agreed_to_the_first_words_keeps_the_first_five_only(client):
    member = _member("quiz.v1@demo.veye.test")
    assert turn_on_sprout(member).status_code == 200
    with SessionLocal() as db:   # as if they had agreed before version 2
        user = db.query(UserAccount).filter(UserAccount.email == "quiz.v1@demo.veye.test").one()
        db.query(MemberSproutPermission).filter(MemberSproutPermission.member_id == user.member_id).update({"policy_version": FIRST_VERSION})
        db.commit()
    context = _context("quiz.v1@demo.veye.test")

    assert "health_assessment_summary" not in context.scopes and "simple_quiz_summary" not in context.scopes
    assert "health_number_summary" in context.scopes          # what they did agree to still works
    for summary in (context.health_assessment, context.simple_quiz):
        assert isinstance(summary, UnavailableSummary) and "turn personalization on again" in summary.reason
