"""Sign-in cookies carry the __Host- prefix wherever they are Secure (owner,
26 Dec 2026). A browser accepts a __Host- cookie only if it is Secure, has
Path=/ and no Domain, so no other host or subdomain can plant or read one.
Local http development keeps the plain names (a __Host- cookie without
Secure would simply be dropped)."""

from __future__ import annotations

import types

from fastapi import Response

from app.auth.dependencies import clear_session_cookie, set_session_cookie
from app.auth.provider import DevelopmentSessionAuthProvider, IssuedSession
from app.core.config import Settings


def _settings(secure: bool) -> Settings:
    return Settings(database_url="sqlite://", session_cookie_secure=secure)


def test_names_carry_the_prefix_only_where_the_cookies_are_secure():
    plain, secure = _settings(False), _settings(True)
    assert (plain.member_cookie, plain.admin_cookie) == ("veye_member_session", "veye_admin_session")
    assert (secure.member_cookie, secure.admin_cookie) == ("__Host-veye_member_session", "__Host-veye_admin_session")


def test_the_cookie_written_meets_every_host_prefix_condition():
    config = _settings(True)
    provider = DevelopmentSessionAuthProvider(cookie_names={"member": config.member_cookie, "admin": config.admin_cookie},
                                              session_hours=8, remember_days=30)
    runtime = types.SimpleNamespace(auth_provider=provider, settings=config)
    for portal in ("member", "admin"):
        issued = IssuedSession(session=types.SimpleNamespace(portal=portal, remember=True), cookie_value="v", max_age_seconds=60)
        response = Response()
        set_session_cookie(response, issued, runtime)
        header = response.headers["set-cookie"]
        assert header.startswith(f"__Host-veye_{portal}_session=v")
        lowered = header.lower()
        assert "; secure" in lowered and "; path=/" in lowered and "domain=" not in lowered and "httponly" in lowered

        cleared = Response()
        clear_session_cookie(cleared, runtime, portal)
        assert cleared.headers["set-cookie"].startswith(f"__Host-veye_{portal}_session=")


def test_production_is_secure_and_prefixed_whatever_the_env_file_says(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "veye-production")
    config = _settings(False)
    assert config.session_cookie_secure is True
    assert config.member_cookie.startswith("__Host-") and config.admin_cookie.startswith("__Host-")
