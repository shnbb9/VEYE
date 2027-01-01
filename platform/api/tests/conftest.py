import os
import shutil

# A parallel run (C:/PROJECTS/TOOLS/split-tests) gives each part its own file.
os.environ["VEYE_DATABASE_URL"] = os.environ.get("VEYE_TEST_DATABASE_URL") or "sqlite:///./test-veye.db"
os.environ["VEYE_ENVIRONMENT"] = "test"
os.environ["VEYE_EMAIL_PROVIDER"] = "memory"
os.environ["VEYE_LLM_PROVIDER"] = "mock"
# Whatever a developer has in their own .env: no test uses their credentials.
os.environ.update({"VEYE_EMBEDDING_PROVIDER": "hashing", "VEYE_EMBEDDING_DIMENSIONS": "256", "VEYE_GEMINI_BACKEND": "", "VEYE_GEMINI_API_KEY": "",
                   "VEYE_GEMINI_MEMBER_DATA_CLEARED": "false", "VEYE_GCP_PROJECT": "", "VEYE_GROQ_API_KEY": "",
                   "VEYE_TURNSTILE_SITE_KEY": "", "VEYE_TURNSTILE_SECRET_KEY": "",
                   "VEYE_RETRIEVAL_MIN_SCORE": "", "VEYE_QA_SYNTHETIC_FIXTURES": "false",
                   "NO_GCE_CHECK": "true"})     # nor looks for a machine of Google's to be on
# A parallel part also gets its own object folders (VEYE_TEST_PART).
_PART = os.environ.get("VEYE_TEST_PART", "")
KNOWLEDGE_ROOT = f"./var/test-knowledge-objects{_PART}"
MEDIA_ROOT = f"./var/test-media-objects{_PART}"
os.environ["VEYE_KNOWLEDGE_OBJECT_ROOT"] = KNOWLEDGE_ROOT
# Member photos and the erasure ledger: their own root, emptied after every
# test, instead of the development media folder.
os.environ["VEYE_MEDIA_OBJECT_ROOT"] = MEDIA_ROOT
os.environ["VEYE_LANGFUSE_ENABLED"] = "false"
os.environ["VEYE_WEB_BASE_URL"] = "http://web.test"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from argon2 import PasswordHasher

from app.auth import password as passwords
from app.core.runtime import get_runtime, reset_runtime
from app.db.base import Base
from app.db.session import engine
from app.main import app

# ---- the test client behaves like the browser client -------------------------
# lib/api.ts adds the CSRF token to every state-changing call automatically, so
# a TestClient that did not would be testing a client nobody ships. Patching
# the class covers the suite's many direct TestClient(app) constructions; a
# test that wants to prove enforcement passes its own X-Veye-Csrf header and
# this leaves it alone (see test_csrf_and_headers.py).
from app.auth.csrf import CSRF_COOKIE, CSRF_HEADER, SAFE_METHODS  # noqa: E402

_request_without_csrf = TestClient.request


def _request_with_csrf(self, method, url, *args, headers=None, **kwargs):
    if str(method).upper() not in SAFE_METHODS:
        explicit = headers is not None and any(key.lower() == CSRF_HEADER for key in headers)
        token = self.cookies.get(CSRF_COOKIE)
        if token and not explicit:
            headers = {**(headers or {}), "X-Veye-Csrf": token}
    return _request_without_csrf(self, method, url, *args, headers=headers, **kwargs)


TestClient.request = _request_with_csrf

MEMBER_PASSWORD = "correct-horse-battery"


# A password is slow to hash on purpose, and nearly every test makes a member.
# The app's own strength is held by test_auth_flows.py.
# Kept on the module, because this file is imported under two names.
APP_HASHER = passwords.__dict__.setdefault("APP_HASHER", passwords._hasher)
passwords._hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)

if engine.dialect.name == "sqlite":
    # The file is thrown away: nothing waits for the disk to have it.
    @event.listens_for(engine, "connect")
    def _nothing_to_keep(connection, _):
        connection.execute("PRAGMA synchronous=OFF")
        connection.execute("PRAGMA journal_mode=MEMORY")


