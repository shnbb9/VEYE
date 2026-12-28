"""Does the AI behind Sprout work, and if not, whose is it to put right?

"Configured" was all the console could say, and it is the least of it: a key
can be present and wrong, a model reachable and the index empty. These are the
steps between a setting and an answer, each asked on its own, with questions
VEYE wrote (knowledge/samples.py) and nothing of anybody's. The result is an
audit entry, so the page can say when it last worked and who asked.

What a provider answered is never shown or kept: a word of VEYE's for the kind
of failure, and what to do about it. No key is read here."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.admin.models import AdminAuditEntry
from app.companion.context import MemberContext
from app.companion.policy import PolicyEngine
from app.companion.privacy import OutboundPrivacyFilter
from app.companion.prompt import PromptBuilder
from app.companion.providers.llm import DataClassification, LLMMessage, LLMRequest, leaves_veye
from app.companion.safety import OutputSafety
from app.companion.settings import get_or_create_settings
from app.core.runtime import Runtime
from app.knowledge.samples import SAMPLE_QUESTIONS
from app.knowledge.service import IndexNotReady, KnowledgeService
from app.observability.masking import KnownIdentifiers
from app.usage import meter

TESTED = "ai_provider.tested"
# Two people pressing the button, or one pressing it twice, is one test.
NOT_AGAIN_FOR = timedelta(seconds=20)

PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"

# Shown for a check: what it is, in the console's words.
STEPS = {
    "embeddings": "Embeddings: turn a question into something that can be searched with",
    "index": "Knowledge index: every active source is indexed for this search",
    "retrieval": "Retrieval: find an approved passage for a sample question",
    "generation": "Language model: write a reply to a sample question",
    "end_to_end": "End to end: answer from an approved passage and pass the safety check",
}

# category: what happened, and who can put it right.
MEANS = {
    "provider_not_configured": "It is not set up in this environment. Ask your technical team to check the AI settings on the server.",
    "provider_auth": "The provider did not accept this environment's credentials. The key or the service account needs checking on the server.",
    "provider_permission": "The credentials were accepted, and are not allowed to use this model. The service account needs the Vertex AI User role, or the API is not enabled.",
    "provider_model": "The provider does not offer this model here. The model name or the location needs checking on the server.",
    "provider_quota": "The provider's quota for this project is used up. It has to be raised, or billing checked, in the provider's own console.",
    "provider_rate_limited": "Too many requests in a short time. Wait a minute and test again.",
    "provider_timeout": "The provider did not answer in time. Test again in a moment.",
    "provider_unavailable": "The provider could not be reached. Test again in a moment; if it goes on, check the provider's status page.",
    "provider_refused": "The provider was reached and gave no usable answer. Test again; if it goes on, tell your technical team.",
    "provider_cut_short": "The model stopped before it had finished its answer. Test again.",
    "provider_budget": "This environment's own limit on calls for the hour is used up. It clears by itself.",
    "provider_error": "The provider answered with an error that is not one of the usual ones. Tell your technical team when you tested.",
    "member_data_not_cleared": "This environment is not cleared to send member data to the provider, so it was not sent.",
    "client_content_not_allowed": "The approved sources are Veye's own documents, and a developer key may only be used with made-up ones, so nothing was sent.",
    "index_not_ready": "An active source has not been indexed for the search this environment uses. Open Knowledge Sources and choose Index.",
    "index_width": "The database column and the embedding size do not match. This needs your technical team.",
    "nothing_found": "The search worked and found no approved passage for the sample question. Check that a source about the Health Number is active.",
    "blocked_by_safety": "The model answered, and the safety check would not show the answer. Test again; if it goes on, tell your technical team.",
}


@dataclass
class Check:
    key: str
    status: str
    category: str | None = None
    latency_ms: int | None = None
    # A stand-in inside VEYE answered: nothing outside was contacted.
    simulated: bool = False

    def as_dict(self) -> dict:
        return {"key": self.key, "status": self.status, "category": self.category, "latency_ms": self.latency_ms, "simulated": self.simulated}


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    fingerprint: str = ""

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.status == PASSED for c in self.checks)

    @property
    def simulated(self) -> bool:
        return any(c.simulated for c in self.checks)

    def details(self) -> dict:
        return {"checks": [c.as_dict() for c in self.checks], "passed": self.passed, "simulated": self.simulated, "configuration": self.fingerprint}


def configuration(runtime: Runtime) -> str:
    """Changes when what would be tested does. Of names only: no credential
    goes into it, so a key that was replaced is not noticed."""
    llm, embeddings = runtime.llm.describe(), runtime.embeddings.describe()
    named = [str(described.get(name)) for described in (llm, embeddings) for name in ("provider", "model", "backend", "project", "location", "index", "configured")]
    return hashlib.sha256("|".join(named).encode()).hexdigest()[:16]


def _timed(check: Check, ask) -> object | None:
    started = time.perf_counter()
    try:
        with meter.counted_as(meter.PROVIDER_TEST):
            answer = ask()
    except Exception as exc:  # whatever it is, the page says which kind
        check.status, check.category = FAILED, getattr(exc, "category", "provider_error")
        answer = None
    else:
        check.status = PASSED
    check.latency_ms = int((time.perf_counter() - started) * 1000)
    return answer


def run(db: Session, runtime: Runtime) -> Report:
    service = KnowledgeService(db, runtime.object_store, runtime.embeddings)
    question = SAMPLE_QUESTIONS["health_number"]
    written, found = not leaves_veye(runtime.llm), not leaves_veye(runtime.embeddings)
    checks = {key: Check(key, SKIPPED, simulated=written if key == "generation" else found if key != "end_to_end" else written or found) for key in STEPS}
    checks["index"].simulated = False       # the index is the real one, whoever embeds
    db.commit()     # nothing is held while a provider is waited for

    _timed(checks["embeddings"], lambda: runtime.embeddings.embed([question], purpose="query", classification=DataClassification.GENERAL, client_content=False))

    def ready():
        missing = service.not_searchable()
        if missing:
            raise IndexNotReady(runtime.embeddings.index, missing)
        service._require_width()

    _timed(checks["index"], ready)
    passages = None
    if checks["embeddings"].status == PASSED and checks["index"].status == PASSED:
        passages = _timed(checks["retrieval"], lambda: service.search(question, scopes=["health_number", "help"], limit=2, classification=DataClassification.GENERAL,
                                                                    before_leaving=db.commit, only_used=True))
        if checks["retrieval"].status == PASSED and not passages:
            checks["retrieval"].status, checks["retrieval"].category = FAILED, "nothing_found"
    db.commit()
    _timed(checks["generation"], lambda: runtime.llm.complete(LLMRequest(
        system="You are being tested. Answer the question in one short sentence.", messages=(LLMMessage(role="user", content="What colour is a ripe lemon?"),),
        max_tokens=60, classification=DataClassification.GENERAL, client_content=False, metadata={"purpose": "provider_test"})))
    if checks["generation"].status == PASSED and passages:
        settings = get_or_create_settings(db)

        def whole():
            request = PromptBuilder(companion_name=settings.name).build(
                decision=PolicyEngine(settings.policy).evaluate(question), passages=passages, context=MemberContext(scopes=()), history=[], message=question,
                classification=DataClassification.GENERAL)
            request, _ = OutboundPrivacyFilter(KnownIdentifiers(names=(), emails=(), ids=())).filter_request(request)
            db.commit()
            return OutputSafety(safe_response="", fallback="").check(runtime.llm.complete(request).text)

        checked = _timed(checks["end_to_end"], whole)
        if checked is not None and checked.result.startswith("blocked"):
            checks["end_to_end"].status, checks["end_to_end"].category = FAILED, "blocked_by_safety"
    return Report(list(checks.values()), configuration(runtime))


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def just_tested(db: Session) -> int | None:
    """Seconds to wait, if somebody has only just tested."""
    row = db.query(AdminAuditEntry.created_at).filter(AdminAuditEntry.action == TESTED).order_by(AdminAuditEntry.created_at.desc()).first()
    left = (_aware(row.created_at) + NOT_AGAIN_FOR - datetime.now(timezone.utc)).total_seconds() if row is not None else 0
    return max(1, int(left)) if left > 0 else None


def history(db: Session, runtime: Runtime) -> dict:
    """The last test and the last one that passed, of what is configured now."""
    now = configuration(runtime)
    rows = (db.query(AdminAuditEntry).filter(AdminAuditEntry.action == TESTED).order_by(AdminAuditEntry.created_at.desc()).limit(50).all())
    rows = [row for row in rows if (row.details or {}).get("configuration") == now and row.details.get("checks")]
    last, success = next(iter(rows), None), next((row for row in rows if row.details.get("passed")), None)
    return {"last": shown(last.details, at=_aware(last.created_at), by=last.actor_name) if last else None, "last_success_at": _aware(success.created_at) if success else None}


def shown(details: dict, *, at: datetime, by: str) -> dict:
    return {"at": at, "by": by, "passed": bool(details.get("passed")), "simulated": bool(details.get("simulated")),
            "checks": [{**check, "label": STEPS[check["key"]], "explanation": MEANS.get(check.get("category") or "", MEANS["provider_error"]) if check["status"] == FAILED else None}
                       for check in details.get("checks", []) if check.get("key") in STEPS]}


# One word for the top of the page.
SIMULATED, NOT_SET_UP, UNTESTED, WORKING, FAILING = "simulated", "not_set_up", "untested", "working", "failing"
SAYS = {
    SIMULATED: "Built-in stand-ins are in use. Sprout's replies here are not written by an AI model, and nothing leaves Veye.",
    NOT_SET_UP: "The AI provider is not set up in this environment, so Sprout cannot answer.",
    UNTESTED: "The AI provider is set up. Nobody has tested it since it was set up this way.",
    WORKING: "The AI provider passed every check the last time it was tested.",
    FAILING: "The AI provider failed a check the last time it was tested.",
}


def readiness(db: Session, runtime: Runtime) -> dict:
    past = history(db, runtime)
    if not runtime.llm.describe().get("configured") or not runtime.embeddings.describe().get("configured"):
        state = NOT_SET_UP
    elif past["last"] is not None and not past["last"]["passed"]:
        state = FAILING
    elif not leaves_veye(runtime.llm):
        state = SIMULATED
    else:
        state = WORKING if past["last"] is not None else UNTESTED
    return {"state": state, "says": SAYS[state], "partly_simulated": leaves_veye(runtime.llm) != leaves_veye(runtime.embeddings), **past}
