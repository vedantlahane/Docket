"""Admin Ops endpoints: worker/DLQ job monitoring, manual retry, and ephemeral failure simulation."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.api.deps import get_app_settings, get_db, get_queue, require_roles
from backend.app.core.config import Settings
from backend.app.db.models import User
from backend.app.schemas.common import UserRole
from backend.app.schemas.ops import (
    AgentMetricsSummaryOut,
    FailureSimulationConfigIn,
    FailureSimulationConfigOut,
    JobCamelOut,
    JobsListCamelOut,
)
from backend.app.services.chaos_service import ChaosService
from backend.app.services.ops_service import OpsService

router = APIRouter(prefix="/ops", tags=["Ops & Chaos"])


@router.get("/jobs", response_model=JobsListCamelOut)
def list_ops_jobs(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> JobsListCamelOut:
    """List recent worker and DLQ jobs sorted newest first (Admin only)."""
    return OpsService.list_jobs(db, tenant_id=admin.tenant_id, limit=limit)


@router.post("/jobs/{job_id}/retry", response_model=JobCamelOut)
def retry_ops_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> JobCamelOut:
    """Resolve DLQ entry and re-enqueue a failed/retrying worker job (Admin only)."""
    return OpsService.retry_job(
        db,
        job_id=job_id,
        actor=admin_user,
        queue=queue,
        settings=settings,
    )


@router.get("/failure-simulation", response_model=FailureSimulationConfigOut)
def get_failure_simulation(
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> FailureSimulationConfigOut:
    """Return current ephemeral chaos/failure simulation switch (Admin only)."""
    return ChaosService.get_config(queue, settings)


@router.put("/failure-simulation", response_model=FailureSimulationConfigOut)
def update_failure_simulation(
    payload: FailureSimulationConfigIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> FailureSimulationConfigOut:
    """Enable or disable ephemeral agent fault injection (Admin only, blocked in prod)."""
    return ChaosService.set_config(
        db,
        actor=admin_user,
        payload=payload,
        queue=queue,
        settings=settings,
    )


@router.get("/agent-metrics", response_model=AgentMetricsSummaryOut)
def get_agent_metrics(
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> AgentMetricsSummaryOut:
    """Aggregate per-agent latency, retries, errors, token usage, and INR spend (Admin only)."""
    return OpsService.get_agent_metrics(db, tenant_id=admin.tenant_id)