@pytest.fixture(scope="session")
def tables():
    Base.metadata.drop_all(bind=engine)      # what an interrupted run left
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def clean_database(tables):
    """The tables are made once and emptied for each test: making all of them
    again took a second or more, over a thousand times."""
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    reset_runtime()
    yield
    reset_runtime()
    shutil.rmtree(KNOWLEDGE_ROOT, ignore_errors=True)
    shutil.rmtree(MEDIA_ROOT, ignore_errors=True)


OUTSIDE = ("googleapis.com", "google.internal", "groq.com", "langfuse.com", "cloudflare.com")


@pytest.fixture(autouse=True)
def nothing_reaches_an_outside_service(monkeypatch):
    """A double that is forgotten becomes a real request, with whatever
    credentials this machine has. Stopped where a name is looked up, and said
    at the end even if the code under test swallowed it."""
    import socket

    asked: list[str] = []
    look_up = socket.getaddrinfo

    def guarded(host, *args, **kwargs):
        name = (host.decode() if isinstance(host, bytes) else str(host or "")).rstrip(".").lower()
        if name.endswith(OUTSIDE):
            asked.append(name)
            raise OSError(f"a test tried to reach {name}")
        return look_up(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)
    yield
    assert asked == [], "a test tried to reach an outside service"


@pytest.fixture
def estimates_on(monkeypatch):
    """The Food Diary's prototype macro estimate, switched on. It is off for
    members (owner, 22 Dec 2026); the rules stay tested for the day it returns."""
    from app.food import estimate

    monkeypatch.setattr(estimate, "ESTIMATES_ON", True)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def mailbox():
    """The in-memory EmailProvider the test runtime is built with."""
    return get_runtime().email


def sign_up_request(client: TestClient, *, email="aditya.demo@demo.veye.test", first_name="Aditya", last_name="Demo",
                    password=MEMBER_PASSWORD, **extra):
    """The sign-up request alone: 202 {"status": "verification_sent"} and
    nobody signed in, whatever the address."""
    payload = {"first_name": first_name, "last_name": last_name, "email": email, "password": password, **extra}
    return client.post("/api/v1/auth/sign-up", json=payload)


def sign_up(client: TestClient, *, email="aditya.demo@demo.veye.test", first_name="Aditya", last_name="Demo",
            password=MEMBER_PASSWORD, **extra):
    """A new member, the way a person becomes one since 24 Dec 2026: sign up,
    open the verification link that arrives, sign in on this client.

    Returns the sign-in response re-labelled 201, so the many tests written
    when sign-up itself signed people in still read `.json()["account"]`.
    When no verification link arrives (the address already had an account,
    email is switched off, the sign-up was refused) the sign-up's own
    response is returned unchanged."""
    import re

    from app.auth.service import normalise_email

    provider = get_runtime().email
    before = len(getattr(provider, "sent", []))
    response = sign_up_request(client, email=email, first_name=first_name, last_name=last_name,
                               password=password, **extra)
    if response.status_code != 202:
        return response
    to = normalise_email(email)
    fresh = [m for m in getattr(provider, "sent", [])[before:] if m.to == to and "verify-email?token=" in m.text]
    if not fresh:
        return response
    token = re.search(r"verify-email\?token=([A-Za-z0-9_\-]+)", fresh[-1].text).group(1)
    verified = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verified.status_code == 200, verified.text
    signed_in = sign_in(client, email, password, remember=extra.get("remember", True))
    if signed_in.status_code == 200:
        signed_in.status_code = 201
    return signed_in


