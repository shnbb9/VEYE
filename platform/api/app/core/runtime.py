"""Process-wide provider wiring built from settings.

Everything replaceable (authentication provider, email transport, LLM,
embeddings, object store, telemetry exporters) is constructed here once and
handed to request handlers through dependencies. Tests swap individual
providers with `configure_runtime`."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Callable

from app.auth.identity import IdentityVerifier, build_identity_verifier
from app.auth.provider import DevelopmentSessionAuthProvider
from app.companion.providers.embeddings import EmbeddingProvider, build_embedding_provider
from app.companion.providers.llm import LLMProvider, build_llm_provider
from app.core.config import Settings, reveal, settings
from app.human_check.verifier import HumanVerifier, build_human_verifier
from app.knowledge.object_store import KnowledgeObjectStore, build_object_store
from app.notifications import templates
from app.notifications.email import EmailProvider, build_email_provider
from app.observability.telemetry import DatabaseTraceExporter, TelemetryExporter, TelemetryRecorder
from app.storage.object_storage import ObjectStorage, build_media_storage

log = logging.getLogger("veye.runtime")


@dataclass
class Runtime:
    settings: Settings
    auth_provider: DevelopmentSessionAuthProvider
    # Sessions stay VEYE's whichever way the person authenticated; this is the
    # verifier for Identity Platform tokens, and None for the development
    # provider, which has no token to verify.
    identity: IdentityVerifier | None
    email: EmailProvider
    llm: LLMProvider
    embeddings: EmbeddingProvider
    object_store: KnowledgeObjectStore
    media_store: ObjectStorage
    telemetry: TelemetryRecorder
    langfuse_status: str
    # The Daily Health tip's writer; None means it asks `llm`.
    tip_llm: LLMProvider | None = None
    # The "are you human" check on the public forms; None is off.
    human: HumanVerifier | None = None
    # "Now", for the rules whose correctness is about time — retention expiry,
    # token lifetimes. Real UTC time in every deployment; tests replace it to
    # walk a record past its expiry without waiting fifteen days.
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


_runtime: Runtime | None = None


def build_tip_llm(config: Settings) -> LLMProvider | None:
    """The Daily Health tip's own writer, or None to ask the Companion's.

    The developer key is refused on a hosted deployment, and stays refused for
    Sprout; VEYE_DAILY_TIP_HOSTED_DEVELOPER_KEY lets this one general sentence,
    which never carries anybody's data, use it there."""
    if config.daily_tip_provider == "gemini-developer":
        return build_llm_provider("gemini", groq_api_key=None, groq_model="", timeout_seconds=config.llm_timeout_seconds,
                                  gemini={"backend": "developer", "project": "", "location": "", "model": config.daily_tip_model,
                                          "api_key": reveal(config.gemini_api_key),
                                          "local": config.is_local or config.daily_tip_hosted_developer_key,
                                          "member_data_cleared": False})
    if config.daily_tip_provider != "companion":
        log.warning("VEYE_DAILY_TIP_PROVIDER=%s is not known; the daily tip asks the Companion's provider", config.daily_tip_provider)
    return None


def build_sprout_llm(config: Settings) -> LLMProvider:
    """Sprout's provider. The developer key leaves a laptop only for the
    staging service (Settings.sprout_on_staging_key, owner 24 Dec 2026)."""
    return build_llm_provider(config.llm_provider, groq_api_key=reveal(config.groq_api_key), groq_model=config.groq_model,
                              timeout_seconds=config.llm_timeout_seconds,
                              gemini={"backend": config.gemini_backend, "project": config.gcp_project or "",
                                      "location": config.gcp_location, "model": config.gemini_model,
                                      "api_key": reveal(config.gemini_api_key),
                                      "local": config.is_local or config.sprout_on_staging_key,
                                      "staging_test": config.sprout_on_staging_key,
                                      "member_data_cleared": config.gemini_member_data_cleared})


def build_runtime(config: Settings | None = None) -> Runtime:
    from app.db.session import SessionLocal

    config = config or settings
    # Two authentication providers, one session layer. Identity Platform proves
    # who the person is; the sessions, the portal cookies and every
    # authorization decision below stay exactly where they were.
    identity = build_identity_verifier(config)
    auth_provider = DevelopmentSessionAuthProvider(
        cookie_names={"member": config.member_cookie, "admin": config.admin_cookie},
        session_hours=config.session_hours, remember_days=config.session_remember_days,
    )
    email = build_email_provider(config.email_provider, host=config.smtp_host, port=config.smtp_port, sender=config.email_from,
                                 production=config.is_production, tls_mode=config.smtp_tls_mode, username=config.smtp_username,
                                 password=config.smtp_password, timeout=config.smtp_timeout_seconds,
                                 reply_to=config.email_reply_to)
    # The two deployment facts every message carries: where it really came
    # from, and whether replying reaches anybody.
    templates.configure(environment=config.environment, reply_to=config.email_reply_to)
    llm = build_sprout_llm(config)
    tip_llm = build_tip_llm(config)
    embeddings = build_embedding_provider(config.embedding_provider,
                                          dimensions=config.embedding_dimensions, settings=config)
    object_store = build_object_store(config.knowledge_object_store, local_root=config.knowledge_object_root,
                                      bucket=config.knowledge_bucket, prefix=config.knowledge_object_prefix)
    media_store = build_media_storage(config.media_object_store, local_root=config.media_object_root,
                                      bucket=config.media_bucket, prefix=config.media_object_prefix)

    exporters: list[TelemetryExporter] = [DatabaseTraceExporter(SessionLocal)]
    langfuse_status = "disabled"
    if config.langfuse_enabled:
        from app.observability.langfuse_exporter import LangfuseTraceExporter

        exporter = LangfuseTraceExporter.build(public_key=config.langfuse_public_key, secret_key=reveal(config.langfuse_secret_key),
                                               base_url=config.langfuse_base_url, environment=config.environment)
        if exporter is not None:
            exporters.append(exporter)
            langfuse_status = "enabled"
        else:
            langfuse_status = "enabled-but-unavailable"
    telemetry = TelemetryRecorder(exporters, pseudonym_key=reveal(config.telemetry_pseudonym_key) or "", environment=config.environment,
                                  # A prompt holds what members wrote: kept on somebody's own machine only.
                                  capture_content=config.ai_telemetry_capture_content and config.is_local)
    return Runtime(settings=config, auth_provider=auth_provider, identity=identity, email=email, llm=llm, embeddings=embeddings,
                   object_store=object_store, media_store=media_store, telemetry=telemetry, langfuse_status=langfuse_status,
                   tip_llm=tip_llm, human=build_human_verifier(config))


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = build_runtime()
    return _runtime


def configure_runtime(**overrides) -> Runtime:
    """Replace selected providers (tests). Unknown fields are rejected."""
    global _runtime
    base = get_runtime()
    _runtime = replace(base, **overrides)
    return _runtime


def reset_runtime() -> None:
    global _runtime
    _runtime = None
