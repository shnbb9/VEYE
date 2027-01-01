"""How near a passage has to be before it may be put in front of Sprout.

Retrieval used to hand over the nearest few passages however far away they
were: a question no approved document covers was answered beside four that had
nothing to do with it. A floor stops that, and a floor is only meaningful for
the index it was measured on. The scores of two embedding models are not on one
scale, so there is no universal number here, and an index nobody has measured
has none: its passages are ranked and not refused, and the console says so.

Each figure below comes from `python -m tests.calibrate_retrieval`, which asks
the questions in tests/retrieval_questions.py of the demonstration knowledge
and prints how the right passages and the wrong ones score. To measure
another index, configure its provider (synthetic documents only) and run it
again; VEYE_RETRIEVAL_MIN_SCORE applies a figure without a release.

A near passage is near in wording. It is not proof that anything is true.
"""

from __future__ import annotations

import re

# index: the lowest score a passage may have and still be used.
MEASURED: dict[str, float] = {
    # 25 Dec 2026: keeps the answering passage for 33 of 33 questions, and
    # leaves out everything for 13 of 20 that have no answer. It matches words
    # and not meaning, so the rest share a word; most of those are off topic
    # and never get as far as a search. 31 Dec 2026, with the guide on planning
    # a day: 0.17 let one more through; this keeps every answer and does not.
    "veye-hashing-256": 0.18,
    # 28 Dec 2026, on Vertex AI as the staging service itself: finds the
    # answering passage for 45 of 45 questions, twelve of them as people type
    # ("im new here what now"), and first for 39. This keeps all 45 and leaves
    # out everything for 18 of 27 that have no answer; 0.72 would lose one.
    "gemini-embedding-001@256/vertex": 0.70,
}

# Two passages this alike say the same thing twice (share of their words in common).
SAME_WORDS = 0.85

_WORDS = re.compile(r"[a-z0-9]+")


def floor_for(index: str) -> float | None:
    """The floor for this index, or None if nobody has measured one."""
    from app.core.config import settings

    return settings.retrieval_min_score if settings.retrieval_min_score is not None else MEASURED.get(index)


def says_the_same(one: str, other: str) -> bool:
    a, b = set(_WORDS.findall(one.lower())), set(_WORDS.findall(other.lower()))
    return bool(a and b) and len(a & b) / len(a | b) >= SAME_WORDS
