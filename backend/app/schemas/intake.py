"""Pydantic v2 schemas for conversational expense intake, mutable drafts, and pre-submit OCR."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.org_config import ResolvedSubmissionContractOut


class DraftCreateIn(BaseModel):
    category: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    description: str | None = Field(default=None, max_length=1000)
    cost_center_code: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=80)


class DraftDiscrepancyResolveIn(BaseModel):
    field_key: str = Field(..., min_length=1, max_length=64)
    resolution: Literal["keep_current", "accept_incoming"]


class DraftPatchIn(BaseModel):
    """Deterministic widget/summary edit payload (zero LLM calls)."""

    category: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    vendor_name: str | None = Field(default=None, max_length=200)
    invoice_number: str | None = Field(default=None, max_length=100)
    invoice_date: date | None = None
    subtotal: Decimal | None = Field(default=None, ge=0)
    tax_amount: Decimal | None = Field(default=None, ge=0)
    total_amount: Decimal | None = Field(default=None, ge=0)
    description: str | None = Field(default=None, max_length=1000)
    department: str | None = Field(default=None, max_length=80)
    cost_center_code: str | None = Field(default=None, max_length=64)
    vendor_gstin: str | None = Field(default=None, max_length=18)
    buyer_gstin: str | None = Field(default=None, max_length=18)
    line_items: list[dict[str, Any]] | None = None
    metadata_json: dict[str, Any] | None = None
    declarations_json: dict[str, bool] | None = None
    resolve_discrepancies: list[DraftDiscrepancyResolveIn] = Field(default_factory=list)


class DraftMessageIn(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)


class DraftSubmitIn(BaseModel):
    acknowledge_discrepancies: bool = False
    enqueue_processing: bool = True


class DraftDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    draft_id: UUID
    filename: str
    content_type: str
    size_bytes: int
    sha256_checksum: str
    image_dhash: str | None = None
    document_type: str
    document_status: str | None = None
    document_status_evidence: str | None = None
    ocr_engine: str | None = None
    ocr_confidence: float | None = None
    ocr_payload_json: dict[str, Any] = Field(default_factory=dict)
    ocr_warnings_json: list[str] = Field(default_factory=list)
    created_at: datetime


class IntakeWidgetOut(BaseModel):
    """Structured inline UI descriptor emitted by the deterministic slot engine."""

    widget_id: str
    field_key: str
    target: Literal["core", "metadata", "declaration", "attachment", "confirmation"]
    label: str
    description: str | None = None
    field_type: str
    widget_hint: str
    required: bool = False
    options: list[dict[str, Any]] = Field(default_factory=list)
    value: Any = None
    document_type: str | None = None
    source_excerpt: str | None = None


class IntakeMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    draft_id: UUID
    role: str
    content: str
    widgets_json: list[dict[str, Any]] = Field(default_factory=list)
    citations_json: list[dict[str, Any]] = Field(default_factory=list)
    extracted_patch_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class DraftDiscrepancyOut(BaseModel):
    field_key: str
    label: str
    current_value: Any = None
    current_source: str
    incoming_value: Any = None
    incoming_source: str
    document_id: str | None = None
    resolved: bool = False


class DraftDuplicateWarningOut(BaseModel):
    matched_claim_id: str
    matched_claim_number: str
    match_type: str
    similarity_score: float
    vendor_name: str | None = None
    invoice_number: str | None = None
    total_amount: str | None = None
    currency: str | None = None
    cross_employee: bool = False


class ClaimDraftSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    owner_id: UUID
    status: str
    category: str | None
    currency: str
    vendor_name: str | None
    total_amount: Decimal | None
    invoice_date: date | None
    submitted_claim_id: UUID | None
    created_at: datetime
    updated_at: datetime


class ClaimDraftOut(BaseModel):
    id: UUID
    tenant_id: UUID
    owner_id: UUID
    status: str
    category: str | None = None
    currency: str
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    description: str | None = None
    department: str | None = None
    cost_center_code: str | None = None
    vendor_gstin: str | None = None
    buyer_gstin: str | None = None
    line_items_json: list[dict[str, Any]] = Field(default_factory=list)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    declarations_json: dict[str, bool] = Field(default_factory=dict)
    field_provenance_json: dict[str, dict[str, Any]] = Field(default_factory=dict)
    discrepancies_json: list[dict[str, Any]] = Field(default_factory=list)
    duplicate_warnings_json: list[dict[str, Any]] = Field(default_factory=list)
    config_version_id: UUID | None = None
    config_version: int | None = None
    submitted_claim_id: UUID | None = None
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    documents: list[DraftDocumentOut] = Field(default_factory=list)
    messages: list[IntakeMessageOut] = Field(default_factory=list)
    contract: ResolvedSubmissionContractOut | None = None
    core_missing_keys: list[str] = Field(default_factory=list)
    unresolved_discrepancy_count: int = 0
    can_submit: bool = False


class DraftMessageTurnOut(BaseModel):
    draft: ClaimDraftOut
    user_message: IntakeMessageOut
    assistant_message: IntakeMessageOut


class DraftSubmitOut(BaseModel):
    draft: ClaimDraftOut
    claim_id: UUID
    claim_number: str
    claim_status: str
