"""Questions the server itself wrote, for checking retrieval and for the
Sprout Preview.

An administrator's own test words are treated as a member's, because nobody
can tell that they are not: an outside provider that has not been cleared for
member data refuses them. These are known to be nobody's words, so the search
can be checked end to end on any provider without that question arising."""

from __future__ import annotations

SAMPLE_QUESTIONS: dict[str, str] = {
    "health_number": "What does the Health Number scale mean?",
    "getting_started": "Where should I start with Veye?",
    "meals": "How do I set up my meals?",
    "food_choices": "What are the four Food Choices portals?",
    "protein": "Why do I need protein at every meal?",
    "sprout": "What can Sprout do for me?",
    # One that no approved source answers: finding nothing is the right result.
    "not_covered": "What is the capital of Mongolia?",
}
