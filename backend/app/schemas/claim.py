"""Schemas for claims, line items, documents, and extracted OCR data."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.common import ClaimStatus, DocumentType, RiskLevel


class ClaimLineItemIn(BaseModel):
    """Line item input submitted with an expense claim."""

    description: str = Field(..., min_length=1, max_length=300)
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_price: Decimal = Field(..., ge=0)
    amount: Decimal = Field(..., ge=0)
    category: str | None = Field(default=None, max_length=64)


class ClaimLineItemOut(BaseModel):
    """Persisted claim line item."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    category: str | None


class ClaimCreateIn(BaseModel):
    """Create claim request body."""

    vendor_name: str | None = Field(default=None, max_length=200)
    invoice_number: str | None = Field(default=None, max_length=100)
    invoice_date: date | None = None
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    subtotal: Decimal = Field(default=Decimal("0.00"), ge=0)
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    total_amount: Decimal = Field(..., ge=0)
    category: str = Field(..., min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    department: str | None = Field(default=None, max_length=80)
    cost_center_code: str | None = Field(default=None, max_length=64)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    declarations_json: dict[str, Any] = Field(default_factory=dict)
    vendor_gstin: str | None = Field(default=None, max_length=18)
    buyer_gstin: str | None = Field(default=None, max_length=18)
    line_items: list[ClaimLineItemIn] = Field(default_factory=list)
    enqueue_processing: bool = True


class ClaimStatusUpdateIn(BaseModel):
    """Internal/service or authorized status update payload."""

    status: ClaimStatus
    risk_level: RiskLevel | None = None
    reason: str | None = Field(default=None, max_length=500)


class ClaimDocumentOut(BaseModel):
    """Metadata for a claim attachment stored in S3/local object storage."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_id: UUID
    filename: str
    content_type: str
    size_bytes: int
    sha256_checksum: str
    image_dhash: str | None = None
    document_status: str | None = None
    storage_key: str
    document_type: DocumentType
    created_at: datetime


class ClaimDocumentDeleteOut(BaseModel):
    """Confirmation payload after removing an attached claim document."""

    deleted: bool = True
    id: UUID
    claim_id: UUID


class ExtractedDataOut(BaseModel):
    """OCR and normalization result persisted for a claim."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_id: UUID
    document_id: UUID | None
    normalized_payload: dict[str, Any]
    confidence_score: float
    missing_fields: list[str]
    passed_quality_gate: bool
    created_at: datetime


class ClaimSummaryOut(BaseModel):
    """Compact claim view for lists and queues."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None = None
    claim_number: str
    submitter_id: UUID
    status: ClaimStatus
    risk_level: RiskLevel | None
    vendor_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    currency: str
    total_amount: Decimal
    category: str
    created_at: datetime
    updated_at: datetime


class ClaimDetailOut(ClaimSummaryOut):
    """Full claim representation including items, documents, and audit metadata."""

    idempotency_key: str | None
    subtotal: Decimal
    tax_amount: Decimal
    description: str | None
    department: str | None = None
    cost_center_code: str | None = None
    config_version_id: UUID | None = None
    config_version: int | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    declarations_json: dict[str, Any] = Field(default_factory=dict)
    approval_chain_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    vendor_gstin: str | None = None
    buyer_gstin: str | None = None
    fingerprint: str | None
    matched_rule_id: str | None = None
    line_items: list[ClaimLineItemOut] = Field(default_factory=list)
    documents: list[ClaimDocumentOut] = Field(default_factory=list)
    extracted_records: list[ExtractedDataOut] = Field(default_factory=list)


class ClaimListOut(BaseModel):
    """Paginated claim list response."""

    items: list[ClaimSummaryOut]
    total: int
    limit: int
    offset: int
    next_cursor: str | None = None
