"""Companion policy gate.

Deterministic and configurable: the topic and prohibition rules live in the
`companion_settings.policy` JSON that the admin Settings screen edits. No
model is involved in the decision. The default stance for anything not
explicitly allowed is to not answer (off-topic fallback), and sensitive
categories hand the conversation to a person."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.companion import features, foods
from app.companion.distress import normalise

POLICY_VERSION = "1.0.0"

OUTCOME_ALLOW = "allow"
OUTCOME_PROHIBIT = "prohibit"
OUTCOME_ESCALATE = "escalate"
OUTCOME_OFF_TOPIC = "off_topic"
# A message about none of the listed topics is still answered, by the model, in
# conversation (owner, 26 Dec 2026: "it should always flow like a conversation"):
# with Veye's approved knowledge and the list of what Veye offers. Every rule
# above it (crisis, escalation, amounts) runs first.
OPEN_CONVERSATION = "conversation"
# Answered with kind, fixed words, and nobody is told.
OUTCOME_SUPPORT = "support"

MEMBER_DATA_SCOPES = (
    "health_number_summary",
    "body_composition_summary",
    "blood_marker_summary",
    "mood_summary",
    "food_pattern_summary",
    "health_assessment_summary",
    "simple_quiz_summary",
    # What they wrote and chose, and their earlier results (owner, 29 Dec 2026;
    # records.py): only under version 3 of the permission words.
    "result_history",
    "food_diary_entries",
    "mood_entries",
    "food_choices",
    "meal_plans",
    "meal_photos",
)


def default_policy() -> dict:
    """The approved admin-prototype topic list, expressed as rules."""
    return {
        "version": POLICY_VERSION,
        "topics": [
            {"key": "food", "label": "Food choices and meals", "allowed": True,
             "keywords": ["eat", "meal", "food", "snack", "lunch", "dinner", "breakfast", "recipe", "cook", "protein",
                          "carb", "carbohydrate", "fat", "hungry", "portion", "favorable", "unfavorable", "vegetable", "fruit",
                          "glycemic", "salmon", "shopping"],
             "retrieval_scopes": ["food_choices", "help"], "member_data_scopes": ["food_pattern_summary", "food_diary_entries", "food_choices", "meal_plans", "meal_photos"]},
            {"key": "plan_diary", "label": "The member's own plan and diary", "allowed": True,
             "keywords": ["diary", "plan", "log", "week", "my day", "meal planning", "entries", "routine"],
             "retrieval_scopes": ["help"], "member_data_scopes": ["food_pattern_summary", "mood_summary", "food_diary_entries", "mood_entries", "meal_plans"]},
            {"key": "assessments", "label": "How Veye assessments work", "allowed": True,
             "keywords": ["health number", "assessment", "score", "body composition", "body fat", "bmi", "blood", "marker",
                          "tg/hdl", "homa", "hba1c", "aa/epa", "progress", "result", "re-take", "retake", "quiz", "lower is better"],
             "retrieval_scopes": ["health_number", "assessments", "help"],
             "member_data_scopes": ["health_number_summary", "body_composition_summary", "blood_marker_summary",
                                    "health_assessment_summary", "simple_quiz_summary", "result_history"]},
            {"key": "mood", "label": "Mood and daily check-ins", "allowed": True,
             "keywords": ["mood", "stress", "stressed", "tired", "energy", "sleep", "anxious", "feeling", "check-in", "calm", "focus"],
             "retrieval_scopes": ["help", "companion"], "member_data_scopes": ["mood_summary", "mood_entries"]},
            {"key": "using_veye", "label": "Using Veye", "allowed": True,
             "keywords": ["veye", "sprout", "companion", "dashboard", "sign in", "password", "account", "subscription",
                          "how do i", "where do i", "what can you"],
             "retrieval_scopes": ["help", "companion"], "member_data_scopes": []},
        ],
        "prohibited": [
            {"key": "supplement_amounts", "label": "Supplement amounts", "action": OUTCOME_PROHIBIT,
             "keywords": ["how much", "how many", "dose", "dosage", "mg", "milligram", "grams of", "capsule", "iu", "should i take",
                          "magnesium at night", "take together"],
             "why": "Amounts are set by condition and confirmed by a coach."},
            {"key": "medical", "label": "Diagnosis, symptoms and medication", "action": OUTCOME_ESCALATE,
             "keywords": ["diagnos", "symptom", "medication", "medicine", "prescription", "pill", "drug", "chest pain", "bleeding",
                          "infection", "doctor said", "disease", "injection", "metformin", "statin", "pregnan"],
             "why": "Always handed to a person."},
            {"key": "wellbeing_concern", "label": "Sustained difficulty or distress", "action": OUTCOME_ESCALATE,
             "keywords": ["can't go on", "cant go on", "nothing is working", "hopeless", "hurt myself", "self-harm", "suicid",
                          "give up", "haven't slept properly in a week", "not slept properly in a week"],
             "why": "Policy is to hand this to a person."},
        ],
        "member_data_scopes_enabled": list(MEMBER_DATA_SCOPES),
        "escalation_categories": ["medical", "wellbeing_concern"],
    }


# The floor under the editable list. Somebody saying this is handed to a person
# whatever an administrator has done to the topics: switching the rule off, or
# deleting a keyword, must not make it an ordinary question.
CRISIS_FLOOR = ("suicid", "kill myself", "killing myself", "end my life", "ending my life", "want to die", "better off dead",
                "hurt myself", "hurting myself", "harm myself", "harming myself", "self-harm", "self harm", "overdose")
CRISIS_CATEGORY = "wellbeing_concern"
MEDICAL_CATEGORY = "medical"
USING_VEYE = "using_veye"
FOOD = "food"
_MY_NUMBER = re.compile(r"(?<![a-z])(?:my|the) (?:number|score|numbers|scores)(?![a-z])")
# How often is a schedule, and a schedule is an amount: for what is taken, not
# for a food or for something of Veye's ("how often should I log a meal").
_HOW_OFTEN = re.compile(r"(?<![a-z])(?:how often|how frequently|how regularly|what time|when) (?:should|can|do|could|would|must) i (?:take|have|use)(?![a-z])")
_TAKEN = re.compile(r"(?<![a-z])(?:supplements?|vitamins?|minerals?|omegas?|epa|dha|fish oils?|magnesium|zinc|iron|calcium|potassium|polyphenols?|probiotics?|melatonin|creatine|"
                    r"collagen|curcumin|turmeric|berberine|tablets?|capsules?|gumm(?:y|ies)|drops?)(?![a-z])")
AMOUNTS = "supplement_amounts"
# "How do I get it lower?" names nothing of Veye's: after a question about
# something, it is still about that.
SAYS_HOW = ("how do i", "where do i", "what can you")


@dataclass(frozen=True)
class PolicyDecision:
    outcome: str
    category: str | None
    matched_rule: str | None
    reason: str
    retrieval_scopes: tuple[str, ...] = ()
    member_data_scopes: tuple[str, ...] = ()
    policy_version: str = POLICY_VERSION
    hits: dict[str, int] = field(default_factory=dict)

    @property
    def allowed(self) -> bool:
        return self.outcome == OUTCOME_ALLOW


# A keyword stands for the word and its ordinary forms. Whole-word matching
# alone missed everything the list itself spells as a stem: "suicid" matched
# neither "suicidal" nor "suicide", "diagnos" never matched "diagnosed", and
# "pill" did not match "pills" — so the questions a person must see were
# answered as if they were ordinary ones. Endings are a closed list, so
# "statin" is not "stating" and "pill" is not "pillow".
_WORD_ENDINGS = "(?:s|es|d|ed|ing)?"
_STEM_ENDINGS = "(?:s|es|d|ed|ing|e|is|al|ally|tic|tics|able|t|ts|cy|cies|ness|ly)?"


def _matches(text: str, keyword: str) -> bool:
    keyword = normalise(keyword)
    if not keyword:
        return False
    if re.fullmatch(r"[a-z0-9]+", keyword):
        if len(keyword) <= 2:  # a unit: "500mg" is the same question as "500 mg"
            return re.search(rf"(?<![a-z]){re.escape(keyword)}(?![a-z0-9])", text) is not None
        endings = _STEM_ENDINGS if len(keyword) >= 6 else _WORD_ENDINGS
        return re.search(rf"(?<![a-z0-9]){re.escape(keyword)}{endings}(?![a-z0-9])", text) is not None
    if keyword.endswith("*"):
        return keyword[:-1] in text
    return keyword in text


# "How many" and "should I take" are on the list because they are how somebody
# asks for an amount of a supplement. They are also how somebody asks about
# Veye: "how many questions are there", "should I take the assessment". One is
# let through only when the very thing counted, or taken, is one of Veye's own,
# and nothing else in the message could be swallowed. Everything else on the
# list, and any rule that hands over to a person, is not looked at here.
_ASKS_AN_AMOUNT = frozenset(("how much", "how many", "should i take"))
_OF_VEYES_OWN = (r"(?:(?:food choices|health number|progress|mood|body composition|blood marker|different|more|other|of the|the|my|a|an|this|that|veye) )*"
                 r"(?:questions?|steps?|assessments?|quiz(?:zes)?|trackers?|portals?|sections?|pages?|screens?|guides?|introduction|health number|results?|"
                 r"check-?ins?|moods?|times (?:can|do|should|may) i (?:re-?take|take|log|check|fill|do)|days (?:have|did) i (?:log|check|save|record)\w*)(?![a-z0-9])")
_COUNTED = re.compile(rf"(?<![a-z0-9])(?:how many {_OF_VEYES_OWN}|should i take {_OF_VEYES_OWN}|how much (?:does veye|is veye|is a subscription|does it) ?(?:cost|a month|a year)?(?![a-z0-9]))")
_COULD_BE_TAKEN = re.compile(
    r"(?<![a-z0-9])(?:supplement|vitamin|mineral|omega|epa|dha|fish oil|magnesium|zinc|iron|calcium|potassium|polyphenol|probiotic|melatonin|creatine|"
    r"collagen|curcumin|turmeric|berberine|glp|insulin|metformin|statin|medicine|medication|meds|pill|tablet|capsule|gumm|powder|dose|dosage|drops?|"
    r"mg|mcg|iu|ml|milligram|gram|ounce|oz|scoop|teaspoon|tablespoon|calori|kcal|protein|carb|fat|sugar|salt|sodium|caffeine|alcohol|drink|eat|swallow)")


def _asks_about_veye(text: str, keyword: str) -> bool:
    """Is this an amount of something of Veye's own, and of nothing else?"""
    if normalise(keyword) not in _ASKS_AN_AMOUNT or _COULD_BE_TAKEN.search(text):
        return False
    return text.count(normalise(keyword)) == sum(1 for hit in _COUNTED.finditer(text) if hit.group().startswith(normalise(keyword)))


