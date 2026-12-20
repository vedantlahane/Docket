"""Policy management and FAISS vector indexing/search endpoints."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import LLMProvider
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_embedder,
    get_ingestion_pipeline,
    get_llm,
    get_queue,
    get_storage,
    get_vector_store,
    require_roles,
)
from backend.app.core.config import Settings
from backend.app.db.models import Policy, PolicyChunk, User
from backend.app.ingestion.pipeline import PolicyIngestionPipeline
from backend.app.schemas.common import UserRole
from backend.app.schemas.config_compiler import ConfigProposalOut, ProposalCompileIn
from backend.app.schemas.policy import (
    PolicyChunkOut,
    PolicyDeleteOut,
    PolicyIndexChunksIn,
    PolicyIngestionResultOut,
    PolicyOut,
    PolicySearchIn,
    PolicySearchOut,
)
from backend.app.services.config_compiler_service import ConfigCompilerService
from backend.app.services.policy_service import PolicyService

router = APIRouter(prefix="/policies", tags=["Policies & FAISS RAG"])


@router.post("", response_model=PolicyOut, status_code=status.HTTP_201_CREATED)
async def upload_policy(
    title: str = Form(..., min_length=2, max_length=200),
    category: str = Form(..., min_length=1, max_length=64),
    version: str = Form(..., min_length=1, max_length=32),
    effective_date: date = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    storage: ObjectStorageBackend = Depends(get_storage),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> Policy:
    """Upload a policy document to S3/local storage and enqueue ingestion (Admin only)."""
    data = await file.read()
    return PolicyService.upload_policy(
        db,
        admin=admin_user,
        title=title,
        category=category,
        version=version,
        effective_date=effective_date,
        filename=file.filename,
        content_type=file.content_type,
        data=data,
        storage=storage,
        queue=queue,
        settings=settings,
    )


@router.get("", response_model=list[PolicyOut])
def list_policies(
    category: str | None = Query(default=None),
    active_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Policy]:
    """List policy documents and metadata."""
    return PolicyService.list_policies(
        db,
        tenant_id=user.tenant_id,
        category=category,
        active_only=active_only,
        limit=limit,
        offset=offset,
    )


@router.get("/{policy_id}", response_model=PolicyOut)
def get_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Policy:
    """Retrieve metadata for a specific policy."""
    return PolicyService.get_policy(db, policy_id=policy_id, tenant_id=user.tenant_id)


@router.post(
    "/{policy_id}/chunks",
    response_model=list[PolicyChunkOut],
    status_code=status.HTTP_201_CREATED,
)
def index_policy_chunks(
    policy_id: UUID,
    payload: PolicyIndexChunksIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    embedder: EmbeddingProvider = Depends(get_embedder),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
) -> list[PolicyChunk]:
    """Embed and index section-aware policy chunks into FAISS (Admin only)."""
    return PolicyService.index_policy_chunks(
        db,
        policy_id=policy_id,
        actor=admin_user,
        chunks_in=payload.chunks,
        embedder=embedder,
        vector_store=vector_store,
    )


@router.post("/search", response_model=PolicySearchOut)
def search_policies(
    payload: PolicySearchIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    embedder: EmbeddingProvider = Depends(get_embedder),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
) -> PolicySearchOut:
    """Search versioned policy chunks via FAISS with tenant/category/version/date filters."""
    scoped_payload = payload.model_copy(update={"tenant_id": user.tenant_id})
    hits = PolicyService.search_policies(
        db,
        payload=scoped_payload,
        embedder=embedder,
        vector_store=vector_store,
    )
    return PolicySearchOut(query=payload.query, hits=hits)


@router.post("/{policy_id}/ingest", response_model=PolicyIngestionResultOut)
def ingest_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    pipeline: PolicyIngestionPipeline = Depends(get_ingestion_pipeline),
) -> PolicyIngestionResultOut:
    """Extract policy text, chunk by section, index in FAISS, and draft structured rules (Admin only)."""
    from backend.app.core.exceptions import NotFoundError
    from backend.app.db.models import Policy

    row = db.get(Policy, policy_id)
    if row is None or row.tenant_id != admin_user.tenant_id:
        raise NotFoundError(f"Policy '{policy_id}' not found.")
    return pipeline.ingest_policy(policy_id, actor=admin_user)


@router.post(
    "/{policy_id}/compile-config", response_model=ConfigProposalOut, status_code=status.HTTP_201_CREATED
)
def compile_policy_config(
    policy_id: UUID,
    incremental: bool = Query(default=True),
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    llm: LLMProvider = Depends(get_llm),
) -> ConfigProposalOut:
    """Compile an indexed policy document into a staged ConfigProposal for admin review."""
    return ConfigCompilerService.compile_proposal(
        db,
        actor=admin_user,
        payload=ProposalCompileIn(policy_id=policy_id, incremental=incremental),
        llm=llm,
    )


@router.post("/{policy_id}/deactivate", response_model=PolicyOut)
def deactivate_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> Policy:
    """Deactivate a policy version (Admin only)."""
    return PolicyService.deactivate_policy(db, policy_id=policy_id, actor=admin_user)


@router.post("/{policy_id}/activate", response_model=PolicyOut)
def activate_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> Policy:
    """Reactivate a deactivated policy version (Admin only)."""
    return PolicyService.activate_policy(db, policy_id=policy_id, actor=admin_user)


@router.delete("/{policy_id}", response_model=PolicyDeleteOut)
def delete_policy(
    policy_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    storage: ObjectStorageBackend = Depends(get_storage),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
) -> PolicyDeleteOut:
    """Delete a policy document, its chunks/FAISS vectors, unverified draft rules, and file (Admin only)."""
    PolicyService.delete_policy(
        db,
        policy_id=policy_id,
        actor=admin_user,
        storage=storage,
        vector_store=vector_store,
    )
    return PolicyDeleteOut(deleted=True, id=policy_id)
