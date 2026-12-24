"""An error a screen acts on, not only shows.

`{"detail": <words>, "code": <stable name>}`: `detail` stays the sentence a
person reads, exactly as every other error carries it, and `code` is what the
web checks (never the wording, which may be edited).
"""

from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


class CodedHTTPException(HTTPException):
    def __init__(self, status_code: int, detail: str, code: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code


async def coded_http_exception_handler(_: Request, exc: CodedHTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, "code": exc.code}, headers=exc.headers)
