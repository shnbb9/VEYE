"""Pre-mortem of 24 Dec 2026: how sign-in, account email and the console's
administrator guard would have failed in production, each pinned here.

  * argon2 work is bounded per process (64 MiB a hash, unbounded before);
  * no transaction or pooled connection is held while a mail server answers,
    and the forgot-password answer does not wait for one;
  * the scheduled delivery stops on a time budget and on a failing transport;
  * a parallel burst of sign-ins cannot all pass the throttle, and success
    clears only its own address's failures;
  * only the newest reset link works, and a link is spent under a row lock;
  * the last-administrator guard locks before it counts, and a command-line
    job can provision the first administrator by invitation;
  * two sign-ups for one address at once give the loser the ordinary 409;
  * a daily cap holds email back (as retry) except the crisis and password notices;
  * one account's or one address's mailbox has a cap whoever is asking.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta, timezone
from itertools import count

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.core.runtime import configure_runtime, get_runtime
from app.db.session import SessionLocal, engine
from app.main import app
from app.notifications.email import DeliveryResult, InMemoryEmailProvider
from tests.conftest import MEMBER_PASSWORD, admin_sign_in, sign_in, sign_up
from tests.test_entry_points import _run, own_database  # noqa: F401 - the fixture is used below

MEMBER = "aditya.demo@demo.veye.test"


def _link(text: str, path: str) -> str:
    return re.search(rf"{path}\?token=([A-Za-z0-9_\-]+)", text).group(1)


class WatchingProvider(InMemoryEmailProvider):
    """Delivers like the test double, and notes how many pooled connections
    were checked out at the moment each message was handed over."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.connections_held: list[int] = []
        self.on_send = None

    def send(self, message):
        self.connections_held.append(engine.pool.checkedout())
        if self.on_send is not None:
            self.on_send(message)
        return super().send(message)


@pytest.fixture
def watching() -> WatchingProvider:
    provider = WatchingProvider()
    configure_runtime(email=provider)
    return provider


# ---- 1. argon2 memory ----------------------------------------------------------------

def test_password_hashing_runs_only_so_many_at_once(monkeypatch):
    from app.auth import password

    running = peak = 0
    lock = threading.Lock()

    class SlowHasher:
        def _work(self):
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
            time.sleep(0.05)
            with lock:
                running -= 1

        def hash(self, value):
            self._work()
            return "hash"

        def verify(self, stored, value):
            self._work()
            return True

    monkeypatch.setattr(password, "_hasher", SlowHasher())
    threads = [threading.Thread(target=(lambda: password.hash_password("x")) if i % 2 else
                                (lambda: password.verify_password("hash", "x"))) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 1 <= peak <= password.CONCURRENT_HASHES


# ---- 2. no transaction while a mail server answers -------------------------------------

def test_dispatch_holds_no_transaction_while_the_provider_is_asked():
    from app.notifications.service import SENT, NotificationService

    seen = []

    class Provider(InMemoryEmailProvider):
        def send(self, message):
            seen.append(db.in_transaction())
            return super().send(message)

    with SessionLocal() as db:
        service = NotificationService(db, Provider())
        outbox = service.queue("password_changed", to_email="someone@demo.veye.test", subject="s", text="t")
        db.commit()
        result = service.dispatch(outbox.id)
        assert result.status == SENT
    assert seen == [False]


def test_sign_up_emails_after_its_commit_holding_no_connection(client, watching):
    def account_is_already_committed(message):
        from app.auth.models import UserAccount

        with SessionLocal() as other:
            assert other.query(UserAccount).filter(UserAccount.email == MEMBER).one_or_none() is not None

    watching.on_send = account_is_already_committed
    response = sign_up(client)
    assert response.status_code == 201, response.text
    # The screen still says whether each message went.
    assert {d["kind"]: d["status"] for d in response.json()["deliveries"]} == {"email_verification": "sent",
                                                                               "welcome": "sent"}
    assert watching.connections_held == [0, 0], "a connection was held while the mail server answered"


def test_a_failed_sign_up_email_is_still_shown_as_not_sent(client):
    from app.notifications.email import NoEmailProvider

    configure_runtime(email=NoEmailProvider())
    response = sign_up(client)
    assert response.status_code == 201
    assert {d["status"] for d in response.json()["deliveries"]} == {"retry"}


def test_forgot_password_answers_the_same_and_sends_after_the_answer(client, watching):
    assert sign_up(client).status_code == 201
    sent_before = len(watching.sent)
    known = client.post("/api/v1/auth/forgot-password", json={"email": MEMBER})
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "nobody.here@demo.veye.test"})
    assert known.status_code == unknown.status_code == 202
    # Nothing about the delivery, for either: the answer is the same answer.
    assert known.json() == unknown.json()
    assert known.json()["delivery"] is None
    # The link still went (after the answer), with nothing held open.
    assert len(watching.sent) == sent_before + 1
    assert watching.sent[-1].subject == "Reset your Veye password"
    assert watching.connections_held[-1] == 0


