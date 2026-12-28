"""The "are you human" check on the public forms (app/human_check).

Off until both keys are set, and off means exactly what was there before. On,
it stands in front of every public action that emails an address somebody typed
or writes without a sign-in. Cloudflare is never called: a double answers for
it, and conftest fails a test that looks its name up.
"""

from __future__ import annotations

import io
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.rate_limit import LIMITS, RateLimitEvent
from app.core.runtime import build_runtime, configure_runtime, get_runtime
from app.db.session import SessionLocal, engine
from app.human_check.guard import DID_NOT_LOAD, MISSING, NOT_LOADED, REFUSED
from app.human_check.verifier import ASK, TurnstileVerifier, Verdict, build_human_verifier, misconfigured
from app.main import app
from app.requests.models import MemberRequest
from tests.conftest import sign_up
from tests.test_prospects import ANSWERS, publish

SITE, SECRET = "0x4AAAAAAAsite", "0x4AAAAAAAsecret-value"
HEADER = "X-Veye-Human-Check"
STRANGER = "stranger@demo.veye.test"


class Double:
    """Cloudflare, as far as VEYE knows."""

    def __init__(self, verdict: Verdict = Verdict.PERSON) -> None:
        self.verdict = verdict
        self.asked: list[str] = []
        self.connections_held: list[int] = []

    def ask(self, token: str) -> Verdict:
        self.asked.append(token)
        self.connections_held.append(engine.pool.checkedout())
        return self.verdict


def switch_on(verdict: Verdict = Verdict.PERSON) -> Double:
    double = Double(verdict)
    config = get_runtime().settings.model_copy(update={"turnstile_site_key": SITE, "turnstile_secret_key": SECRET})
    configure_runtime(settings=config, human=double)
    return double


def _capture(http: TestClient) -> dict:
    notice = http.get("/api/v1/prospects/policy").json()["notice"]
    return {"email": STRANGER, "answers": ANSWERS, "idempotency_key": "key-0123456789abcdef",
            "consent": {"agreed": True, "notice_version": notice["version"], "notice_hash": notice["hash"]}}


# Every public action the check stands in front of: its path, what is sent, the
# answer when it goes through, and the caller's counter.
FORMS = {
    "sign-up": ("/api/v1/auth/sign-up", lambda _: {"first_name": "Str", "last_name": "Anger", "email": STRANGER,
                                                   "password": "correct-horse-battery"}, 202, "signup"),
    "forgot": ("/api/v1/auth/forgot-password", lambda _: {"email": STRANGER}, 202, "forgot_password"),
    "forgot-admin": ("/api/v1/auth/forgot-password", lambda _: {"email": STRANGER, "portal": "admin"}, 202, "forgot_password"),
    "resend": ("/api/v1/auth/resend-verification", lambda _: {"email": STRANGER}, 202, "resend_verification"),
    "help": ("/api/v1/requests", lambda _: {"kind": "help_question", "message": "How do I start?"}, 201, "public_request"),
    "contact": ("/api/v1/requests", lambda _: {"kind": "contact_us", "message": "Hello there"}, 201, "public_request"),
    "save-result": ("/api/v1/prospects/assessment", _capture, 201, "prospect_capture"),
    "recover": ("/api/v1/prospects/recover", lambda _: {"email": STRANGER}, 202, "prospect_recover"),
}


@pytest.fixture
def saving_on(admin_client):
    assert publish(admin_client, "days", 30).status_code == 200


def send(http: TestClient, form: str, token: str | None = None):
    path, body, _, _ = FORMS[form]
    return http.post(path, json=body(http), headers={HEADER: token} if token is not None else {})


def counted(bucket: str, prefix: str = "ip:") -> int:
    with SessionLocal() as db:
        return db.query(RateLimitEvent).filter(RateLimitEvent.bucket == bucket, RateLimitEvent.subject.startswith(prefix)).count()


def requests_held() -> int:
    with SessionLocal() as db:
        return db.query(MemberRequest).count()


# ---- off -----------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_off_every_form_works_as_it_did_and_nobody_is_asked(client, saving_on, form, monkeypatch):
    monkeypatch.setattr(TurnstileVerifier, "ask", lambda *_: pytest.fail("Cloudflare was asked while the check is off"))
    assert get_runtime().human is None
    assert client.get("/api/v1/human-check").json() == {"site_key": None}
    assert send(client, form).status_code == FORMS[form][2]
    assert counted("human_answer", "") == 0


def test_the_keys_are_read_from_the_settings_and_nothing_else_switches_it_on():
    off = Settings(database_url="sqlite://", turnstile_site_key="", turnstile_secret_key=" ")
    assert not off.human_check_on and build_human_verifier(off) is None and misconfigured(off) is None
    on = Settings(database_url="sqlite://", turnstile_site_key=f"{SITE}\n", turnstile_secret_key=f"{SECRET}\n")
    assert on.human_check_on and misconfigured(on) is None and on.turnstile_site_key == SITE
    runtime = build_runtime(on)
    assert isinstance(runtime.human, TurnstileVerifier)
    assert SECRET not in repr(on) and SECRET not in repr(runtime)


