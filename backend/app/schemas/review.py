"""Schemas for human-in-the-loop review and manual data correction."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.common import ClaimStatus, ReviewAction, RiskLevel


class ReviewDecisionIn(BaseModel):
    """Finance reviewer decision on a claim (Section 11)."""

    action: ReviewAction = Field(
        ...,
        description="approve, reject, request_clarification, or escalate",
    )
    notes: str | None = Field(default=None, max_length=2000)


class ManualCorrectionIn(BaseModel):
    """Manual correction submitted for claims failing Extraction Quality Gate (Section 6)."""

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
    action: ReviewAction
    previous_status: ClaimStatus
    new_status: ClaimStatus
    notes: str | None
    corrected_fields: dict[str, Any] | None
    created_at: datetime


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
