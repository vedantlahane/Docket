"""Worker trigger endpoints for draining queued claims in local/API workflows."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import get_worker, require_roles
from backend.app.db.models import User
from backend.app.schemas.common import UserRole
from backend.app.schemas.policy import PolicyWorkerDrainResultOut
from backend.app.schemas.workflow import WorkerDrainResultOut
from backend.app.worker.runner import ClaimWorker

router = APIRouter(prefix="/worker", tags=["Background Worker"])


@router.post("/drain", response_model=WorkerDrainResultOut)
def drain_claim_queue(
    max_jobs: int = Query(default=25, ge=1, le=200),
    worker: ClaimWorker = Depends(get_worker),
    _actor: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> WorkerDrainResultOut:
    """Process queued claim jobs using the LangGraph worker (Reviewer or Admin only)."""
    return worker.drain_queue(max_jobs=max_jobs)


@router.post("/drain-policies", response_model=PolicyWorkerDrainResultOut)
def drain_policy_queue(
    max_jobs: int = Query(default=25, ge=1, le=200),
    worker: ClaimWorker = Depends(get_worker),
    _actor: User = Depends(require_roles(UserRole.ADMIN)),
) -> PolicyWorkerDrainResultOut:
    """Process queued policy ingestion jobs into FAISS and draft rules (Admin only)."""
    return worker.drain_policy_queue(max_jobs=max_jobs)
