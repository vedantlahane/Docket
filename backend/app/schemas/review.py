"""Schemas for human-in-the-loop review, batch approval, clarifications, and manual correction."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.common import ClaimStatus, ReviewAction, RiskLevel


class ReviewDecisionIn(BaseModel):
    """Finance reviewer decision on a claim."""

    action: ReviewAction = Field(
        ...,
        description="approve, reject, request_clarification, or escalate",
    )
    notes: str | None = Field(default=None, max_length=2000)
    client_request_id: str | None = Field(default=None, max_length=128)


class ManualCorrectionIn(BaseModel):
    """Manual correction submitted for claims failing Extraction Quality Gate."""

    vendor_name: str | None = Field(default=None, max_length=200)
    invoice_number: str | None = Field(default=None, max_length=100)
    invoice_date: date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    subtotal: Decimal | None = Field(default=None, ge=0)
    tax_amount: Decimal | None = Field(default=None, ge=0)
    total_amount: Decimal | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)
    requeue_processing: bool = True


class ReviewDecisionOut(BaseModel):
    """Persisted review decision record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_id: UUID
    reviewer_id: UUID
    reviewer_name: str | None = None
    action: ReviewAction
    previous_status: ClaimStatus
    new_status: ClaimStatus
    notes: str | None
    corrected_fields: dict[str, Any] | None
    client_request_id: str | None = None
    created_at: datetime


class ReviewDecisionCamelOut(BaseModel):
    """CamelCase review decision matching ReviewDecisionOutSchema in BACKEND_GAPS.md."""

    model_config = ConfigDict(extra="forbid")

    id: str
    claimId: str
    reviewerId: str
    reviewerName: str | None = None
    action: ReviewAction
    previousStatus: ClaimStatus
    newStatus: ClaimStatus
    notes: str | None
    correctedFields: dict[str, Any] | None
    createdAt: str


class BatchApproveIn(BaseModel):
    """Fast-lane batch approval request matching BatchApproveInSchema."""

    model_config = ConfigDict(extra="forbid")

    claimIds: list[UUID] = Field(..., min_length=1)
    notes: str | None = Field(default=None, max_length=500)


class BatchApproveOut(BaseModel):
    """Atomic fast-lane batch approval response matching BatchApproveOutSchema."""

    model_config = ConfigDict(extra="forbid")

    approvedIds: list[str]
    totalAmount: float = Field(ge=0)
    currency: str = Field(..., min_length=3, max_length=3)
    decisions: list[ReviewDecisionCamelOut]


class ClarificationReplyIn(BaseModel):
    """Employee clarification reply request matching ClarificationReplyInSchema."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    documentIds: list[UUID] = Field(default_factory=list)


class ReviewQueueItemOut(BaseModel):
    """Summary entry in the Finance Review Queue."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_number: str
    submitter_id: UUID
    status: ClaimStatus
    risk_level: RiskLevel | None
    vendor_name: str | None
    total_amount: Decimal
    currency: str
    category: str
    created_at: datetime
    updated_at: datetime


class ReviewQueueListOut(BaseModel):
    """Paginated review queue."""

    items: list[ReviewQueueItemOut]
    total: int
    limit: int
    offset: int
    next_cursor: str | None = None