def test_a_console_reply_is_committed_before_it_is_sent(member_client, admin_client):
    from app.requests.models import MemberRequestReply

    asked = member_client.post("/api/v1/members/me/requests",
                               json={"kind": "contact_us", "subject": "Question", "message": "Is my history kept?"})
    request_id = asked.json()["id"]
    provider = WatchingProvider()
    states = []

    def reply_row_is_there(message):
        with SessionLocal() as other:
            states.append([r.delivery_status for r in other.query(MemberRequestReply).all()])

    provider.on_send = reply_row_is_there
    configure_runtime(email=provider)
    answered = admin_client.post(f"/api/v1/admin/requests/{request_id}/reply", json={"body": "Yes, every result."})
    assert answered.status_code == 200, answered.text
    # Written first as not yet sent, and corrected once the server answered.
    assert states == [["failed"]]
    assert provider.connections_held == [0]
    assert answered.json()["replies"][0]["delivery_status"] == "sent"
    assert answered.json()["replies"][0]["delivery_detail"] is None


# ---- 3. the scheduled delivery has a budget ----------------------------------------------

def _queue_many(n: int) -> None:
    from app.notifications.service import NotificationService

    with SessionLocal() as db:
        service = NotificationService(db, InMemoryEmailProvider())
        for i in range(n):
            service.queue("request_received", to_email=f"r{i}@demo.veye.test", subject="s", text="t")
        db.commit()


class Refusing:
    name = "refusing"

    def __init__(self) -> None:
        self.asked = 0

    def send(self, message):
        self.asked += 1
        return DeliveryResult(accepted=False, provider=self.name, error="relay down")


def test_delivery_stops_after_consecutive_transport_failures(client):
    from app.notifications.service import NotificationService

    _queue_many(10)
    provider = Refusing()
    with SessionLocal() as db:
        counts = NotificationService(db, provider).dispatch_due(max_consecutive_failures=3)
    assert provider.asked == 3
    assert counts["failed"] == 3 and counts["stopped"] == "transport failing"


def test_delivery_stops_starting_sends_when_its_time_is_up(client):
    from app.notifications.service import NotificationService

    _queue_many(10)
    ticks = count()
    provider = InMemoryEmailProvider()
    with SessionLocal() as db:
        counts = NotificationService(db, provider).dispatch_due(budget_seconds=4, clock=lambda: float(next(ticks)))
    # The clock reads 0 at the start, then 1, 2, 3 before three sends; 4 stops it.
    assert len(provider.sent) == 3
    assert counts["sent"] == 3 and counts["stopped"] == "time budget"