def unverified_member(client: TestClient, *, email: str, password: str = MEMBER_PASSWORD, **extra) -> str:
    """A member account that has not proven its address, holding a member
    session on `client` — which only a session issued before 24 Dec 2026 can
    be now that sign-in needs a verified address. For the guards that still
    refuse such a session (sharing, Sprout, saved-result claims). The sign-up
    email's link is in the mailbox, so `verify_member_email` works on it.
    Returns the member id."""
    from app.auth.models import UserAccount
    from app.auth.principal import PORTAL_MEMBER
    from app.auth.service import normalise_email
    from app.db.session import SessionLocal

    response = sign_up_request(client, email=email, password=password, **extra)
    assert response.status_code == 202, response.text
    provider = get_runtime().auth_provider
    with SessionLocal() as db:
        user = db.query(UserAccount).filter(UserAccount.email == normalise_email(email)).one()
        issued = provider.issue(db, user, portal=PORTAL_MEMBER, remember=True)
        db.commit()
        member_id = str(user.member_id)
    client.cookies.set(provider.cookie_name(PORTAL_MEMBER), issued.cookie_value)
    return member_id


def sign_in(client: TestClient, email: str, password: str = MEMBER_PASSWORD, remember: bool = True):
    """MEMBER portal sign-in."""
    return client.post("/api/v1/auth/sign-in", json={"email": email, "password": password, "remember": remember})


def verify_member_email(client: TestClient) -> None:
    """Use the verification link the sign-up emailed, as the member would."""
    import re

    account = client.get("/api/v1/auth/me").json()["member"]
    if account is None or account["email_verified"]:
        return
    sent = [m for m in get_runtime().email.sent if m.to == account["email"] and "verify-email?token=" in m.text]
    assert sent, f"no verification email for {account['email']}"
    token = re.search(r"verify-email\?token=([A-Za-z0-9_\-]+)", sent[-1].text).group(1)
    verified = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verified.status_code == 200, verified.text


def decide_sharing(client: TestClient, decision: str = "grant", **extra):
    """Grant or decline Health Data Sharing the way the app does: a verified
    address, and the decision sent with the terms it was made against."""
    verify_member_email(client)
    terms = client.get("/api/v1/members/me/health-permission").json()["terms"]
    return client.post(f"/api/v1/members/me/health-permission/{decision}",
                       json={"terms_version": terms["version"], "terms_hash": terms["hash"], **extra})


def held_join_beta(email: str) -> str:
    """A Join Beta request from before 24 Dec 2026, when members could still
    send one. They can no longer, but the console keeps those it holds."""
    from app.auth.models import UserAccount
    from app.db import registry  # noqa: F401
    from app.db.session import SessionLocal
    from app.requests.models import KIND_BETA, SOURCE_MEMBER, STATUS_NEW, MemberRequest

    with SessionLocal() as db:
        user = db.query(UserAccount).filter(UserAccount.email == email).one()
        row = MemberRequest(kind=KIND_BETA, status=STATUS_NEW, source=SOURCE_MEMBER, member_id=user.member_id,
                            name=user.display_name, email=user.email, subject="Beta application", message="", page="/app")
        db.add(row)
        db.commit()
        return str(row.id)


def turn_on_sprout(client: TestClient):
    """Switch Sprout personalization on the way the app does: the member's
    other choice, with its own words and its own route."""
    verify_member_email(client)
    terms = client.get("/api/v1/members/me/sprout-permission").json()["terms"]
    return client.post("/api/v1/members/me/sprout-permission/grant",
                       json={"terms_version": terms["version"], "terms_hash": terms["hash"]})


def admin_sign_in(client: TestClient, email: str, password: str, remember: bool = True):
    """ADMIN portal sign-in."""
    return client.post("/api/v1/auth/admin/sign-in", json={"email": email, "password": password, "remember": remember})


def me(client: TestClient) -> dict:
    """Both portal sessions on this client: {"member": …|None, "admin": …|None}."""
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def member_client(client):
    response = sign_up(client)
    assert response.status_code == 201, response.text
    client.account = response.json()["account"]
    return client


@pytest.fixture
def admin_client():
    from app.seed.users import ensure_admin

    ensure_admin()
    with TestClient(app) as admin:
        response = admin_sign_in(admin, "cara.hogue@demo.veye.test", "CaraAdmin!2026-local")
        assert response.status_code == 200, response.text
        admin.account = response.json()["account"]
        yield admin
