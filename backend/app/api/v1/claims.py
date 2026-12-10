"""Claim submission, retrieval, and findings endpoints (Claim Service)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_orchestrator,
    get_queue,
)
from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthorizationError
from backend.app.db.models import AgentFinding, Claim, User
from backend.app.schemas.audit import AgentFindingOut
from backend.app.schemas.claim import ClaimCreateIn, ClaimDetailOut, ClaimListOut, ClaimSummaryOut
from backend.app.schemas.common import ClaimStatus, UserRole
from backend.app.schemas.workflow import ClaimProcessingResultOut
from backend.app.services.claim_service import ClaimService
from backend.app.workflow.graph import ClaimWorkflowOrchestrator

router = APIRouter(prefix="/claims", tags=["Claims"])


@router.post("", response_model=ClaimDetailOut, status_code=status.HTTP_201_CREATED)
def submit_claim(
    payload: ClaimCreateIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> Claim:
    """Submit a new expense claim idempotently and dispatch processing."""
    claim, created = ClaimService.create_claim(
        db,
        submitter=current_user,
        payload=payload,
        idempotency_key=idempotency_key,
        queue=queue,
        settings=settings,
    )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return claim


@router.get("", response_model=ClaimListOut)
def list_claims(
    status_filter: ClaimStatus | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    cursor: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimListOut:
    """List claims scoped by RBAC (submitters see own claims; reviewers/admins see all)."""
    items, total, next_cursor = ClaimService.list_claims_for_actor(
        db,
        actor=current_user,
        status=status_filter,
        category=category,
        limit=limit,
        offset=offset,
        cursor=cursor,
    )
    return ClaimListOut(
        items=[ClaimSummaryOut.model_validate(c) for c in items],
        total=total,
        limit=limit,
        offset=offset,
        next_cursor=next_cursor,
    )


@router.get("/{claim_id}", response_model=ClaimDetailOut)
def get_claim(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Claim:
    """Fetch full claim detail including line items, documents, and OCR extractions."""
    return ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)


@router.get("/{claim_id}/findings", response_model=list[AgentFindingOut])
def get_claim_findings(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[AgentFinding]:
    """Retrieve structured audit agent findings for a claim."""
    ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    stmt = (
        select(AgentFinding).where(AgentFinding.claim_id == claim_id).order_by(AgentFinding.created_at.asc())
    )
    return list(db.scalars(stmt).all())


@router.post("/{claim_id}/process", response_model=ClaimProcessingResultOut)
def process_claim_now(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    orchestrator: ClaimWorkflowOrchestrator = Depends(get_orchestrator),
) -> ClaimProcessingResultOut:
    """Run the LangGraph OCR, Quality Gate, Parallel Agents, and Synthesis pipeline on a claim."""
    claim = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    if current_user.role == UserRole.EMPLOYEE and claim.status != ClaimStatus.SUBMITTED:
        raise AuthorizationError("Only reviewers or admins may reprocess claims outside 'submitted' status.")
    return orchestrator.run_claim(claim_id)