def test_recovering_abandoned_sends_is_limited_too(client):
    from app.notifications.models import NotificationOutbox
    from app.notifications.service import RETRY, SENDING, NotificationService

    _queue_many(5)
    long_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    with SessionLocal() as db:
        db.query(NotificationOutbox).update({"status": SENDING, "next_attempt_at": long_ago})
        db.commit()
        counts = NotificationService(db, InMemoryEmailProvider()).dispatch_due(limit=2)
        assert counts["stale"] == 2
        statuses = sorted(r.status for r in db.query(NotificationOutbox).all())
    assert statuses.count(SENDING) == 3 and RETRY not in statuses


# ---- 4. sign-in throttle -----------------------------------------------------------------

def test_an_attempt_is_counted_before_its_password_is_checked(member_client, monkeypatch):
    """A burst sent at once must not all be checked: while one attempt is
    being verified, it already counts against the next."""
    from app.auth import service as auth_service
    from app.auth.throttle import SignInAttempt, SignInThrottle

    settings = get_runtime().settings
    with SessionLocal() as db:
        for _ in range(settings.sign_in_max_failures - 1):
            db.add(SignInAttempt(email=MEMBER, client_ip="testclient", portal="member", succeeded=False))
        db.commit()

    seen = []
    real = auth_service.verify_password

    def verify_while_watching(stored, password):
        with SessionLocal() as other:
            seen.append(SignInThrottle(other, settings).locked(MEMBER, "testclient"))
        return real(stored, password)

    monkeypatch.setattr(auth_service, "verify_password", verify_while_watching)
    fresh = TestClient(app)
    assert sign_in(fresh, MEMBER, "a wrong password").status_code == 401
    assert len(seen) == 1 and seen[0] is not None and seen[0].scope == "identity"


def test_a_locked_attempt_is_not_kept_and_says_the_same_for_anybody(member_client):
    from app.auth.throttle import SignInAttempt

    settings = get_runtime().settings
    with SessionLocal() as db:
        for email in (MEMBER, "nobody.at.all@demo.veye.test"):
            for _ in range(settings.sign_in_max_failures):
                db.add(SignInAttempt(email=email, client_ip="testclient", portal="member", succeeded=False))
        db.commit()
        before = db.query(SignInAttempt).count()
    fresh = TestClient(app)
    real = sign_in(fresh, MEMBER, MEMBER_PASSWORD)
    made_up = sign_in(fresh, "nobody.at.all@demo.veye.test", MEMBER_PASSWORD)
    assert real.status_code == made_up.status_code == 429
    assert real.json() == made_up.json()
    with SessionLocal() as db:
        assert db.query(SignInAttempt).count() == before


def test_a_correct_password_clears_only_its_own_addresses_failures(member_client):
    from app.auth.throttle import SignInAttempt

    with SessionLocal() as db:
        for ip in ("testclient", "203.0.113.9"):
            for _ in range(3):
                db.add(SignInAttempt(email=MEMBER, client_ip=ip, portal="member", succeeded=False))
        db.commit()
    assert sign_in(TestClient(app), MEMBER, MEMBER_PASSWORD).status_code == 200
    with SessionLocal() as db:
        failures = db.query(SignInAttempt).filter(SignInAttempt.email == MEMBER, SignInAttempt.succeeded.is_(False))
        assert sorted(r.client_ip for r in failures) == ["203.0.113.9"] * 3
        assert db.query(SignInAttempt).filter(SignInAttempt.succeeded.is_(True)).count() >= 1


# ---- 5. reset links ------------------------------------------------------------------------

def _reset_link(client, mailbox) -> str:
    assert client.post("/api/v1/auth/forgot-password", json={"email": MEMBER}).status_code == 202
    return _link(mailbox.sent[-1].text, "reset-password")


def test_only_the_newest_reset_link_works(client, mailbox):
    assert sign_up(client).status_code == 201
    first = _reset_link(client, mailbox)
    second = _reset_link(client, mailbox)
    old = client.post("/api/v1/auth/reset-password", json={"token": first, "password": "a-brand-new-pass-1"})
    assert old.status_code == 400
    new = client.post("/api/v1/auth/reset-password", json={"token": second, "password": "a-brand-new-pass-1"})
    assert new.status_code == 200, new.text


