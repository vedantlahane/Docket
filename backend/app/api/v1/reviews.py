"""Human-in-the-loop finance review queue and decision endpoints (Human Review Service)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_queue,
    require_roles,
)
from backend.app.core.config import Settings
from backend.app.db.models import ReviewDecision, User
from backend.app.schemas.common import ClaimStatus, UserRole
from backend.app.schemas.review import (
    BatchApproveIn,
    BatchApproveOut,
    ManualCorrectionIn,
    ReviewDecisionIn,
    ReviewDecisionOut,
    ReviewQueueItemOut,
    ReviewQueueListOut,
)
from backend.app.services.claim_service import ClaimService
from backend.app.services.review_service import ReviewService

router = APIRouter(prefix="/reviews", tags=["Human Review"])


@router.get("/queue", response_model=ReviewQueueListOut)
def list_review_queue(
    status_filter: ClaimStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    cursor: str | None = Query(default=None),
    db: Session = Depends(get_db),
    reviewer: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> ReviewQueueListOut:
    """Fetch claims pending Finance Reviewer action or manual data correction."""
    items, total, next_cursor = ReviewService.list_review_queue(
        db,
        tenant_id=reviewer.tenant_id,
        status=status_filter,
        limit=limit,
        offset=offset,
        cursor=cursor,
    )
    return ReviewQueueListOut(
        items=[ReviewQueueItemOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
        next_cursor=next_cursor,
    )


@router.post("/claims/{claim_id}/decision", response_model=ReviewDecisionOut)
def submit_review_decision(
    claim_id: UUID,
    payload: ReviewDecisionIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    reviewer: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> ReviewDecisionOut:
    """Record an idempotent reviewer decision (Approve / Reject / Request Clarification / Escalate)."""
    return ReviewService.submit_decision(
        db,
        claim_id=claim_id,
        reviewer=reviewer,
        payload=payload,
        idempotency_key=idempotency_key,
    )


@router.post("/batch-approve", response_model=BatchApproveOut)
def batch_approve_claims(
    payload: BatchApproveIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    reviewer: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> BatchApproveOut:
    """Atomically approve multiple compliant claims in a single reviewer fast-lane action."""
    return ReviewService.batch_approve(
        db,
        reviewer=reviewer,
        payload=payload,
        idempotency_key=idempotency_key,
    )


@router.post("/claims/{claim_id}/manual-correction", response_model=ReviewDecisionOut)
def submit_manual_correction(
    claim_id: UUID,
    payload: ManualCorrectionIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> ReviewDecision:
    """Apply manual field correction after Extraction Quality Gate failure or clarification."""
    return ReviewService.submit_manual_correction(
        db,
        claim_id=claim_id,
        actor=current_user,
        payload=payload,
        queue=queue,
        settings=settings,
    )


@router.get("/claims/{claim_id}/decisions", response_model=list[ReviewDecisionOut])
def list_claim_decisions(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ReviewDecisionOut]:
    """Return historical review decisions and manual corrections for a claim."""
    ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    return ReviewService.list_claim_decisions(db, claim_id=claim_id)
