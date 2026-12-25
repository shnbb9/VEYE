"""Admin Knowledge Sources: real persistence for the source lifecycle."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.admin.audit import record_audit
from app.admin.schemas import (
    DiagnosticHitOut,
    DocumentOut,
    KnowledgeOptionsOut,
    KnowledgeSourceInput,
    KnowledgeSourceOut,
    PassageOut,
    PassagesOut,
    SourceTestIn,
)
from app.auth.principal import CurrentPrincipal, require_admin
from app.core.runtime import Runtime, get_runtime
from app.db.session import get_db
from app.knowledge.models import SCOPES, SOURCE_STATUSES, SOURCE_TYPES, KnowledgeDocument, KnowledgeSource
from app.knowledge.extract import PARTLY_READ
from app.knowledge.service import MOST_BYTES, READS_LIKE_INSTRUCTIONS, SEARCH_FAILED, KnowledgeError, KnowledgeService, RetrievedChunk, SourceState
from app.seed.qa_fixtures import TITLE_PREFIX, is_fixture

router = APIRouter(prefix="/api/v1/admin/companion/knowledge-sources", tags=["admin-knowledge"], dependencies=[Depends(require_admin)])


def get_knowledge_service(db: Session = Depends(get_db), runtime: Runtime = Depends(get_runtime)) -> KnowledgeService:
    return KnowledgeService(db, runtime.object_store, runtime.embeddings)


def document_out(document: KnowledgeDocument) -> DocumentOut:
    return DocumentOut(id=document.id, source_version=document.source_version, filename=document.filename,
                       content_type=document.content_type, byte_size=document.byte_size, sha256=document.sha256,
                       is_current=document.is_current, ingestion_status=document.ingestion_status,
                       ingestion_error=document.ingestion_error, extraction_note=document.extraction_note,
                       needs_checking=bool(document.extraction_note) and (document.extraction_note.startswith(PARTLY_READ)
                                                                         or READS_LIKE_INSTRUCTIONS in document.extraction_note),
                       chunk_count=document.chunk_count,
                       ingested_at=document.ingested_at, created_at=document.created_at)


def source_out(source: KnowledgeSource, storage: str, state: SourceState, *, with_documents: bool = False) -> KnowledgeSourceOut:
    current = source.current_document
    newest = source.documents[0] if source.documents else None      # newest first
    return KnowledgeSourceOut(
        id=source.id, title=source.title, type=source.type, scope_key=source.scope_key,
        scope_label=SCOPES.get(source.scope_key, source.scope_key), description=source.description,
        reference_label=source.reference_label, status=source.status, version=source.version, approved_by=source.approved_by,
        approved_at=source.approved_at, effective_date=source.effective_date, is_synthetic=source.is_synthetic,
        retrievable=state.answering, availability=state.availability, availability_note=state.explanation,
        index_ready=state.index_ready, indexed_at=state.indexed_at,
        failed_upload=document_out(newest) if newest is not None and not newest.is_current and newest.ingestion_status == "failed" else None,
        created_at=source.created_at, updated_at=source.updated_at, archived_at=source.archived_at,
        current_document=document_out(current) if current else None,
        documents=[document_out(d) for d in source.documents] if with_documents else [], storage=storage,
    )


def one_out(service: KnowledgeService, source: KnowledgeSource) -> KnowledgeSourceOut:
    return source_out(source, service.object_store.name, service.states([source])[source.id], with_documents=True)


def hit_out(hit: RetrievedChunk) -> DiagnosticHitOut:
    why = None if hit.used else "Too far from the question" if not hit.near_enough else "Says the same as a nearer passage"
    return DiagnosticHitOut(source_id=hit.source_id, document_id=hit.document_id, chunk_id=hit.chunk_id, title=hit.source_title,
                            source_version=hit.source_version, scope_key=hit.scope_key, heading=hit.heading, score=round(hit.score, 4),
                            excerpt=hit.text[:280], used=hit.used, why_not=why)


def _raise(exc: KnowledgeError):
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/options", response_model=KnowledgeOptionsOut)
def options() -> KnowledgeOptionsOut:
    return KnowledgeOptionsOut(types=list(SOURCE_TYPES), scopes=dict(SCOPES), statuses=list(SOURCE_STATUSES))


@router.get("", response_model=list[KnowledgeSourceOut])
def list_sources(service: KnowledgeService = Depends(get_knowledge_service)) -> list[KnowledgeSourceOut]:
    sources = service.list_sources()
    states = service.states(sources)
    return [source_out(s, service.object_store.name, states[s.id]) for s in sources]


@router.post("", response_model=KnowledgeSourceOut, status_code=201)
def create_source(payload: KnowledgeSourceInput, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
                  service: KnowledgeService = Depends(get_knowledge_service)) -> KnowledgeSourceOut:
    try:
        source = service.create_source(title=payload.title, type=payload.type, scope_key=payload.scope_key, description=payload.description,
                                       reference_label=payload.reference_label, effective_date=payload.effective_date, synthetic=False)
    except KnowledgeError as exc:
        _raise(exc)
    record_audit(db, principal, "knowledge_source.created", "knowledge_source", str(source.id), {"title": source.title})
    db.commit()
    db.refresh(source)
    return one_out(service, source)


@router.get("/{source_id}", response_model=KnowledgeSourceOut)
def get_source(source_id: UUID, service: KnowledgeService = Depends(get_knowledge_service)) -> KnowledgeSourceOut:
    try:
        source = service.get_source(source_id)
    except KnowledgeError as exc:
        _raise(exc)
    return one_out(service, source)


@router.put("/{source_id}", response_model=KnowledgeSourceOut)
def update_source(source_id: UUID, payload: KnowledgeSourceInput, principal: CurrentPrincipal = Depends(require_admin),
                  db: Session = Depends(get_db), service: KnowledgeService = Depends(get_knowledge_service)) -> KnowledgeSourceOut:
    try:
        source = service.update_source(service.get_source(source_id), title=payload.title, type=payload.type, scope_key=payload.scope_key,
                                       description=payload.description, reference_label=payload.reference_label, effective_date=payload.effective_date)
    except KnowledgeError as exc:
        _raise(exc)
    record_audit(db, principal, "knowledge_source.updated", "knowledge_source", str(source.id), {"title": source.title})
    db.commit()
    db.refresh(source)
    return one_out(service, source)


@router.post("/{source_id}/document", response_model=KnowledgeSourceOut, status_code=201)
def attach_document(source_id: UUID, file: UploadFile = File(...), principal: CurrentPrincipal = Depends(require_admin),
                    db: Session = Depends(get_db), service: KnowledgeService = Depends(get_knowledge_service),
                    runtime: Runtime = Depends(get_runtime)) -> KnowledgeSourceOut:
    # Not `async`: an outside provider is waited for, and everybody else on this
    # server would wait with it.
    data = file.file.read(MOST_BYTES + 1)
    try:
        source = service.get_source(source_id)
        # Whose document it is: the client's, unless this is a test stack and
        # the bytes are one of the documents VEYE made up for testing.
        made_up = runtime.settings.accepts_qa_fixtures and source.title.startswith(TITLE_PREFIX) and is_fixture(data)
        document = service.attach_document(source, filename=file.filename or "document.txt",
                                           content_type=file.content_type or "application/octet-stream", data=data,
                                           synthetic=made_up, begins_synthetic=made_up)
    except KnowledgeError as exc:
        db.rollback()
        _raise(exc)
    record_audit(db, principal, "knowledge_document.attached", "knowledge_source", str(source.id),
                 {"filename": document.filename, "version": document.source_version, "ingestion_status": document.ingestion_status,
                  "storage": runtime.object_store.name})
    db.commit()
    db.refresh(source)
    return one_out(service, source)


@router.get("/{source_id}/passages", response_model=PassagesOut)
def source_passages(source_id: UUID, service: KnowledgeService = Depends(get_knowledge_service)) -> PassagesOut:
    """What was read out of the document, before anybody approves it."""
    try:
        source = service.get_source(source_id)
        passages = service.passages(source)
    except KnowledgeError as exc:
        _raise(exc)
    document = source.current_document
    return PassagesOut(source_id=source.id, version=source.version, filename=document.filename if document else None,
                       note=document.extraction_note if document else None, total=len(passages),
                       passages=[PassageOut(ordinal=p.ordinal, heading=p.heading, text=p.text) for p in passages[:200]])


@router.post("/{source_id}/index", response_model=KnowledgeSourceOut)
def index_source(source_id: UUID, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
                 service: KnowledgeService = Depends(get_knowledge_service)) -> KnowledgeSourceOut:
    """Write one source into the index searched today, beside any other it is
    in. Everything at once is the reindex-knowledge job's work."""
    try:
        source = service.get_source(source_id)
        written = service.reindex_source(source)
    except KnowledgeError as exc:
        db.rollback()
        _raise(exc)
    if written:
        record_audit(db, principal, "knowledge_source.indexed", "knowledge_source", str(source.id),
                     {"title": source.title, "index": service.embeddings.index, "passages": written})
    db.commit()
    db.refresh(source)
    return one_out(service, source)


