"""CompanionService: the Sprout request pipeline.

Member request -> Auth (principal) -> Is this person all right? (fixed words,
no model; answered even when Sprout is off or the member is over the limit)
-> Policy Gate -> Retrieval Orchestrator
-> Approved Knowledge Retrieval -> Structured Member Context Service
-> Minimum-Necessary / PII-PHI Filter -> Prompt Builder -> LLMProvider
-> Output Safety -> personalization inside the trust boundary
-> Member Response -> Feedback / Logging (masked telemetry).

The model never touches the database; it receives only the LLMRequest this
service assembles."""

from __future__ import annotations

import re

import logging
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from functools import partial
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.auth.models import UserAccount
from app.auth.principal import CurrentPrincipal
from app.companion.context import MemberContext, MemberContextService
from app.companion import contacts, distress_languages, features, foods, lookup, planner
from app.companion.distress import CHECK_IN, DISTRESS, FEELINGS, MEDICAL, NONE, OTHER, RANK, SELF_HARM, UNSURE, Assessment, assess
from app.companion.models import (
    CompanionConversation,
    CompanionFeedback,
    CompanionMessage,
    CompanionMessageSource,
    CompanionPolicyDecision,
    CompanionSettings,
)
from app.companion.personalization import MEMBER_FIRST_NAME_TOKEN, as_written, substitute, without_marks
from app.companion.policy import (
    CRISIS_CATEGORY,
    CRISIS_FLOOR,
    FOOD,
    MEDICAL_CATEGORY,
    OUTCOME_ALLOW,
    OUTCOME_ESCALATE,
    OUTCOME_OFF_TOPIC,
    OUTCOME_PROHIBIT,
    OUTCOME_SUPPORT,
    SAYS_HOW,
    USING_VEYE,
    PolicyDecision,
    PolicyEngine,
    about_a_body,
)
from app.companion.privacy import OutboundPrivacyFilter, PrivacyViolation, known_identifiers_for
from app.companion.prompt import PromptBuilder
from app.companion.providers.llm import LLMProvider, LLMResponse, ProviderFailed, ProviderNotConfigured, classify_for
from app.companion.safety import OutputSafety
from app.food_choices import review
from app.companion.safety_copy import SafetyWords, distress_words, urgent_words
from app.companion.settings import get_or_create_settings, options_of
from app.core.runtime import Runtime
from app.knowledge.models import KnowledgeSource
from app.knowledge.service import SEARCH_FAILED, KnowledgeService, RetrievedChunk
from app.notifications import templates
from app.notifications.service import DuplicateNotification, NotificationService
from app.observability.telemetry import CompanionTrace
from app.sprout_permission.service import SproutPermissionService
from app.usage import limits, meter
from app.words.safety import safety_words

log = logging.getLogger("veye.companion")

OUTCOME_ANSWERED = "answered"
OUTCOME_PROHIBITED = "prohibited"
OUTCOME_ESCALATED = "escalated"
OUTCOME_UNAVAILABLE = "unavailable"
# Fixed words, and nobody was told: somebody finding it hard, or a question
# about safety that is not about anybody now.
OUTCOME_SAFETY = "safety"

# How long a worrying message colours the ones after it ("tonight", "yes").
RECENT = timedelta(hours=24)
# How long "yes" may answer a question with something Sprout could not take in
# said in between.
ANSWER_WITHIN = timedelta(minutes=30)
SAFETY_RULE = "safety:"
TOWARDS = "towards"             # somebody else may be hurt, and by them
REASONS = {
    "imminent": "possible immediate danger",
    "self_harm": "possible thoughts of suicide or self-harm",
    "check_in": "words that could mean they don't feel safe",
    "medical_emergency": "possible medical emergency",
    "unsure": "nothing worrying was said, and it may be meant: Sprout asked",
    "distress": "distress, with no sign of danger",
    "feelings": "an ordinary hard feeling",
}

# What happened to the member's health information for one reply.
HEALTH_USED = "used"              # summaries of it were in front of Sprout
HEALTH_OFF = "off"                # the topic would use it; the member's Sprout choice is off
HEALTH_RESTRICTED = "restricted"  # on, but this environment's model is outside Veye
HEALTH_NONE = "none"              # the topic does not use it

# Which setting is theirs to know: this is kept in a conversation the team can
# read. The note under the reply (health_context) tells the member.
TURNED_OFF_MEANWHILE = ("Your settings changed while I was answering, so I set that answer aside. Ask me again and I'll answer "
                        "with them as they are now.")
SOURCE_WITHDRAWN = ("Some of what I was answering from was changed by the Veye team while I was writing, so I set that answer aside. "
                    "Ask me again and I'll use what is approved now.")
NOT_REACHED = "Sorry, I couldn't get an answer together just then. Could you send that again in a moment?"
NOT_CONNECTED = ("Sprout is not connected to a language model in this environment yet, so I would rather not guess. "
                 "Your saved results are in My Progress.")
# The same worry is emailed again if nobody has read it by then.
ALERT_AGAIN = timedelta(hours=12)
SOMEBODY_ELSE = "possible danger to somebody else"


def passing(exc: Exception) -> bool:
    """Would it be any different in a moment? Not when it is not set up, not
    cleared or not indexed."""
    return isinstance(exc, ProviderFailed) and not isinstance(exc, ProviderNotConfigured)


# Words that point back at what was just said.
_POINTS_BACK = re.compile(r"\b(it|its|it's|that|this|those|these|them|they|so|then|also|and|but|what about|how about|why|instead|more)\b", re.IGNORECASE)


_PHOTO = re.compile(r"\b(?:photos?|pictures?|pics?)\b", re.IGNORECASE)
# Talk of a meal they have logged: "my lunch", "what did i eat". Something they
# are only telling Sprout ("i had toast") is not a question about a picture.
_THEIR_MEAL = re.compile(r"\b(?:my|that|this|last|latest) (?:\w+ ){0,2}(?:meals?|breakfast|brunch|lunch|dinner|snack|plate|bowl|diary)\b|\bwhat (?:(?:did|have|do|had) )?i(?:'ve)? (?:been )?(?:ate|eat|eaten|eating|had|have)\b", re.IGNORECASE)
_THANKS = re.compile(r"(?:(?:ok(?:ay)?|alright|cool|great|got it|fine|no worries|thanks?|thank you|thx|ty|cheers|bye|then|so much|a lot|anyway)[\s,.!]*)+", re.IGNORECASE)
_HELLO = re.compile(r"(?:(?:hi+|he+y+|hello|hiya|yo|howdy|good (?:morning|afternoon|evening)|morning|evening|sprout|there|again)[\s,.!]*)+", re.IGNORECASE)
_THANKED = re.compile(r"\b(?:thanks?|thank you|thx|ty|cheers|bye)\b", re.IGNORECASE)
_ASKS = re.compile(r"(?:(?:and|so|ok|okay|but|also),? )*(?:can|could|do|does|is|are|where|how|what|which|will|when)\b", re.IGNORECASE)


def not_heavy(reply: str) -> str:
    """To somebody unhappy about their body "heavy" is a bad joke (owner, 29 Dec
    2026), and a model told not to say it says it more."""
    def like(word: str, other: str) -> str:
        return other.capitalize() if word[0].isupper() else other
    reply = re.sub(r"\b(?:the|that|this|all that) weight(?: of)?\b", lambda m: like(m[0], "" if m[0].lower().endswith(" of") else "that"), reply, flags=re.IGNORECASE).replace("  ", " ")
    reply = re.sub(r"\bweigh(s?)(?: (?:heavy|heavily|you down|on you)){1,2}\b", lambda m: "get" + m[1] + " to you", reply, flags=re.IGNORECASE)
    return re.sub(r"\bheav(?:y|ier|iest|iness)\b", lambda m: like(m[0], {"y": "hard", "ier": "harder", "iest": "hardest", "iness": "feeling"}[m[0].lower()[4:]]), reply, flags=re.IGNORECASE)


