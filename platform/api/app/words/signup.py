"""The small print under the Sign Up button.

One paragraph, said to everybody before they have an account. The words Veye
was built with are the approved prototype's, word for word (owner decision, 14
Nov 2026); the page keeps its own copy of them for when the API cannot be
reached, and `tests/test_editable_words.py` holds the two together.
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.policies.models import PlatformPolicyVersion
from app.policies.richtext import RichDoc, paragraphs, render_html, render_text
from app.policies.service import PolicyStore
from app.words.guards import Problem, only_what_is_so, outside_ai_problems, unapproved_terms

log = logging.getLogger("veye.words")

KEY = "signup_privacy_words"
BUILT_IN = ("We take your privacy very seriously. Your data is completely confidential and encrypted with bank-level security. We do not share "
            "your data with third parties and we do not send spam.")
LONGEST = 600


class SignupWords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc: RichDoc


class PublishedSignup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    built_in: Literal[True] | None = None
    words: SignupWords | None = None


def built_in_words() -> SignupWords:
    return SignupWords(doc=paragraphs(BUILT_IN))


def problems_with(words: SignupWords) -> dict[str, list[Problem]]:
    text = render_text(words.doc).strip()
    if not text:
        return {"doc": [Problem("This text is empty. People read it before they give Veye their details.")]}
    out = [Problem(f"This is {len(text)} characters long; keep it under {LONGEST}. It is small print under a button.")] if len(text) > LONGEST else []
    if "{{" in text:
        out.append(Problem("Take out the {{ }}: nothing is filled in here."))
    out += unapproved_terms(text) + outside_ai_problems(text, any_company=False)
    # Not "share": a lawyer may want this paragraph to name the companies that
    # run Veye's servers and email, and that is more honest, not less.
    out += only_what_is_so(text, r"\b(?:we|veye)\b[^.!?]*\bsells?\b", "Veye does not sell members\u2019 data, so the words must not say that it does.")
    if not re.search(r"\bprivacy\b|\bconfidential\b|\bprivate\b|\bdata\b|\binformation\b", text, re.IGNORECASE):
        out.append(Problem("This paragraph is about how Veye treats what people tell it. It has to say something about that."))
    return {"doc": out} if out else {}


def published(row: PlatformPolicyVersion | None) -> SignupWords | None:
    """The words to show instead of the built-in ones, if there are any."""
    if row is None:
        return None
    try:
        value = PublishedSignup.model_validate(row.value)
        if value.built_in or value.words is None:
            return None
        problems = problems_with(value.words)
    except Exception:
        log.exception("sign-up words: version %s cannot be read; the built-in words are used", row.version)
        return None
    if problems:
        log.error("sign-up words: version %s is not used, the built-in words are: %s", row.version, problems["doc"][0].why)
        return None
    return value.words


def current(db: Session) -> dict | None:
    row = PolicyStore(db).current(KEY)
    words = published(row)
    return None if words is None or row is None else {"version": row.version, "html": render_html(words.doc)}
