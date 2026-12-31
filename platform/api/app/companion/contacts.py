"""The telephone numbers and addresses Sprout may give, and no others.

A model asked for a helpline wrote one from memory, the privacy filter took it
for the member's own, and somebody in crisis read "call your phone number"
(tester, 31 Dec 2026). A number from memory is worse than none, so the model is
given these, checked at the source, and told to give nothing else; the filters
let exactly these through, and any other is still taken out.

A line is added, or kept, only when it has been read at its own source (or the
government's), with the day it was read. Nobody has dialled them."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Helpline:
    country: str
    name: str
    number: str
    how: str
    source: str


# Each read on 31 Dec 2026.
HELPLINES: tuple[Helpline, ...] = (
    Helpline("India", "Tele MANAS", "14416", "free call, day and night, in many Indian languages", "static.pib.gov.in, February 2026; nimhans.ac.in"),
    Helpline("the United States", "988 Suicide & Crisis Lifeline", "988", "free call or text, day and night; press 2 for Spanish", "988lifeline.org/get-help"),
    Helpline("the United Kingdom and Ireland", "Samaritans", "116 123", "free call, day and night", "samaritans.org"),
    Helpline("Canada", "Suicide Crisis Helpline", "988", "call or text, day and night, in English and French", "988.ca"),
    Helpline("Australia", "Lifeline", "13 11 14", "call, day and night", "lifeline.org.au/131114"),
)

RULE = ("- A telephone number or an email address may only come from CONTACTS, exactly as it is written there. Asked for a helpline, give the one for their country with its number, and say it is there for them; if you do not know the country, ask, or give the ones listed. "
        "If CONTACTS has none for them, say that you have no number you are sure of, and that a doctor or their local emergency services can tell them; never one from memory. Asked how to reach Veye, give the address there and Contact Us on the dashboard. "
        "Do not bring any of them up when nobody asked.")

# A prompt that was given none of them.
NONE_RULE = "- Never give a telephone number or an email address."


def digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def addresses(db: Session) -> tuple[str, str]:
    """Where a person writes to Veye, as Settings -> Product settings has it."""
    from app.product_settings.routes import read_support

    support = read_support(db)
    return support.support_email.strip().lower(), support.support_phone.strip()


def lines(email: str, phone: str) -> list[str]:
    veye = f"- Veye: {email}{f', or {phone}' if phone else ''}, or Contact Us on the dashboard. A person reads it, not at once."
    return [veye, *(f"- A helpline for somebody in distress, in {one.country}: {one.name}, {one.number} ({one.how})." for one in HELPLINES)]


def may_be_said(email: str, phone: str) -> frozenset[str]:
    """What the filters leave alone: addresses in small letters, numbers as digits."""
    return frozenset(filter(None, (email, digits(phone), *(digits(one.number) for one in HELPLINES))))