def test_changing_the_password_spends_an_outstanding_reset_link(member_client, mailbox):
    link = _reset_link(member_client, mailbox)
    changed = member_client.post("/api/v1/members/me/password",
                                 json={"current_password": MEMBER_PASSWORD, "new_password": "another-good-pass-2"})
    assert changed.status_code == 200, changed.text
    used = member_client.post("/api/v1/auth/reset-password", json={"token": link, "password": "attacker-pass-333"})
    assert used.status_code == 400


def test_a_completed_email_change_spends_a_reset_link_sent_to_the_old_mailbox(member_client, mailbox):
    link = _reset_link(member_client, mailbox)
    asked = member_client.post("/api/v1/members/me/email",
                               json={"new_email": "aditya.new@demo.veye.test", "password": MEMBER_PASSWORD})
    assert asked.status_code == 202, asked.text
    assert asked.json()["status"] == "sent"
    confirm = _link(mailbox.sent[-1].text, "confirm-email")
    assert member_client.post("/api/v1/auth/confirm-email-change", json={"token": confirm}).status_code == 200
    used = member_client.post("/api/v1/auth/reset-password", json={"token": link, "password": "attacker-pass-333"})
    assert used.status_code == 400


def _statements_locking(table: str):
    locked: list[str] = []

    def watch(state):
        if state.is_select:
            sql = str(state.statement.compile(dialect=postgresql.dialect()))
            if "FOR UPDATE" in sql and table in sql:
                locked.append(sql)

    return locked, watch


def test_a_reset_link_is_spent_under_a_row_lock(client, mailbox):
    assert sign_up(client).status_code == 201
    link = _reset_link(client, mailbox)
    locked, watch = _statements_locking("auth_tokens")
    event.listen(Session, "do_orm_execute", watch)
    try:
        done = client.post("/api/v1/auth/reset-password", json={"token": link, "password": "a-brand-new-pass-1"})
    finally:
        event.remove(Session, "do_orm_execute", watch)
    assert done.status_code == 200
    assert locked, "the token was read without FOR UPDATE"


# ---- 6. the last administrator ---------------------------------------------------------------

def test_the_last_administrator_guard_locks_before_it_counts(admin_client):
    from app.seed.users import ADMIN_TWO, ensure_admin

    ensure_admin(account=ADMIN_TWO)
    listing = admin_client.get("/api/v1/admin/administrators").json()["rows"]
    other = next(r for r in listing if r["email"] == ADMIN_TWO.email)
    locked, watch = _statements_locking("user_accounts")
    event.listen(Session, "do_orm_execute", watch)
    try:
        off = admin_client.post(f"/api/v1/admin/administrators/{other['user_id']}/deactivate")
    finally:
        event.remove(Session, "do_orm_execute", watch)
    assert off.status_code == 200, off.text
    assert locked, "the active administrators were counted without a lock"


def _job_env(own_database, **extra) -> dict:
    return {**own_database, "VEYE_EMAIL_PROVIDER": "memory", **extra}


def test_the_first_administrator_is_provisioned_by_invitation_from_the_command_line(own_database):  # noqa: F811
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.auth.models import AuthToken, UserAccount
    from app.notifications.models import NotificationOutbox

    env = _job_env(own_database, VEYE_NEW_ADMINISTRATOR_EMAIL="First.Admin@demo.veye.test",
                   VEYE_NEW_ADMINISTRATOR_FIRST_NAME="First", VEYE_NEW_ADMINISTRATOR_LAST_NAME="Admin")
    dry = _run(["-m", "app.jobs", "run", "create-administrator", "--dry-run"], env)
    assert dry.returncode == 0, dry.stderr[-1500:] + dry.stdout
    result = _run(["-m", "app.jobs", "run", "create-administrator"], env)
    assert result.returncode == 0, result.stderr[-1500:] + result.stdout
    assert "create-administrator: ok" in result.stdout and "'delivery': 'sent'" in result.stdout
    assert "token" not in result.stdout.lower() and "password" not in result.stdout.lower()

    other = create_engine(own_database["VEYE_DATABASE_URL"])
    try:
        with sessionmaker(bind=other)() as db:
            user = db.query(UserAccount).filter(UserAccount.email == "first.admin@demo.veye.test").one()
            # Nothing granted until the link is used; the link is the ordinary one.
            assert user.admin_access is False and user.invited_at is not None and user.invited_by_user_id is None
            assert db.query(AuthToken).filter(AuthToken.user_id == user.id, AuthToken.purpose == "admin_invite").count() == 1
            assert db.query(NotificationOutbox).filter(NotificationOutbox.status == "sent").count() == 1
    finally:
        other.dispose()