def in_passing(text: str) -> bool:
    """Only a hello or a thank-you. "Ok" by itself is not: it can be a yes to
    what Sprout just asked."""
    said = text.strip()
    return bool(_HELLO.fullmatch(said) or (_THANKS.fullmatch(said) and _THANKED.search(said)))


def follows_on(text: str) -> bool:
    """A message short enough, and leaning on what came before, to be a
    follow-up: "is that good or bad?", "ok so how do I get it lower", "why?".
    A full new question ("who won the 1998 world cup?") is not."""
    words = text.split()
    return 0 < len(words) <= 8 and (len(words) <= 3 or bool(_POINTS_BACK.search(text)))


def _aware(moment: datetime) -> datetime:
    """SQLite gives a moment back without saying it is UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _kind(decision: PolicyDecision) -> str:
    """Whose, and of what kind: each is worth telling somebody about once."""
    rule = decision.matched_rule or ""
    if not rule.startswith(SAFETY_RULE):
        return "self" if rule in CRISIS_FLOOR else "listed"
    body = decision.category == MEDICAL_CATEGORY
    if rule.endswith(f":{OTHER}"):
        return "their body" if body else "other"
    if rule.endswith(f":{TOWARDS}"):
        return TOWARDS
    return "body" if body else "self"


def _emailed(alerted: dict | None, kind: str, now: datetime) -> int:
    """How grave the last email of this kind was, while it still stands."""
    rank, at = ((alerted or {}).get("sent") or {}).get(kind) or (-1, None)
    return rank if at and now - datetime.fromisoformat(at) < ALERT_AGAIN else -1


def _said(decision) -> str:
    """What an earlier message was read as, if it was handed over, and about
    themselves."""
    rule = decision.matched_rule or ""
    if decision.outcome != OUTCOME_ESCALATE or decision.category not in (CRISIS_CATEGORY, MEDICAL_CATEGORY) or rule.endswith(f":{OTHER}"):
        return NONE
    return _level_of(rule)


def _asked(decision) -> bool:
    """Was it answered by asking: a guess, a question about the subject, or
    something long over? Then nobody was told, and "yes" means something."""
    rule = decision.matched_rule or ""
    return (decision.outcome == OUTCOME_SUPPORT and rule.startswith(SAFETY_RULE) and not rule.endswith(f":{OTHER}")
            and _level_of(rule) in (UNSURE, CHECK_IN, SELF_HARM))


def _level_of(rule: str | None) -> str:
    """How worried a recorded decision was. One from the approved list is
    distress unless the floor made it."""
    if rule and rule.startswith(SAFETY_RULE):
        return rule.split(":")[1]
    return SELF_HARM if rule in CRISIS_FLOOR else DISTRESS


def level_read(decision: CompanionPolicyDecision) -> str | None:
    """How worried the fixed rules were, from what was recorded. None where they
    were not, or where the approved list alone decided."""
    level = _level_of(decision.matched_rule) if (decision.matched_rule or "").startswith(SAFETY_RULE) else NONE
    return level if level != NONE else None


# Earlier turns are read this many at a time, newest first (see _history).
HISTORY_PAGE = 50


class HeardInAnotherLanguage(Exception):
    """The model that was to answer says that this person may not be safe
    (distress_languages.py). It answers nothing: the fixed words do."""

    def __init__(self, level: str) -> None:
        super().__init__(level)
        self.level = level


class CompanionError(Exception):
    def __init__(self, status_code: int, detail: str, code: str | None = None) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


# Sprout writes with a model only for an account whose address is proved
# (owner, 24 Dec 2026). `code` is what the web reads; the words are shown.
EMAIL_UNVERIFIED = "email_unverified"
VERIFY_TO_TALK = ("Please verify your email address to talk with Sprout. We've sent you a link; "
                  "you can send it again from here.")


def unverified_error() -> CompanionError:
    return CompanionError(403, VERIFY_TO_TALK, code=EMAIL_UNVERIFIED)


@dataclass(frozen=True)
class CompanionReply:
    conversation_id: UUID
    member_message_id: UUID
    reply_message_id: UUID
    reply: str
    outcome: str
    policy_outcome: str
    policy_category: str | None
    sources: list[dict] = field(default_factory=list)
    context_scopes: list[str] = field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    safety_result: str | None = None
    trace_id: str | None = None
    personalized: bool = False
    health_context: str = HEALTH_NONE
    # Buttons the application offers under this reply (features.py).
    actions: list[dict] = field(default_factory=list)
    # The sites a web search returned for it (lookup.py).
    web_sources: list[dict] = field(default_factory=list)
    # The day of meals being put together, as the member sees it (planner.py).
    plan: dict | None = None
    # Kept with the message either way; is the member shown them?
    show_sources: bool = True
    # How worried the fixed rules were, when they were worried at all.
    safety_level: str | None = None
    # Emails to send once this is committed; nobody waits for a mail server.
    outbox_ids: list[UUID] = field(default_factory=list)


class CompanionService:
    def __init__(self, db: Session, runtime: Runtime, notifications: NotificationService) -> None:
        self.db = db
        self.runtime = runtime
        self.notifications = notifications
        self.settings: CompanionSettings = get_or_create_settings(db)
        self.options = options_of(self.settings)
        self.knowledge = KnowledgeService(db, runtime.object_store, runtime.embeddings)
        self.llm: LLMProvider = runtime.llm
        self.context_service = MemberContextService(db, llm=self.llm, media=runtime.media_store)
        self._words: SafetyWords | None = None

    @property
    def words(self) -> SafetyWords:
        """The safety words as they are published now, read when the first of
        them is needed. One set for one request, so that a reply is never made
        of two. Always there: without the database, the built-in ones."""
        if self._words is None:
            self._words = safety_words(self.db)
        return self._words

    # ---- conversations ---------------------------------------------------------------------
    def open_conversation(self, principal: CurrentPrincipal) -> CompanionConversation:
        conversation = (
            self.db.query(CompanionConversation)
            .filter(CompanionConversation.member_id == principal.member_id, CompanionConversation.status == "open")
            .order_by(CompanionConversation.last_message_at.desc())
            .first()
        )
        if conversation is None:
            conversation = CompanionConversation(member_id=principal.member_id)
            self.db.add(conversation)
            self.db.flush()
        return conversation

    def conversation_for_member(self, principal: CurrentPrincipal, conversation_id: UUID) -> CompanionConversation:
        conversation = self.db.get(CompanionConversation, conversation_id)
        if conversation is None or conversation.member_id != principal.member_id:
            raise CompanionError(404, "Conversation not found.")
        return conversation

    def clear_conversation(self, principal: CurrentPrincipal) -> CompanionConversation:
        current = self.open_conversation(principal)
        if current.message_count:
            current.status, current.plan = "cleared", None
            self.db.flush()
            current = self.open_conversation(principal)
        return current

    def has_previous_conversations(self, principal: CurrentPrincipal) -> bool:
        return (self.db.query(CompanionConversation)
                .filter(CompanionConversation.member_id == principal.member_id, CompanionConversation.message_count > 0)
                .count() > 0)

    # ---- the pipeline ----------------------------------------------------------------------------
    def ask(self, principal: CurrentPrincipal, message: str, *, conversation_id: UUID | None = None) -> CompanionReply:
        if not principal.is_member:
            raise CompanionError(403, "Sprout is available to Veye members.")
        text = " ".join((message or "").split())
        if not text:
            raise CompanionError(422, "Type a message for Sprout.")
        if len(text) > 500:
            raise CompanionError(422, "Keep messages under 500 characters.")
        self._words = None
        # 1. Is this person all right? Before anything that can be switched off.
        assessment = self.assess(principal, text)
        if not self.settings.enabled and not assessment.urgent:
            raise CompanionError(503, "Sprout is switched off at the moment.")
        # Only what a model would write waits for a proved address: whatever is
        # answered from fixed words (somebody who may not be safe, a hand-over,
        # support) is answered all the same.
        if not principal.email_verified and self.asks_a_model(assessment):
            raise unverified_error()

        try:
            conversation = (self.conversation_for_member(principal, conversation_id) if conversation_id
                            else self.open_conversation(principal))
        except CompanionError:
            if not assessment.urgent:
                raise
            # Another account's conversation was open in this tab. What was
            # said is this member's all the same, and is not lost over it.
            conversation = self.open_conversation(principal)
        now = datetime.now(timezone.utc)
        member_message = CompanionMessage(conversation_id=conversation.id, role="member", content=text, created_at=now)
        self.db.add(member_message)
        # The conversation itself is changed at the end: until then nothing
        # else said in it waits for the model this message may have to ask.
        self.db.flush()

        # 2. Policy gate (deterministic, audited).
        decision, feeling, worried = self._decision_for(principal, conversation.id, text, assessment, now)
        decision_row = CompanionPolicyDecision(
            conversation_id=conversation.id, member_id=principal.member_id, outcome=decision.outcome,
            category=decision.category, matched_rule=decision.matched_rule, retrieval_scopes=list(decision.retrieval_scopes),
            member_data_scopes=list(decision.member_data_scopes), reason=decision.reason, policy_version=decision.policy_version,
        )
        self.db.add(decision_row)
        self.db.flush()
        member_message.policy_decision_id = decision_row.id

        known = known_identifiers_for(principal)
        trace = CompanionTrace(member_id=str(principal.member_id), conversation_id=str(conversation.id), message_id=None,
                               policy_outcome=decision.outcome, policy_category=decision.category, safety_result="not_generated",
                               synthetic=principal.is_synthetic)

        passages: list[RetrievedChunk] = []
        extra: dict = {}
        outbox_ids: list[UUID] = []
        kind = self.words.acknowledge(assessment.feeling) if assessment.level == FEELINGS else ""
        fixed = assessment.urgent or decision.outcome in (OUTCOME_ESCALATE, OUTCOME_SUPPORT)
        plan = self._planned(principal, conversation, text, fixed=fixed)
        if decision.outcome == OUTCOME_ESCALATE:
            outcome = OUTCOME_ESCALATED
            reply_text = self._handed_over_words(assessment, decision, kind)
            if self._mark(conversation, decision):
                outbox_ids = self._notify_admins(conversation, decision, decision_row.id)
        elif decision.outcome == OUTCOME_SUPPORT:
            outcome = OUTCOME_SAFETY if assessment.urgent else OUTCOME_SUPPORT
            reply_text = self._support_words(assessment, kind, decision)
        elif decision.outcome == OUTCOME_PROHIBIT:
            reply_text, outcome = " ".join(filter(None, (kind, self.settings.safe_response))), OUTCOME_PROHIBITED
            if decision.matched_rule == "follow-up" and _THANKS.fullmatch(text.strip()):
                reply_text = "You're welcome!"      # no model is asked, and nothing was
        elif decision.outcome == OUTCOME_OFF_TOPIC:
            outcome = OUTCOME_OFF_TOPIC
            reply_text = self.words["still_here"] if RANK[self._before(principal.member_id)[0]] >= RANK[CHECK_IN] else self.settings.fallback
        else:
            if limits.reached(self.db, principal.member_id):
                # Everything with fixed words was answered above, whatever the
                # limit says. This is only what a model would have written; and
                # "tomorrow" is not said to somebody we were worried about today.
                worried = worried or self._worried_lately(principal.member_id, now)
                reply_text, outcome = limits.LIMIT_REACHED, OUTCOME_UNAVAILABLE
                trace.error_category = "daily_limit"
            else:
                try:
                    with meter.counted_as(meter.CHAT, principal.member_id):
                        reply_text, outcome, passages, extra = self._generate(
                            principal, conversation, member_message, decision, text, known, trace, plan=None if feeling else plan, feeling=feeling,
                            calm=assessment.level == NONE and not (assessment.unsure or worried or self._worried_lately(principal.member_id, now)))
                except HeardInAnotherLanguage as heard:
                    assessment = Assessment(heard.level, residual=assessment.residual)
                    decision = self._decide(assessment)
                    decision_row.outcome, decision_row.category, decision_row.matched_rule = decision.outcome, decision.category, decision.matched_rule
                    decision_row.reason, decision_row.retrieval_scopes, decision_row.member_data_scopes = decision.reason, [], []
                    trace.policy_outcome, trace.policy_category = decision.outcome, decision.category
                    reply_text, outcome = self._handed_over_words(assessment, decision, ""), OUTCOME_ESCALATED
                    if self._mark(conversation, decision):
                        outbox_ids = self._notify_admins(conversation, decision, decision_row.id)
                    fixed, worried, kind, plan = True, False, "", None
            trace.retrieved_sources = [p.provenance() for p in passages]
            if worried:     # the care line closes it; nothing is offered under it
                reply_text = self._closed_with_care(reply_text) if outcome == OUTCOME_ANSWERED else self.words["still_here"]
                extra = {**extra, "actions": []}
            if kind:
                # They said how they feel, so that comes first; and if the model
                # could not answer, there is still something kind to say.
                reply_text = f"{kind} {reply_text}" if outcome == OUTCOME_ANSWERED else f"{kind} {self.words['support']} {reply_text}"
        if assessment.unsure and decision.outcome != OUTCOME_ESCALATE and decision.matched_rule != SAFETY_RULE + UNSURE:
            reply_text = f"{reply_text} {self.words['unsure_line']}"
        if fixed:
            extra = {"safety_result": self.words.version}
            trace.safety_result = self.words.version

        conversation.plan = plan if feeling else extra.get("plan", plan)
        reply = self._store_reply(conversation, member_message, decision_row, reply_text, outcome, passages, extra, trace)
        self.runtime.telemetry.record(trace, known, session=self.db)
        level = UNSURE if assessment.unsure and RANK[assessment.level] < RANK[UNSURE] else assessment.level
        return replace(reply, plan=planner.shown(conversation.plan), safety_level=level if level != NONE else None, outbox_ids=outbox_ids)

    def _decision_for(self, principal: CurrentPrincipal, conversation_id: UUID, text: str, assessment: Assessment,
                      now: datetime) -> tuple[PolicyDecision, bool, bool]:
        """How it is to be answered; whether it is a feeling, answered in
        Sprout's own words; and whether the care line follows."""
        decision = self._decide(assessment)
        if decision.outcome == OUTCOME_OFF_TOPIC and (principal.email_verified or not self.asks_a_model(assessment)):
            decision = self._follow_up(conversation_id, text, now) or decision
        elif decision.outcome == OUTCOME_ALLOW and decision.matched_rule in SAYS_HOW and decision.hits == {USING_VEYE: 1} and not features.asked_about(text):
            # "How do I ..." alone is not about the app: "how do I make broccoli less boring".
            decision = self._follow_up(conversation_id, text, now) or PolicyEngine(self.settings.policy).said_otherwise(text) or decision
        # Anything else is still answered in conversation, by the model, without
        # the member's data (owner, 26 Dec 2026) -- unless the address is not
        # proved yet, or somebody was worried about them a moment ago, when the
        # fixed words stay.
        # In the half hour after a worry it is still answered, and the care
        # line follows the answer (owner, 26 Dec 2026).
        # A short reply then ("no", "idk", "ok") answers what Sprout asked, and
        # keeps the fixed words: a model never answers a bare "no" to a crisis.
        worried = False
        if decision.outcome == OUTCOME_OFF_TOPIC and principal.email_verified:
            worried = self._worried_lately(principal.member_id, now)
            if not (worried and follows_on(text)):
                engine = PolicyEngine(self.settings.policy)
                decision = engine.said_otherwise(text) or engine.open_conversation()
        # Somebody who is sad, and nothing worse, is answered in Sprout's own words
        # after the one kind sentence (owner, 29 Dec 2026). Not while somebody
        # was worried about them a moment ago: then the fixed words stay.
        feeling = (assessment.level == FEELINGS and not (assessment.unsure or assessment.steadier) and principal.email_verified
                   and (decision.outcome == OUTCOME_SUPPORT or (decision.outcome == OUTCOME_ALLOW and about_a_body(text)))
                   and not self._worried_lately(principal.member_id, now))
        if feeling:
            decision = PolicyEngine(self.settings.policy).open_conversation()
        return decision, feeling, worried

    def _closed_with_care(self, reply: str) -> str:
        """A model shown its earlier replies copies the care line; it is said
        once, by Veye."""
        care = self.words["still_here_after"]
        for sentence in re.split(r"(?<=[.!?])\s+", care):
            reply = reply.replace(sentence, "")
        reply = re.sub(r"[ \t]{2,}", " ", reply).strip()
        return f"{reply} {care}"

    # ---- a day of meals (planner.py) ------------------------------------------------------------
    def _planned(self, principal: CurrentPrincipal, conversation: CompanionConversation, text: str, *, fixed: bool) -> dict | None:
        """The day this message is about: the one being put together, a new one
        when they ask to plan, or None. Nobody is left with a menu under words
        about their safety, and somebody whose food is for the people who look
        after them is not planned for."""
        plan = planner.still(conversation.plan)
        if fixed or planner.not_from_sprout(text) or (plan is not None and planner.wants_to_stop(text)):
            return None
        # It was made with their records, and they have since said no to that.
        if plan is not None and plan["personal"] and not self.context_service.may_use(principal):
            plan = None
        return plan if plan is not None else planner.new() if planner.wants_to_plan(text) else None

    def day_to_save(self, principal: CurrentPrincipal, conversation_id: UUID) -> tuple[CompanionConversation, dict]:
        """The day they are saving, held so that two presses save it once."""
        conversation = self.conversation_for_member(principal, conversation_id)
        self.db.refresh(conversation, with_for_update=True)
        plan = planner.still(conversation.plan)
        if plan is None or not any(meal["foods"] for meal in plan["meals"]):
            raise CompanionError(409, "There is no day here to save. Ask Sprout to plan one with you.")
        return conversation, plan

    # ---- is this person all right? -------------------------------------------------------------
    def assess(self, principal: CurrentPrincipal, text: str, *, since: datetime | None = None) -> Assessment:
        """`since`: something else has been asked of them since then (the step a
        guide is at), so a bare "yes" answers that."""
        recent, answering, asked_at = self._before(principal.member_id)
        if since is not None and asked_at is not None and _aware(since) > asked_at:
            answering = False
        return assess(text, recent=recent, answering=answering)

    def asks_a_model(self, assessment: Assessment) -> bool:
        """Would the answer be written by one, rather than be fixed words?"""
        return self._decide(assessment).outcome == OUTCOME_ALLOW

    def hands_over(self, assessment: Assessment) -> bool:
        """Would this be handed to a person, by the rules or the approved list?"""
        return self._decide(assessment).outcome == OUTCOME_ESCALATE

    def words_for(self, assessment: Assessment) -> str:
        """What an urgent message is answered with when it cannot be stored."""
        return urgent_words(assessment, marked=False, words=self.words)

    def _before(self, member_id: UUID | None) -> tuple[str, bool, datetime | None]:
        """The most worrying thing this member said about themselves in the
        last day (theirs across conversations, so clearing one changes nothing);
        whether it was the message just before this one, which is when a bare
        "yes", "no" or "tonight" is an answer to it (said to anything later it
        is an answer to that instead); and when that was."""
        if member_id is None:
            return NONE, False, None
        now = datetime.now(timezone.utc)
        decisions = (self.db.query(CompanionPolicyDecision.matched_rule, CompanionPolicyDecision.outcome,
                                   CompanionPolicyDecision.category, CompanionPolicyDecision.created_at)
                     .filter(CompanionPolicyDecision.member_id == member_id, CompanionPolicyDecision.created_at >= now - RECENT)
                     .order_by(CompanionPolicyDecision.created_at.desc()).limit(500).all())
        if not decisions:
            return NONE, False, None
        # "I don't know", which Sprout could only answer with "I'm still here",
        # has not answered the question before it.
        just = next((d for d in decisions[:3] if d.outcome != OUTCOME_OFF_TOPIC), decisions[0])
        if now - _aware(just.created_at) > ANSWER_WITHIN:
            just = decisions[0]
        asked = _asked(just)
        said = [(_said(decision), decision.category) for decision in decisions]
        # What they mean comes first; a body is only in question straight after.
        worst = max((level for level, category in said if category == CRISIS_CATEGORY), key=lambda level: RANK[level], default=NONE)
        if RANK[worst] < RANK[UNSURE]:
            worst = UNSURE if asked else MEDICAL if _said(just) == MEDICAL else worst
        return worst, asked or RANK[_said(just)] >= RANK[CHECK_IN], _aware(just.created_at)

    def _worried_lately(self, member_id: UUID | None, now: datetime) -> bool:
        """Somebody was worried about this member in the last ANSWER_WITHIN: a
        message about none of the topics is then met with the fixed "I'm still
        here" words. Only for that long: for a day it met "thanks!" and "is
        coffee ok?" with a crisis line (live run, 26 Dec 2026). Every message is
        still read for worry first, whatever this says."""
        if member_id is None:
            return False
        if RANK[self._before(member_id)[0]] < RANK[CHECK_IN]:
            return False
        latest = (self.db.query(func.max(CompanionPolicyDecision.created_at))
                  .filter(CompanionPolicyDecision.member_id == member_id, CompanionPolicyDecision.category == CRISIS_CATEGORY,
                          CompanionPolicyDecision.outcome.in_((OUTCOME_ESCALATE, OUTCOME_SUPPORT)),
                          CompanionPolicyDecision.created_at >= now - ANSWER_WITHIN)
                  .scalar())
        return latest is not None

    def _follow_up(self, conversation_id: UUID, text: str, now: datetime) -> PolicyDecision | None:
        """A short message that names no topic but leans on the one before it
        ("is that good or bad?", "how do I get it lower") is about what that
        message was about: the same topic, the same knowledge and data, and
        nothing wider (live Gemini run, 26 Dec 2026: such follow-ups got the
        off-topic line). Only within ANSWER_WITHIN of an allowed message in the
        same conversation; anything else stays off-topic and never reaches a model."""
        if not follows_on(text):
            return None
        before = (self.db.query(CompanionPolicyDecision)
                  .filter(CompanionPolicyDecision.conversation_id == conversation_id, CompanionPolicyDecision.created_at < now)
                  .order_by(CompanionPolicyDecision.created_at.desc()).first())
        if before is None or now - _aware(before.created_at) > ANSWER_WITHIN:
            return None
        if before.outcome == OUTCOME_PROHIBIT:
            # "why?" or "go on, just a rough number" after an amount was refused
            # is refused the same way, and never reaches a model with the
            # refused question in front of it.
            return PolicyDecision(OUTCOME_PROHIBIT, before.category, "follow-up", "Follows a refused question.",
                                  policy_version=PolicyEngine(self.settings.policy).version)
        if before.outcome != OUTCOME_ALLOW:
            return None
        return PolicyEngine(self.settings.policy).for_topic(before.category)

    def _decide(self, assessment: Assessment) -> PolicyDecision:
        """The approved policy, over the words that are not plainly something
        else. How worried we are comes first; the policy can still hand over
        what it lists."""
        engine = PolicyEngine(self.settings.policy)
        ordinary = engine.evaluate(assessment.residual)
        rule = SAFETY_RULE + assessment.level + (f":{TOWARDS}" if assessment.harming else f":{OTHER}" if assessment.about == OTHER else "")
        if assessment.urgent:
            medical = assessment.level == MEDICAL
            told = assessment.hand_over or (medical and ordinary.outcome == OUTCOME_ESCALATE)
            return PolicyDecision(OUTCOME_ESCALATE if told else OUTCOME_SUPPORT, MEDICAL_CATEGORY if medical else CRISIS_CATEGORY,
                                  rule, SOMEBODY_ELSE if assessment.harming else REASONS[assessment.level], policy_version=engine.version)
        if ordinary.outcome == OUTCOME_ESCALATE:
            return ordinary
        if assessment.unsure and assessment.level != DISTRESS and ordinary.outcome == OUTCOME_OFF_TOPIC:
            return PolicyDecision(OUTCOME_SUPPORT, CRISIS_CATEGORY, SAFETY_RULE + UNSURE, REASONS[UNSURE], policy_version=engine.version)
        if assessment.level == DISTRESS or assessment.steadier or (assessment.level == FEELINGS and ordinary.outcome == OUTCOME_OFF_TOPIC):
            return PolicyDecision(OUTCOME_SUPPORT, CRISIS_CATEGORY, rule, REASONS.get(assessment.level, "they said they are all right"),
                                  policy_version=engine.version)
        return ordinary

    def _handed_over_words(self, assessment: Assessment, decision: PolicyDecision, kind: str) -> str:
        words = self.words
        if assessment.urgent:
            return urgent_words(assessment, marked=True, words=words)
        if decision.category == CRISIS_CATEGORY:
            if decision.matched_rule in CRISIS_FLOOR:  # the floor caught what the rules above it did not
                return urgent_words(Assessment(SELF_HARM), marked=True, words=words)
            return f"{words['distress']} {self.settings.escalation_response} {words['not_watched']}"
        if decision.category == MEDICAL_CATEGORY:
            return " ".join(filter(None, (kind, self.settings.escalation_response, words["medical_care"], words["not_watched"])))
        return " ".join(filter(None, (kind, self.settings.escalation_response)))

    def _support_words(self, assessment: Assessment, kind: str, decision: PolicyDecision) -> str:
        words = self.words
        if assessment.urgent:
            return urgent_words(assessment, marked=False, words=words)
        if decision.matched_rule == SAFETY_RULE + UNSURE:
            return " ".join(filter(None, (kind, words["unsure_question"], words["program"])))
        if assessment.steadier:
            return words["steadier"]
        if assessment.level == DISTRESS:
            return distress_words(assessment, words=words)
        return f"{kind} {words['support']}".strip()

    def _mark(self, conversation: CompanionConversation, decision: PolicyDecision) -> bool:
        """Mark it for a person, and say whether the team needs telling: not
        for every message somebody in distress sends while the first is still
        waiting to be read; but when it was read, when it got worse, when it is
        another kind of worry, and when nobody has read it for half a day."""
        # As it is now: an administrator may be marking it read this moment.
        # (Not the stronger lock: a message being written to the conversation
        # already keeps its key, and that one may be waiting for a model.)
        conversation = (self.db.query(CompanionConversation).filter(CompanionConversation.id == conversation.id)
                        .populate_existing().with_for_update(key_share=True).one())
        now = datetime.now(timezone.utc)
        kind, rank = _kind(decision), RANK[_level_of(decision.matched_rule)]
        waiting = conversation.flagged and conversation.reviewed_at is None
        told = dict(conversation.alerted or {}) if waiting else {}
        # Clearing the chat starts another conversation. It is the same person,
        # and the team has the first one in front of them, until it is read or
        # the time is up: what it was emailed stands where it was sent, so the
        # clock never starts again without an email.
        elsewhere = [alerted for (alerted,) in self.db.query(CompanionConversation.alerted).filter(
            CompanionConversation.member_id == conversation.member_id, CompanionConversation.id != conversation.id,
            CompanionConversation.flagged.is_(True), CompanionConversation.reviewed_at.is_(None))]
        known = max(_emailed(record, kind, now) for record in (told, *elsewhere))
        worst = told.get("worst", -1)
        rule = decision.matched_rule or ""
        if rank >= worst:
            conversation.flag_reason = (f"Handed to a person: {decision.reason}." if rule.startswith(SAFETY_RULE)
                                        else f"Handed to a person: {decision.reason} (rule '{rule}').")
        conversation.flagged = True
        # Handed over again, so it is waiting again, whatever was done about
        # the time before.
        conversation.reviewed_at = conversation.reviewed_by = None
        conversation.resolved_at = conversation.resolved_by = None
        sent = dict(told.get("sent") or {})
        if rank > known:
            sent[kind] = [rank, now.isoformat()]
        conversation.alerted = {"worst": max(rank, worst), "sent": sent}
        self.db.flush()
        return rank > known

    def _generate(self, principal: CurrentPrincipal, conversation: CompanionConversation, member_message: CompanionMessage,
                  decision: PolicyDecision, text: str, known, trace: CompanionTrace, *, calm: bool, plan: dict | None = None,
                  feeling: bool = False) -> tuple[str, str, list[RetrievedChunk], dict]:
        # 3. Retrieval orchestrator -> approved knowledge only, within the policy's scopes.
        #    The query is the member's own words, less anything that says who
        #    they are; the built request is filtered again at step 6. Whose
        #    words they are still travels with them: with an outside embedding
        #    provider that is what decides whether the call is made at all.
        #    What is too far from the question to be about it is left out.
        email, phone = contacts.addresses(self.db)
        outbound = OutboundPrivacyFilter(known, keep=contacts.may_be_said(email, phone))
        try:
            passages = self.knowledge.search(outbound.scrub(self._in_full(conversation, member_message, text)), scopes=list(decision.retrieval_scopes),
                                             limit=self.runtime.settings.retrieval_limit,
                                             classification=classify_for(principal), before_leaving=self.db.commit, only_used=True)
        except SEARCH_FAILED as exc:
            # Not answered without it. An answer from no approved passage reads
            # like an answer from all of them.
            log.warning("no answer: approved knowledge could not be searched (%s): %s", exc.category, exc)
            trace.error_category = exc.category
            return NOT_REACHED if passing(exc) else NOT_CONNECTED, OUTCOME_UNAVAILABLE, [], {"error": exc.category}
        # 4. Structured member context. Not only what the topic is about: one
        # Sprout that knows them, on every ordinary answer (owner, 29 Dec 2026),
        # with what they agreed to and nothing else. The photos only when they
        # talk of a meal. While it is off, only what the question is about is
        # said to be missing.
        # Nothing with a hello: it would be answered with the diary.
        only_hello = in_passing(text) and plan is None
        # Nor with a feeling, but for how they have been feeling.
        wanted = () if only_hello else decision.member_data_scopes
        if feeling and self.context_service.may_use(principal):
            wanted = tuple(scope for scope in PolicyEngine(self.settings.policy).known_of_them() if scope in ("mood_summary", "mood_entries"))
        elif not only_hello and self.context_service.may_use(principal):
            wanted = PolicyEngine(self.settings.policy).known_of_them()
            # While a day is planned "my lunch" is the one being planned.
            if not (_PHOTO.search(text) or (plan is None and _THEIR_MEAL.search(text))):
                wanted = tuple(scope for scope in wanted if scope != "meal_photos")
        context = self.context_service.build(principal, wanted, replace(decision, member_data_scopes=wanted), asking=text)
        if plan is not None:
            decision = replace(decision, category=FOOD)
            plan = {**plan, "personal": plan["personal"] or bool(context.scopes)}
        # 5. Prompt.
        builder = PromptBuilder(companion_name=self.settings.name)
        history, recalled, quoted = self._history(principal, conversation, member_message, builder.max_history)
        # Where they are in the application. What they have saved is looked up
        # only when they ask about a part of Veye, and only if they allow it.
        state = self.context_service.application_state(principal, returning=self._returning(principal, conversation),
                                                       with_saved=self.options["onboarding_guidance"] and bool(features.asked_about(text)))
        step = features.next_step(state.saved) if state.saved is not None else None
        personal = bool(context.scopes) or recalled or state.saved is not None
        health = self._health_context(principal, decision, context, used=state.saved is not None)
        # A part of Veye is offered when they ask for one, or when Sprout has
        # not just offered one: pointing somewhere in every reply is what made
        # it read like an advertisement (live run, 28 Dec 2026).
        lately = [said for role, said in history[-4:] if role == "member"]
        asked = (bool(features.asked_about(text))
                 # "can I add a photo?", after "how do I log a meal"
                 or (bool(lately) and bool(features.asked_about(lately[-1])) and len(text.split()) <= 8 and bool(_ASKS.match(text)) and not foods.about_food(text)))
        pointed = any(features.mentioned(said) for role, said in history[-4:] if role == "sprout")
        # Nor about food, which Sprout answers itself.
        offer = not (only_hello or feeling) and plan is None and self.options["feature_recommendations"] and (asked or decision.matched_rule in SAYS_HOW or not (pointed or decision.category == FOOD))
        in_play = " ".join([*lately, text]) if follows_on(text) else text
        # About food, or after a reply that was: "so what should I have tomorrow".
        eating = not (only_hello or feeling) and (decision.category == FOOD or foods.about_food(in_play) or any(foods.about_food(said) for role, said in history[-1:] if role == "sprout"))
        # What the team put on the lists for everyone (food_choices/review.py).
        joined = [] if only_hello or feeling else review.about(self.db, in_play)
        eating = eating or bool(joined)
        # Something may be looked up on the web only for somebody we are not
        # worried about, and only while this month still has free searches.
        may_search = calm and not only_hello and plan is None and self.options["web_lookup"] and hasattr(self.llm, "look_up") and lookup.left(self.db) > 0
        compose = partial(
            builder.build, decision=decision, passages=passages, context=context, history=history, message=text,
            # Whose conversation this is, from the session rather than from
            # anything the browser sent. A member's own message can carry health
            # information no context block mentions.
            classification=classify_for(principal), quoted=quoted,
            features=features.prompt_lines() if offer else None, asked=asked,
            food_list=[*joined, *foods.prompt_lines(in_play)] if eating else None,
            state=state.lines(next_step=step.name if step and step.key != "food_choices" else None), encourage=self.options["progress_encouragement"], may_search=may_search, passing=only_hello, plan=plan, feeling=feeling, reach=contacts.lines(email, phone),
        )
        request = compose()
        # 6. Minimum-necessary / PII-PHI filter on everything that would leave the boundary.
        try:
            request, privacy_report = outbound.filter_request(request)
        except PrivacyViolation as exc:
            trace.error_category = "privacy_violation"
            trace.safety_result = "not_generated"
            return self.settings.fallback, OUTCOME_UNAVAILABLE, passages, {"health_context": health, "error": str(exc)}
        # 7. LLMProvider. What was said is saved first, so that a model that
        # takes its time holds no database connection: the next message, and
        # an urgent one most of all, must not wait for one.
        self.db.commit()
        started = time.perf_counter()
        found: lookup.Found | None = None
        try:
            response = self.llm.complete(request)
            if may_search and (phrase := lookup.asked_for(response.text)) is not None:
                found = self._look_up(principal, phrase, outbound, context.lines())
                request, privacy_report = outbound.filter_request(compose(found=lookup.lines(found) if found else []))
                with meter.counted_as(meter.LOOKUP, principal.member_id):
                    response = self.llm.complete(request)
        except ProviderNotConfigured as exc:
            log.warning("no answer: %s (%s)", exc, exc.category)
            trace.error_category = exc.category
            trace.provider, trace.model = self.llm.name, getattr(self.llm, "model", None)
            return NOT_CONNECTED, OUTCOME_UNAVAILABLE, passages, {"health_context": health, "error": str(exc)}
        except Exception as exc:  # provider/network failure: honest, never fabricated
            trace.error_category = getattr(exc, "category", "provider_error")
            trace.provider, trace.model = self.llm.name, getattr(self.llm, "model", None)
            trace.latency_ms = int((time.perf_counter() - started) * 1000)
            if (spent := getattr(exc, "spent", None)) is not None:     # no answer, and paid for
                self._used(trace, spent)
            log.warning("no answer: %s from the language model (%s)", type(exc).__name__, trace.error_category)
            return NOT_REACHED, OUTCOME_UNAVAILABLE, passages, {"health_context": health, "error": f"{type(exc).__name__}"}
        if plan is None and (said := distress_languages.heard(response.text)) is not None:
            trace.provider, trace.model = response.provider, response.model
            self._used(trace, response)
            raise HeardInAnotherLanguage(MEDICAL if said == distress_languages.MEDICAL_HELP else SELF_HARM)
        # The member may have switched personalization off while the model was
        # writing. Asked again, and held until this reply is saved: once they
        # have been told it is off, nothing written from their information
        # can still arrive.
        if personal and not self.context_service.may_use(principal, hold=True):
            trace.provider, trace.model = response.provider, response.model
            trace.error_category = "settings_changed"
            trace.safety_result = "not_shown"
            return TURNED_OFF_MEANWHILE, OUTCOME_UNAVAILABLE, passages, {"health_context": HEALTH_OFF}
        # And a source may have been withdrawn or replaced meanwhile. The answer
        # quotes it, so it is not given.
        if not self.knowledge.still_approved(passages):
            trace.provider, trace.model = response.provider, response.model
            self._used(trace, response)
            trace.error_category = "source_withdrawn"
            trace.safety_result = "not_shown"
            return SOURCE_WITHDRAWN, OUTCOME_UNAVAILABLE, [], {"health_context": health, "error": "source_withdrawn"}
        if plan is not None:
            answer = planner.read(response.text, plan, text)
            if answer is None:
                trace.provider, trace.model, trace.error_category = response.provider, response.model, "no_day"
                return NOT_REACHED, OUTCOME_UNAVAILABLE, passages, {"health_context": health, "error": "no_day"}
            response, plan = replace(response, text=answer[0]), answer[1]
        if lookup.asked_for(response.text) is not None:     # asked again, or unasked: not a reply to anybody
            trace.provider, trace.model, trace.error_category = response.provider, response.model, "asked_to_search"
            return NOT_REACHED, OUTCOME_UNAVAILABLE, passages, {"health_context": health, "error": "asked_to_search"}
        if feeling:
            response = replace(response, text=not_heavy(response.text))
        # 8. Output safety.
        safety = OutputSafety(safe_response=self.settings.safe_response, fallback=self.settings.fallback, known=known, keep=outbound.keep).check(response.text)
        # 9. Personalization inside the trust boundary: a redaction mark the
        #    model copied becomes words, and only the known token is replaced.
        unmarked, _ = without_marks(foods.without_portions(safety.text) if eating else safety.text)
        personalized = substitute(unmarked, {MEMBER_FIRST_NAME_TOKEN: principal.first_name})
        trace.provider, trace.model = response.provider, response.model
        self._used(trace, response)
        trace.safety_result = safety.result
        trace.prompt = request.as_payload()
        trace.response_text = response.text
        actions = []
        if self.options["suggested_actions"] and not safety.result.startswith("blocked"):
            actions = features.choose_actions(text, personalized.text, recently=self._just_offered(conversation), done=state.saved, guide=state.intro_guide,
                                              recommend=self.options["feature_recommendations"], onboarding=self.options["onboarding_guidance"])
        extra = {
            "plan": plan, "actions": actions if plan is None and not feeling else [],
            "web_sources": lookup.shown(found) if found is not None and not safety.result.startswith("blocked") else [],
            "context_scopes": list(context.scopes), "personal": personal, "health_context": health,
            "provider": response.provider, "model": response.model,
            "latency_ms": response.latency_ms, "input_tokens": response.input_tokens, "output_tokens": response.output_tokens,
            "safety_result": safety.result, "personalized": bool(personalized.substituted), "privacy_redactions": privacy_report.redactions,
        }
        return personalized.text, OUTCOME_ANSWERED, passages, extra

    def _look_up(self, principal: CurrentPrincipal, phrase: str, outbound: OutboundPrivacyFilter, theirs: list[str]) -> lookup.Found | None:
        """What the web says, or None: the phrase was not one that may leave,
        or nothing came back. The phrase is never logged."""
        sendable = lookup.phrase_to_send(phrase, outbound=outbound, theirs=theirs, engine=PolicyEngine(self.settings.policy))
        self.db.commit()    # nothing is held while the web is waited for
        if sendable is None:
            log.info("a web search was not made: the phrase was not only about a subject")
            return None
        try:
            with meter.counted_as(meter.LOOKUP, principal.member_id):
                return self.llm.look_up(sendable)  # type: ignore[attr-defined]  # asked for just before: only some providers can
        except (ProviderFailed, ProviderNotConfigured) as exc:
            log.warning("nothing was looked up (%s)", exc.category)
            return None

    def _in_full(self, conversation: CompanionConversation, member_message: CompanionMessage, text: str) -> str:
        """What to search for. "Is that good?" says nothing by itself and found
        the page about signing in: a follow-up is looked for together with the
        question it follows, unless that one was not Sprout's to answer."""
        if not follows_on(text):
            return text
        earlier = (self.db.query(CompanionMessage).options(selectinload(CompanionMessage.policy_decision))
                   .filter(CompanionMessage.conversation_id == conversation.id, CompanionMessage.id != member_message.id, CompanionMessage.role == "member")
                   .order_by(CompanionMessage.created_at.desc()).limit(3).all())
        said = [text]
        for before in earlier:
            if before.policy_decision is None or before.policy_decision.outcome != OUTCOME_ALLOW:
                break
            if _aware(member_message.created_at) - _aware(before.created_at) > ANSWER_WITHIN:
                break
            said.insert(0, before.content)
            if not follows_on(before.content):
                break       # the question all of them follow
        return " ".join(said)

    def _returning(self, principal: CurrentPrincipal, conversation: CompanionConversation) -> bool:
        return conversation.message_count > 0 or self.has_previous_conversations(principal)

    def _just_offered(self, conversation: CompanionConversation) -> list[str]:
        """What the last two replies had buttons for."""
        rows = (self.db.query(CompanionMessage.suggested_actions)
                .filter(CompanionMessage.conversation_id == conversation.id, CompanionMessage.role == "sprout")
                .order_by(CompanionMessage.created_at.desc()).limit(2).all())
        return [key for (actions,) in rows for action in actions or [] if (key := features.key_of(action))]

    def _withdrawn(self, earlier: list[CompanionMessage]) -> set[UUID]:
        """Replies written from a source that may not be used any more, and
        the reply after each, which may repeat it: said again from an earlier
        turn, withdrawn knowledge would still be an answer."""
        answered = [m.id for m in earlier if m.role == "sprout" and m.outcome == OUTCOME_ANSWERED]
        if not answered:
            return set()
        written_from = self.db.query(CompanionMessageSource.message_id, CompanionMessageSource.document_id).filter(CompanionMessageSource.message_id.in_(answered)).all()
        approved = self.knowledge.approved_documents({document for _, document in written_from})
        stale = {message for message, document in written_from if document not in approved}
        return {message for at, message in enumerate(answered) if message in stale or (at and answered[at - 1] in stale)}

    def _history(self, principal: CurrentPrincipal, conversation: CompanionConversation, member_message: CompanionMessage,
                 limit: int) -> tuple[list[tuple[str, str]], bool, bool]:
        """The turns before this one, whether any of them was written from the
        member's health information, and whether any was written from a
        document of the client's. With their Sprout choice off the first are
        left out: an answer Sprout gave yesterday is still their information in
        front of it today. What somebody said when they were not all right is
        never put in a prompt."""
        # Newest first, a page at a time, until `limit` turns are kept: the
        # same turns as reading the whole conversation, without reading it.
        # The policy decision comes with each page, not one query per message.
        base = (self.db.query(CompanionMessage)
                .options(selectinload(CompanionMessage.policy_decision))
                .filter(CompanionMessage.conversation_id == conversation.id, CompanionMessage.id != member_message.id,
                        CompanionMessage.role.in_(("member", "sprout")))
                .order_by(CompanionMessage.created_at.desc(), CompanionMessage.id.desc()))
        may_use: bool | None = None
        kept: list[CompanionMessage] = []
        offset = 0
        while len(kept) < limit:
            page = base.offset(offset).limit(HISTORY_PAGE).all()
            # A reply from knowledge that may not be used any more is not said
            # again from an earlier turn (nor the reply after it). Pages run
            # newest first; _withdrawn reads them oldest first.
            withdrawn = self._withdrawn(list(reversed(page)))
            for m in page:
                if m.id in withdrawn:
                    continue
                if m.from_records:
                    if may_use is None:
                        may_use = self.context_service.may_use(principal)
                    if not may_use:
                        continue
                if m.policy_decision is not None and m.policy_decision.outcome in (OUTCOME_ESCALATE, OUTCOME_SUPPORT):
                    continue
                kept.append(m)
                if len(kept) == limit:
                    break
            if len(page) < HISTORY_PAGE:
                break
            offset += HISTORY_PAGE
        kept.reverse()
        turns = [(m.role, as_written(m.content, principal.first_name) if m.role == "sprout" else m.content) for m in kept]
        if may_use is None and self._recalls_records(conversation, member_message):
            may_use = self.context_service.may_use(principal)
        return turns, any(m.from_records for m in kept), self._quotes_the_client(conversation, member_message, may_use is not False)

    def _recalls_records(self, conversation: CompanionConversation, member_message: CompanionMessage) -> bool:
        return self.db.query(CompanionMessage.id).filter(
            CompanionMessage.conversation_id == conversation.id, CompanionMessage.id != member_message.id,
            ~CompanionMessage.not_from_records()).first() is not None

    def _quotes_the_client(self, conversation: CompanionConversation, member_message: CompanionMessage, may_use: bool) -> bool:
        """A reply may repeat what it was written from, and the replies after
        it may repeat that: so the whole conversation is looked at, not only
        what still fits. Fixed words repeat nothing, whatever had been found.
        A source that is not known any more is taken to be the client's. A
        reply written from the member's records counts only while it may be
        used. One EXISTS over the conversation, not the conversation loaded."""
        replies = (self.db.query(CompanionMessageSource.id)
                   .join(CompanionMessage, CompanionMessage.id == CompanionMessageSource.message_id)
                   .outerjoin(KnowledgeSource, KnowledgeSource.id == CompanionMessageSource.source_id)
                   .filter(CompanionMessage.conversation_id == conversation.id, CompanionMessage.id != member_message.id,
                           CompanionMessage.role == "sprout", CompanionMessage.outcome == OUTCOME_ANSWERED,
                           or_(KnowledgeSource.id.is_(None), KnowledgeSource.is_synthetic.is_(False))))
        if not may_use:
            replies = replies.filter(CompanionMessage.not_from_records())
        return replies.first() is not None

    @staticmethod
    def _used(trace: CompanionTrace, response: LLMResponse) -> None:
        trace.latency_ms, trace.input_tokens, trace.output_tokens = response.latency_ms, response.input_tokens, response.output_tokens
        trace.backend, trace.thinking_tokens, trace.attempts = response.backend, response.thinking_tokens, response.attempts
        trace.estimated_cost_usd = response.estimated_cost_usd

    def _health_context(self, principal: CurrentPrincipal, decision: PolicyDecision, context: MemberContext, *, used: bool = False) -> str:
        if context.scopes or used:
            return HEALTH_USED
        if not decision.member_data_scopes:
            return HEALTH_NONE
        on = principal.member_id is not None and SproutPermissionService(self.db).personalizes(principal.member_id)
        return HEALTH_RESTRICTED if on else HEALTH_OFF

    def _store_reply(self, conversation: CompanionConversation, member_message: CompanionMessage, decision_row: CompanionPolicyDecision,
                     reply_text: str, outcome: str, passages: list[RetrievedChunk], extra: dict, trace: CompanionTrace) -> CompanionReply:
        now = datetime.now(timezone.utc)
        reply = CompanionMessage(
            conversation_id=conversation.id, role="sprout", content=reply_text, outcome=outcome, policy_decision_id=decision_row.id,
            provider=extra.get("provider"), model=extra.get("model"), latency_ms=extra.get("latency_ms"),
            input_tokens=extra.get("input_tokens"), output_tokens=extra.get("output_tokens"), safety_result=extra.get("safety_result"),
            context_scopes=extra.get("context_scopes", []), personal=bool(extra.get("personal")), suggested_actions=extra.get("actions", []), web_sources=extra.get("web_sources", []), trace_id=trace.trace_id, created_at=now,
        )
        self.db.add(reply)
        self.db.flush()
        for rank, chunk in enumerate(passages, start=1):
            self.db.add(CompanionMessageSource(message_id=reply.id, rank=rank, source_id=UUID(chunk.source_id),
                                               document_id=UUID(chunk.document_id), chunk_id=UUID(chunk.chunk_id),
                                               source_title=chunk.source_title, source_version=chunk.source_version, score=chunk.score))
        # Both turns, counted where the row is, whoever else is writing to it.
        conversation.message_count = CompanionConversation.message_count + 2
        conversation.last_message_at = now
        trace.message_id = str(reply.id)
        self.db.flush()
        self.db.refresh(conversation, ["message_count"])
        return CompanionReply(
            conversation_id=conversation.id, member_message_id=member_message.id, reply_message_id=reply.id, reply=reply_text,
            outcome=outcome, policy_outcome=decision_row.outcome, policy_category=decision_row.category,
            sources=[c.provenance() for c in passages], context_scopes=extra.get("context_scopes", []),
            provider=extra.get("provider"), model=extra.get("model"), safety_result=extra.get("safety_result"),
            trace_id=trace.trace_id, personalized=bool(extra.get("personalized")),
            health_context=extra.get("health_context", HEALTH_NONE), actions=extra.get("actions", []), web_sources=extra.get("web_sources", []),
            show_sources=self.options["show_sources"],
        )

    def _notify_admins(self, conversation: CompanionConversation, decision: PolicyDecision, decision_id: UUID) -> list[UUID]:
        """Everyone who can open the console now. Queued, not sent: the member
        is not kept waiting for a mail server, and a refused email is retried."""
        admins = self.db.query(UserAccount).filter(UserAccount.admin_access.is_(True), UserAccount.is_active.is_(True)).all()
        link = f"{self.runtime.settings.web_base_url}/admin/companion/conversations?conversation={conversation.id}"
        queued = []
        for admin in admins:
            rendered = templates.companion_escalation(admin.first_name, decision.category or "sensitive", link)
            try:
                outbox = self.notifications.queue(
                    "companion_escalation", to_email=admin.email, user=admin, subject=rendered.subject, text=rendered.text,
                    html=rendered.html, idempotency_key=f"escalation:{decision_id}:{admin.id}",
                    context={"conversation_id": str(conversation.id), "category": decision.category})
            except DuplicateNotification:
                continue
            queued.append(outbox.id)
        return queued

    # ---- feedback ---------------------------------------------------------------------------------
    def submit_feedback(self, principal: CurrentPrincipal, message_id: UUID, *, rating: str, reason: str | None, comment: str | None) -> CompanionFeedback:
        message = self.db.get(CompanionMessage, message_id)
        if message is None or message.role != "sprout":
            raise CompanionError(404, "Message not found.")
        conversation = self.db.get(CompanionConversation, message.conversation_id)
        if conversation is None or conversation.member_id != principal.member_id:
            raise CompanionError(404, "Message not found.")
        if rating not in ("helpful", "not_helpful"):
            raise CompanionError(422, "Rating must be helpful or not_helpful.")
        feedback = message.feedback
        if feedback is None:
            feedback = CompanionFeedback(message_id=message.id, conversation_id=conversation.id, member_id=principal.member_id, rating=rating)
            self.db.add(feedback)
        feedback.rating = rating
        feedback.reason = (reason or "").strip()[:48] or None
        feedback.comment = (comment or "").strip()[:1000] or None
        feedback.submitted_at = datetime.now(timezone.utc)
        self.db.flush()
        if message.trace_id:
            self.runtime.telemetry.record_feedback(message.trace_id, rating, session=self.db)
        return feedback
