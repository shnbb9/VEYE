"""How a picture is answered: cached for a day when its address names it.

Every screen asks for a picture with `?v=<photo version>`, and the version is
derived from the object key and the time it was saved (`photo_version`,
`meal_photo_version`), so a new upload, a new crop or a removal gives a new
address. An answer to the address with the CURRENT version can therefore be
kept by the browser for a day and never asked about again (owner, 24 Dec
2026). Anything else (no `v`, an old `v`) is answered as before, to be checked
every time: those bytes are not the ones that address will always mean.

`private`: the browser's own cache only, never a shared one. A cached copy
stays readable in that browser after sign-out for at most the day.
"""

from __future__ import annotations

from typing import Callable

from fastapi import Request, Response

IMMUTABLE = "private, max-age=86400, immutable"
REVALIDATE = "private, max-age=0, must-revalidate"


def _matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    tags = {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}
    return etag in tags or "*" in tags


def photo_response(request: Request, version: str | None, size: str, load: Callable[[], tuple[bytes, str]]) -> Response:
    """`load` reads the bytes (and raises for a missing picture); it is not
    called when the browser already holds this exact picture."""
    pinned = bool(version) and request.query_params.get("v") == version
    if not pinned:
        data, content_type = load()
        return Response(content=data, media_type=content_type,
                        headers={"Cache-Control": REVALIDATE, "X-Content-Type-Options": "nosniff"})
    etag = f'"{version}-{size}"'
    headers = {"Cache-Control": IMMUTABLE, "ETag": etag, "X-Content-Type-Options": "nosniff"}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    data, content_type = load()
    return Response(content=data, media_type=content_type, headers=headers)