# ---- half set up -----------------------------------------------------------------------

@pytest.mark.parametrize(("given", "missing"), [({"turnstile_site_key": SITE}, "VEYE_TURNSTILE_SECRET_KEY"),
                                                ({"turnstile_secret_key": SECRET}, "VEYE_TURNSTILE_SITE_KEY")])
def test_one_key_alone_stops_a_deployment_and_is_said_on_a_laptop(given, missing, monkeypatch, caplog):
    import app.main as main
    from tests.test_premortem_infra import _production

    for var in ("K_SERVICE", "CLOUD_RUN_JOB"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(main, "settings", _production(**given))
    with pytest.raises(RuntimeError, match=missing) as refused:
        with TestClient(main.app):
            pass
    assert SECRET not in str(refused.value)

    laptop = Settings(database_url="sqlite://", environment="development", **given)
    assert build_human_verifier(laptop) is None
    monkeypatch.setattr(main, "settings", laptop)
    with caplog.at_level(logging.WARNING, logger="veye.api"), TestClient(main.app):
        pass
    assert missing in caplog.text and SECRET not in caplog.text


def test_cloudflares_own_test_keys_do_not_pass_for_a_check_in_a_deployment():
    from tests.test_premortem_infra import _production

    always_yes = {"turnstile_site_key": "1x00000000000000000000AA", "turnstile_secret_key": "1x0000000000000000000000000000000AA"}
    assert "test keys" in (misconfigured(_production(**always_yes)) or "")
    assert misconfigured(Settings(database_url="sqlite://", environment="development", **always_yes)) is None
    assert misconfigured(_production(turnstile_site_key=SITE, turnstile_secret_key=SECRET)) is None


# ---- on --------------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_on_a_good_answer_goes_through_and_no_connection_is_held_meanwhile(client, saving_on, form):
    cloudflare = switch_on()
    assert client.get("/api/v1/human-check").json() == {"site_key": SITE}
    assert send(client, form, "good-token").status_code == FORMS[form][2]
    assert cloudflare.asked == ["good-token"] and cloudflare.connections_held == [0]


@pytest.mark.parametrize("form", FORMS)
def test_on_a_missing_answer_is_refused_and_costs_nothing(client, saving_on, mailbox, form):
    cloudflare = switch_on()
    for token in (None, "  "):
        answer = send(client, form, token)
        assert (answer.status_code, answer.json()) == (403, {"detail": MISSING, "code": "human_check"})
    assert cloudflare.asked == [] and mailbox.sent == [] and requests_held() == 0
    assert counted(FORMS[form][3], "") == 0, "a page that did not load the check does not use up anybody's allowance"


@pytest.mark.parametrize("form", FORMS)
def test_on_a_bad_answer_is_refused_and_counts_against_the_sender_only(client, saving_on, mailbox, form):
    switch_on(Verdict.REFUSED)
    answer = send(client, form, "made-up")
    assert (answer.status_code, answer.json()) == (403, {"detail": REFUSED, "code": "human_check"})
    assert mailbox.sent == [] and requests_held() == 0
    assert counted(FORMS[form][3], "ip:") == 1
    # The address somebody typed is not used up by a script's made-up tokens.
    assert [counted(bucket, "addr:") for bucket in ("prospect_capture", "prospect_recover_address", "resend_verification")] == [0, 0, 0]


def test_a_caller_over_the_limit_is_told_so_without_cloudflare_being_asked(client):
    cloudflare = switch_on(Verdict.REFUSED)
    most = LIMITS["public_request"].per_subject
    for number in range(most):
        assert send(client, "help", f"token-{number}").status_code == 403
    assert send(client, "help", "one-more").status_code == 429
    assert len(cloudflare.asked) == most


def test_a_used_answer_is_refused_even_if_cloudflare_would_take_it_again(client):
    """Cloudflare says a repeat within a few seconds may be accepted."""
    cloudflare = switch_on()
    assert send(client, "help", "one-token").status_code == 201
    again = send(client, "forgot", "one-token")
    assert (again.status_code, again.json()["detail"]) == (403, REFUSED)
    assert cloudflare.asked == ["one-token"] and requests_held() == 1
    with SessionLocal() as db:
        assert "one-token" not in {row.subject for row in db.query(RateLimitEvent)}, "a hash is kept, never the token"
    assert send(client, "forgot", "another-token").status_code == 202


def test_an_answer_longer_than_a_token_is_refused_without_asking(client):
    cloudflare = switch_on()
    assert send(client, "help", "x" * 2049).status_code == 403
    assert cloudflare.asked == []


@pytest.mark.parametrize("token", ["any-token", NOT_LOADED])
def test_cloudflare_silent_lets_the_visitor_through_under_the_same_limits(client, token):
    switch_on(Verdict.SILENT)
    most = LIMITS["public_request"].per_subject
    for number in range(most):
        assert send(client, "help", token if token == NOT_LOADED else f"{token}-{number}").status_code == 201
    assert send(client, "help", token).status_code == 429


def test_a_page_that_says_the_check_did_not_load_is_believed_only_if_cloudflare_is_silent(client):
    cloudflare = switch_on(Verdict.REFUSED)       # it answers, so there is no outage
    for _ in range(2):
        answer = send(client, "help", NOT_LOADED)
        assert (answer.status_code, answer.json()["detail"]) == (403, DID_NOT_LOAD)
    assert cloudflare.asked == [NOT_LOADED, NOT_LOADED]


def test_the_check_says_nothing_about_whether_an_address_has_an_account(client):
    sign_up(client)
    client.cookies.clear()
    switch_on(Verdict.REFUSED)
    for path in ("/api/v1/auth/forgot-password", "/api/v1/auth/resend-verification"):
        said = [client.post(path, json={"email": email}, headers={HEADER: f"{path}{email}"})
                for email in ("aditya.demo@demo.veye.test", STRANGER)]
        assert said[0].status_code == said[1].status_code == 403 and said[0].content == said[1].content


def test_people_who_are_signed_in_are_never_asked(member_client, admin_client):
    cloudflare = switch_on(Verdict.REFUSED)
    for http in (member_client, admin_client):
        assert http.get("/api/v1/human-check").json() == {"site_key": None}, "so their pages load nothing"
        assert send(http, "forgot").status_code == 202
        assert send(http, "help").status_code == 201
    # A cookie that is not a session does not count as one.
    with TestClient(app) as stranger:
        stranger.cookies.set(get_runtime().settings.member_cookie, "made-up")
        assert stranger.post("/api/v1/requests", json={"kind": "help_question", "message": "hello"}).status_code == 403
    assert cloudflare.asked == []


def test_signing_in_is_not_included(client):
    sign_up(client)
    client.cookies.clear()
    cloudflare = switch_on(Verdict.REFUSED)
    signed_in = client.post("/api/v1/auth/sign-in", json={"email": "aditya.demo@demo.veye.test",
                                                          "password": "correct-horse-battery", "remember": True})
    assert signed_in.status_code == 200 and cloudflare.asked == []


# ---- what is said to Cloudflare, and how its answers are read -------------------------------

class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def cloudflare_says(monkeypatch, answer) -> list:
    sent: list = []

    def urlopen(request, timeout=None):
        sent.append((request, timeout))
        if isinstance(answer, Exception):
            raise answer
        return _Answer(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return sent


def _http_error(code: int, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(ASK, code, "no", None, io.BytesIO(body))  # type: ignore[arg-type]


def test_only_the_secret_and_the_token_are_sent_and_the_wait_is_short(monkeypatch):
    sent = cloudflare_says(monkeypatch, {"success": True})
    assert TurnstileVerifier(SECRET).ask("a token&more=1") is Verdict.PERSON
    [(request, timeout)] = sent
    assert request.full_url == ASK and timeout <= 3
    assert urllib.parse.parse_qs(request.data.decode()) == {"secret": [SECRET], "response": ["a token&more=1"]}


@pytest.mark.parametrize(("answer", "verdict"), [
    ({"success": False, "error-codes": ["invalid-input-response"]}, Verdict.REFUSED),
    ({"success": False, "error-codes": ["timeout-or-duplicate"]}, Verdict.REFUSED),
    ({"success": "true"}, Verdict.REFUSED),
    (b"<html>", Verdict.REFUSED),
    (_http_error(400, b"bad"), Verdict.REFUSED),
    (_http_error(400, b'{"success": false, "error-codes": ["bad-request"]}'), Verdict.REFUSED),
    ({"success": False, "error-codes": ["internal-error"]}, Verdict.SILENT),
    (_http_error(503), Verdict.SILENT),
    (_http_error(429), Verdict.SILENT),
    (TimeoutError("slow"), Verdict.SILENT),
    (urllib.error.URLError("unreachable"), Verdict.SILENT),
])
def test_how_an_answer_is_read_and_a_silence_is_logged_without_the_token(monkeypatch, caplog, answer, verdict):
    cloudflare_says(monkeypatch, answer)
    with caplog.at_level(logging.INFO, logger="veye.human_check"):
        assert TurnstileVerifier(SECRET).ask("the-token") is verdict
    assert ("let through" in caplog.text) == (verdict is Verdict.SILENT)
    assert "the-token" not in caplog.text and SECRET not in caplog.text


def test_a_secret_cloudflare_does_not_accept_is_our_error_and_not_the_visitors(monkeypatch, caplog):
    cloudflare_says(monkeypatch, {"success": False, "error-codes": ["invalid-input-secret"]})
    with caplog.at_level(logging.ERROR, logger="veye.human_check"):
        assert TurnstileVerifier(SECRET).ask("the-token") is Verdict.SILENT
    assert "VEYE_TURNSTILE_SECRET_KEY" in caplog.text and SECRET not in caplog.text