def test_the_command_line_will_not_make_a_member_an_administrator(own_database):  # noqa: F811
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.auth.models import UserAccount
    from app.members.models import Member

    other = create_engine(own_database["VEYE_DATABASE_URL"])
    try:
        with sessionmaker(bind=other)() as db:
            member = Member(email="member.only@demo.veye.test", display_name="Member Only")
            db.add(member)
            db.flush()
            db.add(UserAccount(email="member.only@demo.veye.test", password_hash="x", role="member",
                               first_name="Member", last_name="Only", member_id=member.id))
            db.commit()
        env = _job_env(own_database, VEYE_NEW_ADMINISTRATOR_EMAIL="member.only@demo.veye.test",
                       VEYE_NEW_ADMINISTRATOR_FIRST_NAME="Member")
        result = _run(["-m", "app.jobs", "run", "create-administrator"], env)
        assert result.returncode == 1 and "belongs to a member account" in result.stdout, result.stdout
        with sessionmaker(bind=other)() as db:
            assert db.query(UserAccount).filter(UserAccount.email == "member.only@demo.veye.test").one().invited_at is None
        missing = _run(["-m", "app.jobs", "run", "create-administrator"], _job_env(own_database))
        assert missing.returncode == 1 and "VEYE_NEW_ADMINISTRATOR_EMAIL" in missing.stdout
    finally:
        other.dispose()


# ---- 7. two sign-ups at once ------------------------------------------------------------------

def test_the_loser_of_a_simultaneous_sign_up_gets_the_ordinary_409(client, monkeypatch):
    from app.auth.models import UserAccount
    from app.auth.service import AuthService

    assert sign_up(client).status_code == 201
    # The second request read "no such account" before the first committed.
    monkeypatch.setattr(AuthService, "find_by_email", lambda self, email: None)
    loser = TestClient(app, raise_server_exceptions=False)
    second = sign_up(loser)
    assert second.status_code == 409, second.text
    assert second.json()["detail"] == "An account with this email address already exists. Try signing in instead."
    with SessionLocal() as db:
        assert db.query(UserAccount).count() == 1


# ---- 10. a daily cap on email ----------------------------------------------------------------------

def test_over_the_daily_cap_mail_waits_as_retry_and_is_never_called_sent(client, caplog):
    from app.notifications import service as notifications
    from app.notifications.models import NotificationOutbox
    from app.notifications.service import RETRY, SENT, NotificationService

    _queue_many(4)
    provider = InMemoryEmailProvider()
    notifications._cap_logged_at = None
    with SessionLocal() as db, caplog.at_level("ERROR", logger="veye.notifications"):
        counts = NotificationService(db, provider, daily_cap=2).dispatch_due()
        rows = db.query(NotificationOutbox).all()
        held = [r for r in rows if r.status == RETRY]
        assert len(provider.sent) == 2 and counts["sent"] == 2
        assert len(held) == 2 and all(r.attempts == 0 and r.sent_at is None for r in held)
        assert all(r.next_attempt_at is not None and "daily email cap" in r.last_error for r in held)
        assert sum(1 for r in rows if r.status == SENT) == 2
    errors = [r for r in caplog.records if r.levelname == "ERROR" and "cap" in r.getMessage()]
    assert len(errors) == 1, "one line an hour, not one per message"


