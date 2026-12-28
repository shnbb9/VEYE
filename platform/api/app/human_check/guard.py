"""The "are you human" check, as the public routes use it.

Two steps, because each belongs on its own side of the rate limiter:

    answer = answer_from(request, db, runtime)      # no answer: refused here
    limiter.enforce(..., subject="ip:...")          # the caller's own counter
    confirm_person(answer, db, runtime)             # Cloudflare is asked
    limiter.enforce(..., subject="addr:...")        # the typed address's counter

**A missing answer is refused before anything is counted.** It costs nothing to
refuse, and a page that failed to load the check does not use up a household's
allowance.

**The caller's counter is spent before Cloudflare is asked**, so nobody can make
the API hold a thread for Cloudflare more often than the limits allow.

**The counter of the address somebody typed is spent after**, or a script with
made-up tokens could use up a stranger's three recovery links an hour.

**Nothing here looks at the address typed**, so the answer is the same whether
or not an account exists.

**When Cloudflare does not answer the visitor is let through, and it is
logged.** The rate limits and the daily email cap hold without it, and a health
service does not lock people out over somebody else's outage. The page cannot
decide this for itself: one that could not load the check says so, and the API
then asks Cloudflare. If Cloudflare answers, there is no outage and the visitor
is asked to try again.

Signed-in members and administrators are not asked: they have already shown who
they are, and the limits still apply. Signing in is not included.
"""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.principal import PORTALS
from app.core.errors import CodedHTTPException
from app.core.rate_limit import RateLimiter
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.human_check.verifier import Verdict

HEADER = "X-Veye-Human-Check"
# What the page sends when Cloudflare's script or its check did not load.
NOT_LOADED = "not-loaded"
LONGEST = 2048     # Cloudflare's own limit for a token
CODE = "human_check"

MISSING = "We need to check that you are a person. Please reload the page and try again."
REFUSED = "We could not check that you are a person. Please try again."
DID_NOT_LOAD = ("The check that you are a person did not load. Please reload the page and try again. "
                "If it still does not work, turn off your ad blocker for this page or use another browser.")


def _refuse(words: str) -> CodedHTTPException:
    return CodedHTTPException(status.HTTP_403_FORBIDDEN, words, CODE)


def _signed_in(request: Request, db: Session, runtime: Runtime) -> bool:
    return any(runtime.auth_provider.authenticate(request, db, portal) is not None for portal in PORTALS)


def answer_from(request: Request, db: Session, runtime: Runtime) -> str | None:
    """The page's answer, or None when there is nothing to check: the check is
    off, or somebody is signed in. Refuses a request that has no answer."""
    if runtime.human is None or _signed_in(request, db, runtime):
        return None
    answer = request.headers.get(HEADER, "").strip()
    if not answer:
        raise _refuse(MISSING)
    if len(answer) > LONGEST:
        raise _refuse(REFUSED)
    return answer


def confirm_person(answer: str | None, db: Session, runtime: Runtime) -> None:
    """Refuses unless Cloudflare says a person, or says nothing at all."""
    if answer is None or runtime.human is None:
        return
    used = False
    if answer != NOT_LOADED:
        # Cloudflare refuses a token it has seen, but not always within the
        # first seconds, which is when a script would send it again. So VEYE
        # remembers too: a hash, never the token.
        limiter = RateLimiter(db, runtime.settings)
        subject = hashlib.sha256(answer.encode()).hexdigest()[:32]
        used = limiter.check("human_answer", subject=subject) is not None
        limiter.record("human_answer", subject=subject)
    # Saves what has been counted, and gives the connection back: none is held
    # while Cloudflare is asked.
    db.commit()
    if used:
        raise _refuse(REFUSED)
    if runtime.human.ask(answer) is Verdict.REFUSED:
        raise _refuse(DID_NOT_LOAD if answer == NOT_LOADED else REFUSED)


router = APIRouter(prefix="/api/v1/human-check", tags=["human-check"])


class HumanCheckOut(BaseModel):
    # Public by design: it is in the page of every site that uses Turnstile.
    site_key: str | None


@router.get("", response_model=HumanCheckOut)
def human_check(request: Request, db: Session = Depends(get_db),
                runtime: Runtime = Depends(get_runtime)) -> HumanCheckOut:
    """Whether this visitor's forms carry the check, asked at run time because
    one web image goes to every environment. Null: it is off, or they are
    signed in, and the page loads nothing."""
    asked = runtime.human is not None and not _signed_in(request, db, runtime)
    return HumanCheckOut(site_key=runtime.settings.turnstile_site_key if asked else None)
