"""A ceiling on what one request may send, enforced before anything reads it.

Starlette reads a body (JSON into memory, a multipart form into memory and
spooled files) before a route's dependencies run, so before the session is
checked: without a ceiling, anybody could make an instance hold whatever they
cared to send. Each route's own check (a photo's `max_bytes`, a knowledge
document's `MOST_BYTES`) stays as the precise one; this is the outer bound.

A declared Content-Length over the ceiling is answered at once. A body sent
without one is counted as it arrives and refused the moment it passes. The
answer is fixed words, never anything the request contained, and it goes out
through the same CORS and security headers as every other answer.
"""

from __future__ import annotations

import re

from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

KB = 1024
MB = 1024 * KB

# The largest honest member form is a meal-plan day (40 meals with notes,
# about 53,000 characters): ~55 KB as ASCII, up to ~160 KB in a script that
# takes three bytes a character. The ceiling covers that with room to spare.
JSON_LIMIT = 256 * KB
# The console edits whole documents (consent templates, Help, supplement
# pages: up to 80 blocks of 4,000 characters), and only administrators can.
ADMIN_LIMIT = 2 * MB
# Multipart framing and the crop fields around a file.
MULTIPART_ALLOWANCE = 1 * MB

TOO_LARGE = "That is more than Veye accepts in one request."

_MEAL_PHOTO = re.compile(r"/api/v1/members/me/food-diary/[^/]+/photo")
_KNOWLEDGE_DOCUMENT = re.compile(r"/api/v1/admin/companion/knowledge-sources/[^/]+/document")
_PROFILE_PHOTO = ("/api/v1/members/me/photo", "/api/v1/admin/account/photo")


def _photo_words(max_bytes: int) -> str:
    # The same sentence the picture check itself gives (storage/images.py).
    return f"The photo is too large. Please use an image under {max_bytes // 1_000_000} MB."


def limit_for(method: str, path: str, config=None) -> tuple[int, str]:
    """The most this request may send, and what to say when it sends more."""
    if config is None:
        from app.core.config import settings as config
    if method == "POST" and path in _PROFILE_PHOTO:
        return config.profile_photo_max_bytes + MULTIPART_ALLOWANCE, _photo_words(config.profile_photo_max_bytes)
    if method == "PUT" and _MEAL_PHOTO.fullmatch(path):
        return config.meal_photo_max_bytes + MULTIPART_ALLOWANCE, _photo_words(config.meal_photo_max_bytes)
    if method == "POST" and _KNOWLEDGE_DOCUMENT.fullmatch(path):
        from app.knowledge.service import MOST_BYTES

        return MOST_BYTES + MULTIPART_ALLOWANCE, TOO_LARGE
    if path.startswith("/api/v1/admin/"):
        return ADMIN_LIMIT, TOO_LARGE
    return JSON_LIMIT, TOO_LARGE


class BodyTooLarge(HTTPException):
    """Raised from `receive`. An HTTPException because FastAPI re-raises those
    from body parsing (anything else becomes "error parsing the body")."""

    def __init__(self, words: str) -> None:
        super().__init__(status_code=413, detail=words)


def _declared_length(scope: Scope) -> int | None:
    values = [value for name, value in scope.get("headers", ()) if name == b"content-length"]
    if len(values) != 1 or not values[0].isdigit():
        return None     # absent or malformed: counted as it arrives instead
    return int(values[0])


def _has_session(scope: Scope) -> bool:
    """Whether the request carries either portal's session cookie. Presence
    only: who it belongs to is decided by the route, as always."""
    from app.core.config import settings

    names = (settings.member_session_cookie_name, settings.admin_session_cookie_name)
    for key, value in scope.get("headers", []):
        if key == b"cookie":
            text = value.decode("latin-1")
            if any(f"{name}=" in text for name in names):
                return True
    return False


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, limit_for=limit_for) -> None:
        self.app = app
        self.limit_for = limit_for

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit, words = self.limit_for(scope["method"], scope["path"])
        if limit > JSON_LIMIT and not _has_session(scope):
            # Uploads and console documents are for people signed in: a caller
            # with no session cookie at all is held to the ordinary limit, so
            # nobody can make the API hold megabytes per request before the
            # route refuses them (security review, 25 Dec 2026).
            limit, words = JSON_LIMIT, TOO_LARGE
        declared = _declared_length(scope)
        if declared is not None and declared > limit:
            await self._refuse(scope, receive, send, words)
            return

        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise BodyTooLarge(words)
            return message

        started = False

        async def watched(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted, watched)
        except BodyTooLarge as exc:
            # Normally answered by FastAPI's own handler; this is for a body
            # read anywhere else.
            if started:
                raise
            await self._refuse(scope, receive, send, str(exc.detail))

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, words: str) -> None:
        # The connection is closed: the rest of the body is never read.
        await JSONResponse(status_code=413, content={"detail": words}, headers={"Connection": "close"})(scope, receive, send)