def test_the_crisis_and_password_notices_are_never_held_by_the_cap(client):
    from app.notifications.service import SENT, NotificationService

    provider = InMemoryEmailProvider()
    with SessionLocal() as db:
        service = NotificationService(db, provider, daily_cap=1)
        first = service.queue("welcome", to_email="a@demo.veye.test", subject="s", text="t")
        crisis = service.queue("companion_escalation", to_email="b@demo.veye.test", subject="s", text="t")
        changed = service.queue("password_changed", to_email="c@demo.veye.test", subject="s", text="t")
        other = service.queue("request_received", to_email="d@demo.veye.test", subject="s", text="t")
        db.commit()
        assert service.dispatch(first.id).status == SENT
        assert service.dispatch(crisis.id).status == SENT
        assert service.dispatch(changed.id).status == SENT
        assert service.dispatch(other.id).status == "retry"


def test_the_daily_cap_is_a_setting_and_zero_switches_it_off(client):
    from app.core.config import Settings
    from app.notifications.service import NotificationService

    assert Settings().email_daily_cap == 1500
    assert Settings(email_daily_cap=0).email_daily_cap == 0
    _queue_many(3)
    provider = InMemoryEmailProvider()
    with SessionLocal() as db:
        NotificationService(db, provider, daily_cap=0).dispatch_due()
    assert len(provider.sent) == 3


# ---- the verified-member dependency ------------------------------------------------------------------

def test_require_verified_member_refuses_until_the_address_is_proven(member_client):
    from fastapi import Depends

    from app.auth.principal import CurrentPrincipal, require_verified_member
    from tests.conftest import verify_member_email

    @app.get("/api/v1/_test/verified-only")
    def verified_only(principal: CurrentPrincipal = Depends(require_verified_member)) -> dict:
        return {"ok": True}

    try:
        refused = member_client.get("/api/v1/_test/verified-only")
        assert refused.status_code == 403 and "Verify your email address" in refused.json()["detail"]
        verify_member_email(member_client)
        assert member_client.get("/api/v1/_test/verified-only").status_code == 200
        assert TestClient(app).get("/api/v1/_test/verified-only").status_code == 401
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/api/v1/_test/verified-only"]


# ---- 8. a cap per mailbox ----------------------------------------------------------------------

def _addresses(monkeypatch, module) -> None:
    numbers = count(1)
    monkeypatch.setattr(module, "client_address", lambda request: f"198.51.100.{next(numbers)}")


def test_one_account_is_sent_only_so_many_reset_links_whoever_asks(client, mailbox, monkeypatch):
    from app.auth import routes
    from app.core.rate_limit import LIMITS

    assert sign_up(client).status_code == 201
    _addresses(monkeypatch, routes)
    allowed = LIMITS["forgot_password"].per_subject
    before = len(mailbox.sent)
    answers = [client.post("/api/v1/auth/forgot-password", json={"email": MEMBER}) for _ in range(allowed + 3)]
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "nobody.here@demo.veye.test"})
    assert {a.status_code for a in answers} == {202}
    assert {str(a.json()) for a in answers} == {str(unknown.json())}
    assert len(mailbox.sent) - before == allowed


def test_one_address_is_sent_only_so_many_saved_result_confirmations(admin_client, client, monkeypatch):
    from app.core.rate_limit import LIMITS
    from app.prospects import routes
    from tests.test_prospects import capture, publish

    assert publish(admin_client, "days", 30).status_code == 200
    _addresses(monkeypatch, routes)
    allowed = LIMITS["prospect_capture"].per_subject
    statuses = [capture(client, email="flooded@demo.veye.test").status_code for _ in range(allowed + 1)]
    assert statuses[:allowed] == [201] * allowed
    assert statuses[-1] == 429
    # Another mailbox is unaffected.
    assert capture(client, email="someone.else@demo.veye.test").status_code == 201
