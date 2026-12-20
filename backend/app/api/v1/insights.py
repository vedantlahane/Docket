"""Insights KPIs and Evaluation runner endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db, require_roles
from backend.app.db.models import User
from backend.app.schemas.common import UserRole
from backend.app.schemas.insights import (
    EvalRunCamelOut,
    EvaluationRunIn,
    InsightsSnapshotCamelOut,
)
from backend.app.services.insights_service import InsightsService

router = APIRouter(prefix="/insights", tags=["Insights & Evaluation"])


@router.get("", response_model=InsightsSnapshotCamelOut)
def get_insights_snapshot(
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> InsightsSnapshotCamelOut:
    """Return live audit KPIs, flagged-rate time series, and latest evaluation snapshot (Reviewer/Admin)."""
    return InsightsService.get_snapshot(db, tenant_id=actor.tenant_id)


@router.post("/evaluations/run", response_model=EvalRunCamelOut)
def run_evaluation_benchmark(
    payload: Annotated[EvaluationRunIn | None, Body()] = None,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> EvalRunCamelOut:
    """Trigger benchmark evaluation run and persist results to PostgreSQL (Admin only)."""
    return InsightsService.trigger_evaluation_run(
        db,
        actor=admin_user,
        dataset_name=payload.datasetName if payload is not None else None,
    )
