"""Asking Cloudflare Turnstile whether a token came from a person.

**What is sent.** Two things: our own secret key, and the token the visitor's
page was given. Not the visitor's address (`remoteip` is optional and the answer
does not need it), not what they typed, not which form it was. Cloudflare sees
the visitor's address all the same, because their browser loads the check from
Cloudflare; that only happens while the check is on, on the pages that have it.

**When Cloudflare does not answer** the verdict is SILENT, and the caller lets
the visitor through (guard.py says why).
"""

from __future__ import annotations

import enum
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Protocol

from app.core.config import Settings, reveal

log = logging.getLogger("veye.human_check")

ASK = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
# How long a visitor waits for somebody else's service. It normally answers in
# a fraction of a second.
SECONDS = 3.0
# Cloudflare's published keys for trying things out: they let everybody in, or
# nobody. A real key starts 0x.
TEST_KEYS = ("1x0000", "2x0000", "3x0000")


class Verdict(enum.Enum):
    PERSON = "person"
    REFUSED = "refused"      # Cloudflare answered, and it was not yes
    SILENT = "silent"        # no answer that says anything about the visitor


class HumanVerifier(Protocol):
    def ask(self, token: str) -> Verdict: ...


class TurnstileVerifier:
    def __init__(self, secret: str, *, seconds: float = SECONDS) -> None:
        self._secret = secret
        self._seconds = seconds

    def __repr__(self) -> str:
        return "TurnstileVerifier(secret=**********)"

    def ask(self, token: str) -> Verdict:
        body = urllib.parse.urlencode({"secret": self._secret, "response": token}).encode()
        request = urllib.request.Request(ASK, data=body, method="POST")  # a fixed https address  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=self._seconds) as response:  # noqa: S310  # nosec B310
                raw = response.read(20_000)
        except urllib.error.HTTPError as exc:
            if exc.code >= 500 or exc.code == 429:
                return self._silent(f"HTTP {exc.code}")
            raw = exc.read(20_000)     # a refusal of the request is an answer: a made-up token must not open the door
        except Exception as exc:       # refused, unresolved, too slow, cut off
            return self._silent(type(exc).__name__)
        return self._read(raw)

    def _read(self, raw: bytes) -> Verdict:
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            return Verdict.REFUSED
        if answer.get("success") is True:
            return Verdict.PERSON
        codes = answer.get("error-codes")
        codes = [str(code) for code in codes] if isinstance(codes, list) else []
        if "invalid-input-secret" in codes or "missing-input-secret" in codes:
            # Our mistake, not the visitor's, and one that would refuse
            # everybody. Said as an error every time it happens.
            log.error("the are-you-human check is not working: Cloudflare does not accept VEYE_TURNSTILE_SECRET_KEY; "
                      "visitors are let through under the rate limits")
            return Verdict.SILENT
        if "internal-error" in codes:
            return self._silent("internal-error")
        return Verdict.REFUSED

    @staticmethod
    def _silent(why: str) -> Verdict:
        # Never the token, the secret or the visitor.
        log.warning("the are-you-human check had no answer from Cloudflare (%s); let through under the rate limits", why)
        return Verdict.SILENT


def build_human_verifier(config: Settings) -> HumanVerifier | None:
    """None is off: nothing is asked for and nothing is asked."""
    return TurnstileVerifier(reveal(config.turnstile_secret_key) or "") if config.human_check_on else None


def misconfigured(config: Settings) -> str | None:
    """What is wrong with the two keys, or None. With one missing the check is
    off, and whoever set the other believes it is on."""
    if bool(config.turnstile_site_key) != bool(config.turnstile_secret_key):
        missing = "VEYE_TURNSTILE_SECRET_KEY" if config.turnstile_site_key else "VEYE_TURNSTILE_SITE_KEY"
        return f"The are-you-human check needs both keys: {missing} is not set, so the check is off."
    if config.is_production and any((value or "").startswith(TEST_KEYS)
                                    for value in (config.turnstile_site_key, reveal(config.turnstile_secret_key))):
        return "The are-you-human check has one of Cloudflare's test keys, which do not check anybody."
    return None
