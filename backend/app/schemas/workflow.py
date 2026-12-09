"""Schemas for asynchronous LangGraph claim processing and worker execution."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from backend.app.schemas.common import ClaimStatus, RiskLevel


class ClaimProcessingResultOut(BaseModel):
    """Summary returned after processing a claim through the LangGraph pipeline."""

    claim_id: UUID
    claim_number: str
    status: ClaimStatus
    risk_level: RiskLevel | None = None
    passed_quality_gate: bool
    findings_count: int
    duration_ms: float
    token_usage: dict[str, int] = Field(default_factory=dict)
    checkpoint_thread_id: str
    trace: list[dict[str, Any]] = Field(default_factory=list)


class WorkerDrainResultOut(BaseModel):
    """Summary emitted by worker queue drain runs."""

    processed_count: int
    requeued_count: int
    dlq_count: int
    skipped_count: int
    results: list[ClaimProcessingResultOut] = Field(default_factory=list)