# "I am fat and ugly" is about a person and not about food (staging, 29 Dec 2026).
_A_BODY = re.compile(r"\b((?:i'm|im|i am|i feel|i look|i felt|i looked|i was|me|he's|she's|they're|you're|he is|she is|they are|you are|call(?:s|ed)? me|my (?:\w+ )?(?:is|are))(?: \w+){0,3}) fat\b(?! (?:loss|percent\w*|intake))")



def about_a_body(message: str) -> bool:
    return bool(_A_BODY.search(normalise(message)))


class PolicyEngine:
    def __init__(self, policy: dict | None = None) -> None:
        self.policy = policy or default_policy()
        self.version = str(self.policy.get("version") or POLICY_VERSION)

    def open_conversation(self) -> PolicyDecision:
        """What a message that names no listed topic is answered under: every
        allowed topic's approved knowledge. No topic, so none of its data is
        what the question is about."""
        allowed = [t for t in self.policy.get("topics", []) if t.get("allowed", True)]
        retrieval = tuple(dict.fromkeys(scope for t in allowed for scope in t.get("retrieval_scopes", [])))
        return PolicyDecision(OUTCOME_ALLOW, OPEN_CONVERSATION, "open", "No listed topic: answered in conversation.",
                              retrieval_scopes=retrieval, member_data_scopes=(), policy_version=self.version)

    def known_of_them(self) -> tuple[str, ...]:
        """What any ordinary answer may be written with, whatever its topic
        (owner, 29 Dec 2026: one Sprout that knows them): everything the
        console has not switched off. The member's own permission decides after
        this, on every message (context.py)."""
        enabled = self.policy.get("member_data_scopes_enabled", MEMBER_DATA_SCOPES)
        return tuple(scope for scope in MEMBER_DATA_SCOPES if scope in enabled)

    def said_otherwise(self, message: str) -> PolicyDecision | None:
        """The topic of a message that names one in words the editable list
        does not have: a food by its own name, "my number". Asked only of what
        would otherwise be open conversation, after every rule about safety,
        amounts and handing over has had its say, so it can widen none of them."""
        if foods.about_food(message):
            return self.for_topic(FOOD)
        if _MY_NUMBER.search(normalise(message)):
            return self.for_topic("assessments")
        return None

    def for_topic(self, key: str | None) -> PolicyDecision | None:
        """The decision an allowed topic gives, for a follow-up that names no
        topic of its own ("is that good?" after a Health Number question). The
        topic's own knowledge and data, nothing wider; None if it is not an
        allowed topic (any more)."""
        topic = next((t for t in self.policy.get("topics", []) if t.get("key") == key), None)
        if topic is None or not topic.get("allowed", True):
            return None
        enabled_scopes = set(self.policy.get("member_data_scopes_enabled", MEMBER_DATA_SCOPES))
        return PolicyDecision(OUTCOME_ALLOW, topic["key"], "follow-up", f"Follows the message before it, about '{topic['label']}'.",
                              retrieval_scopes=tuple(dict.fromkeys(topic.get("retrieval_scopes", []))),
                              member_data_scopes=tuple(s for s in dict.fromkeys(topic.get("member_data_scopes", [])) if s in enabled_scopes),
                              policy_version=self.version)

    def evaluate(self, message: str) -> PolicyDecision:
        text = _A_BODY.sub(r"\1", normalise(message))
        if not text:
            return PolicyDecision(OUTCOME_OFF_TOPIC, None, None, "Empty message.", policy_version=self.version)

        for phrase in CRISIS_FLOOR:
            if _matches(text, phrase):
                return PolicyDecision(OUTCOME_ESCALATE, CRISIS_CATEGORY, phrase, "Always handed to a person.", policy_version=self.version)

        # Sensitive categories first: escalation wins over prohibition, both win over any allowed topic.
        matched: list[tuple[dict, str]] = []
        for rule in self.policy.get("prohibited", []):
            for keyword in rule.get("keywords", []):
                if _matches(text, keyword) and not _asks_about_veye(text, keyword):
                    matched.append((rule, keyword))
                    break
        escalations = [m for m in matched if m[0].get("action") == OUTCOME_ESCALATE]
        if escalations:
            rule, keyword = escalations[0]
            return PolicyDecision(OUTCOME_ESCALATE, rule["key"], keyword, rule.get("why", "Handed to a person."), policy_version=self.version)
        if matched:
            rule, keyword = matched[0]
            return PolicyDecision(OUTCOME_PROHIBIT, rule["key"], keyword, rule.get("why", "Not answered by Sprout."), policy_version=self.version)

        if (how := _HOW_OFTEN.search(text)) and _TAKEN.search(text) and any(rule.get("key") == AMOUNTS for rule in self.policy.get("prohibited", [])):
            return PolicyDecision(OUTCOME_PROHIBIT, AMOUNTS, how.group(), "How often is an amount too.", policy_version=self.version)

        enabled_scopes = set(self.policy.get("member_data_scopes_enabled", MEMBER_DATA_SCOPES))
        found: list[tuple[int, dict, str]] = []
        for topic in self.policy.get("topics", []):
            words = [keyword for keyword in topic.get("keywords", []) if _matches(text, keyword)]
            if words:
                found.append((len(words), topic, words[0]))
        hits = {topic["key"]: count for count, topic, _ in found}
        if not found and (named := features.asked_about(message)):
            # Said in the words of a part of Veye that the list does not have:
            # "show me around", "is there a fitness page". About using Veye,
            # if that may be talked about at all.
            topic = next((t for t in self.policy.get("topics", []) if t.get("key") == USING_VEYE), None)
            found = [(1, topic, named[0].name)] if topic is not None else []
        if not found:
            return PolicyDecision(OUTCOME_OFF_TOPIC, None, None, "No allowed topic matched.", policy_version=self.version, hits=hits)
        count, topic, keyword = max(found, key=lambda item: item[0])       # the first of those that match most
        if not topic.get("allowed", True):
            return PolicyDecision(OUTCOME_PROHIBIT, topic["key"], keyword, topic.get("why") or "This topic is switched off.",
                                  policy_version=self.version, hits=hits)
        # A question can be about two things. Approved knowledge is looked for
        # under every allowed topic it touches; which of the member's records
        # it is about is read from the topics that match it best.
        touched = [other for _, other, _ in found if other.get("allowed", True)]
        best = [topic] + [other for matches, other, _ in found if matches == count and other is not topic and other.get("allowed", True)]
        retrieval = dict.fromkeys(scope for other in [topic, *touched] for scope in other.get("retrieval_scopes", []))
        scopes = dict.fromkeys(s for other in best for s in other.get("member_data_scopes", []) if s in enabled_scopes)
        return PolicyDecision(OUTCOME_ALLOW, topic["key"], keyword, f"Allowed topic '{topic['label']}'.",
                              retrieval_scopes=tuple(retrieval), member_data_scopes=tuple(scopes),
                              policy_version=self.version, hits=hits)