@router.post("/{source_id}/test", response_model=list[DiagnosticHitOut])
def test_source(source_id: UUID, payload: SourceTestIn, service: KnowledgeService = Depends(get_knowledge_service)) -> list[DiagnosticHitOut]:
    """What this source would give Sprout for a question, active or not. What
    was typed is treated as a member's words, as in Retrieval Diagnostics."""
    try:
        return [hit_out(h) for h in service.search_source(service.get_source(source_id), payload.query)]
    except SEARCH_FAILED as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except KnowledgeError as exc:
        _raise(exc)


def _transition(action: str):
    def handler(source_id: UUID, principal: CurrentPrincipal = Depends(require_admin), db: Session = Depends(get_db),
                service: KnowledgeService = Depends(get_knowledge_service)) -> KnowledgeSourceOut:
        try:
            source = service.get_source(source_id)
            if action == "activate":
                service.activate(source, approved_by=principal.display_name)
            elif action == "deactivate":
                service.deactivate(source)
            elif action == "archive":
                service.archive(source)
            else:
                service.restore(source)
        except KnowledgeError as exc:
            db.rollback()
            _raise(exc)
        record_audit(db, principal, f"knowledge_source.{action}d", "knowledge_source", str(source.id),
                     {"title": source.title, "status": source.status, "version": source.version})
        db.commit()
        db.refresh(source)
        return one_out(service, source)

    handler.__name__ = f"{action}_source"
    return handler


for _action in ("activate", "deactivate", "archive", "restore"):
    router.add_api_route(f"/{{source_id}}/{_action}", _transition(_action), methods=["POST"], response_model=KnowledgeSourceOut)
