"""LLMProvider: the only way Sprout reaches a language model.

The provider receives an `LLMRequest` that the application has already
assembled (policy-gated, retrieval-backed, privacy-filtered). It never sees
the database, a member identifier or a raw record.

- MockLLMProvider: deterministic, offline. Used by tests and by the default
  local stack.
- GroqLLMProvider: development only, active only when a key is explicitly
  configured. Model identifier is configuration, never hard-coded.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from app.usage import meter


class DataClassification(str, Enum):
    """What kind of person's data this prompt carries.

    This exists because inspecting the prompt is not good enough. The first
    version of the Gemini guard looked for a `## MEMBER CONTEXT` heading in
    the system prompt, which missed two real paths: the Personal Tip puts a
    member's summaries in the *user* message under no heading at all, and a
    member typing "my fasting glucose was 6.2, should I worry?" has put health
    information into a prompt whose context block reads "not available".

    A heading is a description of a prompt. This is a statement about whose
    data it is, decided from server state at the point the request is built,
    and it is what the providers enforce on.
    """

    #: No member is involved — an administrator evaluating wording, a
    #: self-test, a prompt built from approved knowledge alone.
    GENERAL = "general"
    #: A member, but a synthetic one: seeded demo accounts and disposable E2E
    #: identities. Safe to send to a development endpoint.
    SYNTHETIC_MEMBER = "synthetic_member"
    #: A real person's data. Never leaves through a developer credential, and
    #: reaches a production model only behind the explicit clearance gate.
    REAL_MEMBER = "real_member"


def classify_for(principal) -> DataClassification:
    """Derive the classification from trusted server state.

    `is_synthetic` is a column the seed sets; sign-up forbids unknown fields,
    so nothing a browser sends can reach it. A principal with no member is
    still treated as a real member when one is present at all — the
    conservative answer is the right default here.
    """
    if principal is None:
        return DataClassification.GENERAL
    return (DataClassification.SYNTHETIC_MEMBER if getattr(principal, "is_synthetic", False)
            else DataClassification.REAL_MEMBER)


@dataclass(frozen=True)
class LLMMessage:
    role: str  # system | user | assistant
    content: str


@dataclass(frozen=True)
class Picture:
    """A photo that goes with a prompt."""
    data: bytes = field(repr=False)
    content_type: str


@dataclass(frozen=True)
class LLMRequest:
    system: str
    messages: tuple[LLMMessage, ...]
    max_tokens: int = 400
    temperature: float = 0.3
    metadata: dict[str, str] = field(default_factory=dict)
    # Does it carry text from the client's own documents, rather than from the
    # synthetic ones? None means nobody said, and a development adapter then
    # looks for itself and assumes the worst.
    client_content: bool | None = field(default=None, kw_only=True)
    # The member's own meal photos, for a provider that can look at them
    # (Gemini). They belong to the last message; the prompt says what each is.
    pictures: tuple[Picture, ...] = field(default=(), kw_only=True, repr=False)
    # The shape the answer has to have (JSON Schema), for a provider that can be
    # held to one (Gemini). Another answers in words, and the caller copes.
    schema: dict | None = field(default=None, kw_only=True, repr=False)
    # Required and keyword-only: there is deliberately no default, so adding a
    # new caller is a decision about whose data it carries rather than an
    # omission that silently inherits the permissive answer.
    classification: DataClassification = field(kw_only=True)

    def as_payload(self) -> dict:
        """The exact material that would leave the trust boundary."""
        return {
            "system": self.system,
            "messages": [{"role": m.role, "content": m.content} for m in self.messages],
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "metadata": dict(self.metadata),
            "classification": self.classification.value,
            "pictures": len(self.pictures),
        }

    @property
    def carries_real_member_data(self) -> bool:
        return self.classification is DataClassification.REAL_MEMBER


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0
    finish_reason: str | None = None
    # Which door it went through, for a provider that has more than one.
    backend: str | None = None
    # Part of output_tokens: what the model spent thinking, which is billed.
    thinking_tokens: int | None = None
    attempts: int = 1
    estimated_cost_usd: float | None = None


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, request: LLMRequest) -> LLMResponse: ...

    def describe(self) -> dict[str, object]: ...


class ProviderNotConfigured(RuntimeError):
    """It cannot be used as it is set up. `category` is what telemetry records:
    a word of VEYE's, never the provider's own text."""
    category = "provider_not_configured"


class ProviderFailed(RuntimeError):
    """It is set up, and a call to it did not work."""
    category = "provider_error"
    # What it used all the same, with no text in it, where that is known.
    spent: "LLMResponse | None" = None


class MemberDataNotCleared(ProviderNotConfigured):
    """A real member's data would have reached an outside model that has not
    been cleared for it."""
    category = "member_data_not_cleared"


class ClientContentNotAllowed(ProviderNotConfigured):
    """Text from the client's own documents would have gone through a
    developer credential."""
    category = "client_content_not_allowed"


# What a prompt says where a member's own summaries would be, when there are none.
NO_MEMBER_CONTEXT = "(no member context permitted for this topic)"


def carries_passages(request: LLMRequest) -> bool:
    """Is there a passage of approved knowledge in this prompt? Read from the
    prompt, for a caller that did not say whose the passages are."""
    section = _section(request.system or "", "APPROVED KNOWLEDGE")
    return bool(section) and not section.lower().startswith("(none")


def carries_client_content(request: LLMRequest) -> bool:
    return request.client_content if request.client_content is not None else carries_passages(request)


def leaves_veye(provider) -> bool:
    """Does a prompt handed to this provider leave Veye? One that does not say
    is treated as one that does."""
    return bool(provider.describe().get("external", True))


MOCK_TIPS = (
    "Fill half of your lunch plate with vegetables today, and notice how steady your energy feels through the afternoon.",
    "Keep a glass of water beside you while you work this morning, and take a few sips each time you finish a task.",
    "After dinner tonight, take a ten-minute walk outside and let your meal settle before you sit down again.",
    "Put your phone in another room for the last half hour before bed, and give your mind a quiet way into sleep.",
    "Eat your next meal sitting down, without a screen, and put your fork down between bites.",
    "Stand up and stretch your arms over your head each time you get up from your desk today.",
    "Add a handful of leafy greens to your dinner tonight, so your plate feels brighter and more filling.",
    "Step outside for a few minutes of daylight this morning, and let your eyes rest on something far away.",
    "Swap one sweet drink today for water with a slice of lemon, and see how your afternoon goes.",
    "Take the stairs instead of the lift once today, and enjoy the small lift in your energy afterwards.",
    "Before your next meal, pause for three slow breaths so you sit down to eat feeling settled.",
    "Choose a piece of fruit for your afternoon snack today, and eat it slowly away from your desk.",
    "Set a gentle alarm to go to bed at the same time tonight, so your body learns its rhythm.",
    "Call or message a friend today just to say hello, and notice how connected the day feels.",
    "Fill your water bottle before you leave home, so a drink is always within reach while you are out.",
    "Spend a few quiet minutes tidying your kitchen tonight, so tomorrow starts with an easy, calm breakfast.",
)
# More stand-in tips than the service shows the model as recent (RECENT), so
# the mock always has a fresh one however many tips a database already holds.


MOCK_DAY = {"say": "Here is a day to start from. Change anything you like, or save it.", "wake": "07:00", "bed": "22:30", "avoid": [], "meals": [
    {"kind": "Breakfast", "size": "meal", "time": "", "foods": "egg whites with spinach, avocado and strawberries"},
    {"kind": "Lunch", "size": "meal", "time": "", "foods": "chicken breast, broccoli, chickpeas, olive oil"},
    {"kind": "Dinner", "size": "meal", "time": "", "foods": "salmon, asparagus, lentils, olive oil"}]}


class MockLLMProvider:
    """Deterministic stand-in. It composes an answer from the context it was
    handed — the retrieved passages and the structured summaries inside the
    request — and addresses the member through the personalization token,
    exactly as a real provider is instructed to."""

    name = "mock"
    model = "veye-mock-1"

    # The mock is a process-wide singleton and the deployed default, so what it
    # remembers for tests has to stop growing: every request carries a whole
    # prompt with a member's health summaries, and an unbounded list grew the
    # instance until it was killed. The newest ones are all a test reads.
    KEEP_REQUESTS = 100

    def __init__(self) -> None:
        self.requests: list[LLMRequest] = []

    @property
    def last_request(self) -> LLMRequest | None:
        return self.requests[-1] if self.requests else None

    def complete(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        self.requests.append(request)
        # Counted, so that the usage screen can be tried without a model. It
        # read nothing and cost nothing.
        meter.count(self.name, self.model, input_tokens=0, output_tokens=0, cost_usd=0.0)
        if len(self.requests) > self.KEEP_REQUESTS:
            del self.requests[: len(self.requests) - self.KEEP_REQUESTS]
        user_turn = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        if request.metadata.get("topic") == "daily_tip":
            # A stand-in tip: one of a few, never one the prompt lists as recent,
            # so the console's draft, publish and discard can be tried offline.
            text = next((t for t in MOCK_TIPS if t not in request.system), MOCK_TIPS[0])
            return LLMResponse(text=text, provider=self.name, model=self.model, input_tokens=max(1, len(request.system) // 4),
                               output_tokens=max(1, len(text) // 4), latency_ms=int((time.perf_counter() - started) * 1000),
                               finish_reason="stop")
        if request.schema:
            # A stand-in day of meals (planner.py), so that planning and saving
            # one can be tried offline: whatever is said, the whole day.
            return LLMResponse(text=json.dumps(MOCK_DAY), provider=self.name, model=self.model, input_tokens=max(1, len(request.system) // 4),
                               output_tokens=120, latency_ms=int((time.perf_counter() - started) * 1000), finish_reason="stop")
        passages = _section(request.system, "APPROVED KNOWLEDGE")
        context = _section(request.system, "MEMBER CONTEXT")
        parts = ["Hey {{MEMBER_FIRST_NAME}}, here is what I can share."]
        first_passage = _first_passage(passages)
        if first_passage:
            parts.append(first_passage)
        summary = _context_sentence(context)
        if summary:
            parts.append(summary)
        if not first_passage and not summary:
            parts.append("I do not have an approved Veye source for that yet, so I would rather not guess.")
        parts.append("Would you like to look at this together in My Progress?")
        text = " ".join(parts)
        latency = int((time.perf_counter() - started) * 1000)
        prompt_chars = len(request.system) + sum(len(m.content) for m in request.messages) + len(user_turn)
        return LLMResponse(text=text, provider=self.name, model=self.model, input_tokens=max(1, prompt_chars // 4),
                           output_tokens=max(1, len(text) // 4), latency_ms=latency, finish_reason="stop")

    def describe(self) -> dict[str, object]:
        return {"provider": self.name, "model": self.model, "configured": True, "external": False}


class GroqLLMProvider:
    """Development-only Groq adapter. Imported lazily so the package is optional."""

    name = "groq"

    def __init__(self, api_key: str, model: str, timeout_seconds: float = 30.0) -> None:
        if not api_key:
            raise ProviderNotConfigured("VEYE_GROQ_API_KEY is not set.")
        try:
            from groq import Groq
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise ProviderNotConfigured("The 'groq' package is not installed (pip install 'veye-api[ai]').") from exc
        self.model = model
        self._client = Groq(api_key=api_key, timeout=timeout_seconds)

    def complete(self, request: LLMRequest) -> LLMResponse:
        if request.carries_real_member_data:
            raise ProviderNotConfigured("This development adapter only takes synthetic members' conversations.")
        if carries_client_content(request):
            raise ClientContentNotAllowed("This development adapter only takes passages from synthetic documents.")
        started = time.perf_counter()
        messages = [{"role": "system", "content": request.system}]
        messages += [{"role": m.role, "content": m.content} for m in request.messages]
        try:
            completion = self._client.chat.completions.create(
                model=self.model, messages=messages,  # type: ignore[arg-type]  # plain role and content, as the SDK takes them
                max_tokens=request.max_tokens, temperature=request.temperature,
            )
        except Exception:
            meter.count(self.name, self.model, input_tokens=None, output_tokens=None, cost_usd=None, failed=True)
            raise
        usage = getattr(completion, "usage", None)
        # VEYE holds no prices of Groq's, so what it cost is not known.
        meter.count(self.name, self.model, input_tokens=getattr(usage, "prompt_tokens", None), output_tokens=getattr(usage, "completion_tokens", None), cost_usd=None)
        choice = completion.choices[0]
        return LLMResponse(
            text=(choice.message.content or "").strip(), provider=self.name, model=getattr(completion, "model", self.model),
            input_tokens=getattr(usage, "prompt_tokens", None), output_tokens=getattr(usage, "completion_tokens", None),
            latency_ms=int((time.perf_counter() - started) * 1000), finish_reason=getattr(choice, "finish_reason", None),
        )

    def describe(self) -> dict[str, object]:
        return {"provider": self.name, "model": self.model, "configured": True, "external": True}


class UnconfiguredLLMProvider:
    """Explicit absence: the API boots, the Companion reports that no provider
    is available instead of inventing an answer."""

    name = "unconfigured"
    model = "none"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise ProviderNotConfigured(self.reason)

    def describe(self) -> dict[str, object]:
        return {"provider": self.name, "model": None, "configured": False, "external": False, "reason": self.reason}


def build_llm_provider(kind: str, *, groq_api_key: str | None, groq_model: str, timeout_seconds: float,
                       gemini: dict | None = None) -> LLMProvider:
    """`kind` is the provider that was asked for. Which credentials happen to
    be present decides nothing."""
    if kind == "mock":
        return MockLLMProvider()
    if kind == "gemini":
        from app.companion.providers.gemini import GeminiLLMProvider

        try:
            return GeminiLLMProvider(timeout_seconds=timeout_seconds, **{"backend": "", **(gemini or {})})
        except ProviderNotConfigured as exc:
            # The API still boots and the Companion reports the absence rather
            # than a misconfigured deployment answering members anyway.
            return UnconfiguredLLMProvider(str(exc))
    if kind == "groq":
        try:
            return GroqLLMProvider(groq_api_key or "", groq_model, timeout_seconds)
        except ProviderNotConfigured as exc:
            return UnconfiguredLLMProvider(str(exc))
    return UnconfiguredLLMProvider(f"Unknown LLM provider '{kind}'.")


# ---- mock helpers ---------------------------------------------------------------------
_SECTION_RE = re.compile(r"^## (?P<name>[A-Z ]+)\n(?P<body>.*?)(?=^## |\Z)", re.S | re.M)


def _section(system: str, name: str) -> str:
    for match in _SECTION_RE.finditer(system):
        if match.group("name").strip() == name:
            return match.group("body").strip()
    return ""


def _first_passage(passages: str) -> str:
    for line in passages.splitlines():
        line = line.strip()
        if not line or line.startswith("[") and line.endswith("]"):
            continue
        if line.lower().startswith("(none"):
            return ""
        sentences = re.split(r"(?<=[.!?])\s+", line)
        return " ".join(sentences[:2]).strip()
    return ""


def _context_sentence(context: str) -> str:
    for line in context.splitlines():
        line = line.strip()
        if line.startswith("- health_number:") and "not available" not in line:
            return "From your saved results: " + line.split(":", 1)[1].strip()
    for line in context.splitlines():
        line = line.strip()
        if line.startswith("- ") and "not available" not in line:
            return "From your saved results: " + line[2:].split(":", 1)[-1].strip()
    return ""
