"""Typed Pydantic v2 workflow contracts, routing inputs, trace outputs, and camelCase gap responses."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.db.models import Claim
from backend.app.schemas.common import AgentType, ClaimStatus, RiskLevel

AgentStage = Literal["reading", "checking", "deciding", "quality_gate", "done", "error"]
AgentStepState = Literal["pending", "running", "done", "retrying", "failed"]
RecommendedAction = Literal["approve", "reject", "request_clarification", "escalate"]

EXTRACTED_FIELD_LABELS: dict[str, str] = {
    "vendor_name": "Vendor",
    "invoice_number": "Invoice number",
    "invoice_date": "Invoice date",
    "currency": "Currency",
    "subtotal": "Subtotal",
    "tax_amount": "Tax",
    "total_amount": "Total amount",
    "category": "Category",
}
REQUIRED_CLAIM_FIELD_KEYS = frozenset({"vendor_name", "invoice_date", "total_amount", "category", "currency"})


class AgentFailure(BaseModel):
    """Typed terminal failure captured when an individual workflow branch fails."""

    agent: AgentType
    error_type: str
    message: str
    retryable: bool = False
    injected: bool = False


class AgentOutcome(BaseModel):
    """Uniform output envelope emitted by each parallel LangGraph audit branch."""

    agent: AgentType
    succeeded: bool
    findings: list[dict[str, Any]] = Field(default_factory=list)
    token_usage: dict[str, int] = Field(
        default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    )
    failure: AgentFailure | None = None
    duration_ms: float = 0.0
    retries: int = 0
    model: str | None = None
    used_fallback: bool = False
    injected_failure: bool = False
    input_preview: str | None = None
    output_preview: str | None = None


class RoutingContext(BaseModel):
    """Pure inputs evaluated by the deterministic table-driven router."""

    total_amount: Decimal
    currency: str
    confidence_score: float
    min_ocr_confidence: float
    escalation_amount_threshold: Decimal
    findings: list[dict[str, Any]] = Field(default_factory=list)
    agent_failures: list[AgentFailure] = Field(default_factory=list)
    has_rule_conflict: bool = False
    llm_recommended_status: ClaimStatus | None = None


class RouteDecision(BaseModel):
    """Deterministic routing outcome paired with the matched rule identifier."""

    status: ClaimStatus
    risk_level: RiskLevel
    recommended_action: RecommendedAction
    matched_rule_id: str
    reason: str
    degraded: bool = False


class ProcessingAgentsStatusOut(BaseModel):
    """Per-agent status map inside SSE progress events."""

    model_config = ConfigDict(extra="forbid")

    validation: AgentStepState = "pending"
    duplicate: AgentStepState = "pending"
    policy_rag: AgentStepState = "pending"


class ProcessingStatusEventOut(BaseModel):
    """Live SSE workflow progress payload matching ProcessingStatusEventSchema."""

    model_config = ConfigDict(extra="forbid")

    claimId: str
    stage: AgentStage
    agents: ProcessingAgentsStatusOut
    retryCount: int = Field(default=0, ge=0)
    maxRetries: int = Field(default=3, ge=1)
    message: str
    claimStatus: ClaimStatus | None = None
    error: str | None = None


class ClaimResumeIn(BaseModel):
    """CamelCase manual correction & resume request body matching BACKEND_GAPS.md."""

    model_config = ConfigDict(extra="forbid")

    vendorName: str | None = Field(default=None, max_length=200)
    invoiceNumber: str | None = Field(default=None, max_length=100)
    invoiceDate: date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    subtotal: Decimal | None = Field(default=None, ge=0)
    taxAmount: Decimal | None = Field(default=None, ge=0)
    totalAmount: Decimal | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)
    requeueProcessing: bool = True


class BBoxCamelOut(BaseModel):
    """Normalized 0-1 bounding box coordinates matching BoundingBoxSchema."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(ge=0.0, le=1.0)
    height: float = Field(ge=0.0, le=1.0)


class ExtractedFieldCamelOut(BaseModel):
    """Per-field extracted value, confidence, and bbox matching ExtractedFieldSchema."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    value: str | None
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: BBoxCamelOut | None
    required: bool = True


class ClaimLineItemCamelOut(BaseModel):
    """Line item serialized in frontend ClaimDetailSchema format."""

    model_config = ConfigDict(extra="forbid")

    id: str
    description: str
    quantity: float = Field(gt=0)
    unitPrice: float = Field(ge=0)
    amount: float = Field(ge=0)
    category: str | None


class ClaimDocumentCamelOut(BaseModel):
    """Document metadata serialized in frontend ClaimDocumentSchema format."""

    model_config = ConfigDict(extra="forbid")

    id: str
    claimId: str
    filename: str
    contentType: str
    sizeBytes: int = Field(ge=0)
    sha256Checksum: str
    storageKey: str
    documentType: str
    createdAt: str


class ClaimDetailCamelOut(BaseModel):
    """Full claim detail response matching ClaimDetailSchema in BACKEND_GAPS.md."""

    model_config = ConfigDict(extra="forbid")

    id: str
    claimNumber: str
    submitterId: str
    submitterName: str
    status: ClaimStatus
    riskLevel: RiskLevel | None
    vendorName: str | None
    invoiceNumber: str | None
    invoiceDate: str | None
    currency: str
    totalAmount: float = Field(ge=0)
    category: str
    aiSummary: str | None
    aiConfidence: float | None
    recommendedAction: RecommendedAction | None
    verdict: str | None
    createdAt: str
    updatedAt: str
    idempotencyKey: str | None
    subtotal: float = Field(ge=0)
    taxAmount: float = Field(ge=0)
    description: str | None
    department: str | None
    fingerprint: str | None
    passedQualityGate: bool
    missingFields: list[str]
    ocrConfidence: float | None
    clarificationQuestion: str | None
    lineItems: list[ClaimLineItemCamelOut]
    documents: list[ClaimDocumentCamelOut]
    extractedFields: list[ExtractedFieldCamelOut]


class TraceStepCamelOut(BaseModel):
    """Single step row matching TraceStepSchema in BACKEND_GAPS.md."""

    model_config = ConfigDict(extra="forbid")

    id: str
    agent: str
    tool: str
    startedAt: str
    durationMs: float = Field(ge=0)
    tokensIn: int = Field(ge=0)
    tokensOut: int = Field(ge=0)
    retries: int = Field(ge=0)
    error: str | None
    model: str | None
    usedFallback: bool
    parallelGroup: str | None = None
    inputPreview: str | None = None
    outputPreview: str | None = None


class ClaimTraceCamelOut(BaseModel):
    """Execution trace envelope matching ClaimTraceSchema in BACKEND_GAPS.md."""

    model_config = ConfigDict(extra="forbid")

    claimId: str
    threadId: str
    totalDurationMs: float = Field(ge=0)
    totalTokens: int = Field(ge=0)
    totalCostInr: float = Field(ge=0)
    steps: list[TraceStepCamelOut]


def map_status_to_recommended_action(status: ClaimStatus) -> RecommendedAction | None:
    """Convert claim audit routing status into a frontend-compatible reviewer recommendation."""
    mapping: dict[ClaimStatus, RecommendedAction] = {
        ClaimStatus.COMPLIANT: "approve",
        ClaimStatus.NON_COMPLIANT: "reject",
        ClaimStatus.NEEDS_INFORMATION: "request_clarification",
        ClaimStatus.CLARIFICATION_REQUESTED: "request_clarification",
        ClaimStatus.ESCALATED: "escalate",
    }
    return mapping.get(status)


def _iso_utc(dt: datetime) -> str:
    aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return aware.isoformat()


def build_claim_detail_camel(claim: Claim) -> ClaimDetailCamelOut:
    """Serialize an ORM Claim (with relations loaded) into exact frontend ClaimDetailSchema JSON."""
    latest_extract = claim.extracted_records[-1] if claim.extracted_records else None
    missing_fields = list(latest_extract.missing_fields) if latest_extract else []
    missing_set = set(missing_fields)
    ocr_confidence = latest_extract.confidence_score if latest_extract else None
    passed_gate = (
        bool(latest_extract.passed_quality_gate)
        if latest_extract is not None
        else claim.status != ClaimStatus.NEEDS_MANUAL_CORRECTION
    )

    stored_fields = {f.field_key: f for f in getattr(claim, "extracted_fields", [])}
    extracted_fields: list[ExtractedFieldCamelOut] = []
    for key, label in EXTRACTED_FIELD_LABELS.items():
        ef = stored_fields.get(key)
        raw_val = ef.value if ef is not None else getattr(claim, key, None)
        str_val = (
            raw_val.isoformat()
            if isinstance(raw_val, date)
            else (str(raw_val) if raw_val is not None else None)
        )
        if ef is not None:
            conf = float(ef.confidence)
            bbox = BBoxCamelOut.model_validate(ef.bbox_json) if ef.bbox_json else None
        else:
            conf = (
                0.0 if key in missing_set else float(ocr_confidence if ocr_confidence is not None else 0.85)
            )
            bbox = None
        extracted_fields.append(
            ExtractedFieldCamelOut(
                key=key,
                label=label,
                value=str_val,
                confidence=max(0.0, min(1.0, conf)),
                bbox=bbox,
                required=key in REQUIRED_CLAIM_FIELD_KEYS,
            )
        )

    raw_rec = claim.recommended_action
    rec_action: RecommendedAction | None = None
    if raw_rec in {"approve", "reject", "request_clarification", "escalate"}:
        rec_action = raw_rec  # type: ignore[assignment]
    else:
        rec_action = map_status_to_recommended_action(claim.status)

    submitter_name = claim.submitter.full_name if claim.submitter is not None else str(claim.submitter_id)[:8]

    return ClaimDetailCamelOut(
        id=str(claim.id),
        claimNumber=claim.claim_number,
        submitterId=str(claim.submitter_id),
        submitterName=submitter_name,
        status=claim.status,
        riskLevel=claim.risk_level,
        vendorName=claim.vendor_name,
        invoiceNumber=claim.invoice_number,
        invoiceDate=claim.invoice_date.isoformat() if claim.invoice_date else None,
        currency=claim.currency,
        totalAmount=float(claim.total_amount),
        category=claim.category,
        aiSummary=claim.ai_summary,
        aiConfidence=claim.ai_confidence,
        recommendedAction=rec_action,
        verdict=claim.verdict or claim.status.value.replace("_", " "),
        createdAt=_iso_utc(claim.created_at),
        updatedAt=_iso_utc(claim.updated_at),
        idempotencyKey=claim.idempotency_key,
        subtotal=float(claim.subtotal),
        taxAmount=float(claim.tax_amount),
        description=claim.description,
        department=claim.department,
        fingerprint=claim.fingerprint,
        passedQualityGate=passed_gate,
        missingFields=missing_fields,
        ocrConfidence=ocr_confidence,
        clarificationQuestion=claim.clarification_question,
        lineItems=[
            ClaimLineItemCamelOut(
                id=str(item.id),
                description=item.description,
                quantity=float(item.quantity),
                unitPrice=float(item.unit_price),
                amount=float(item.amount),
                category=item.category,
            )
            for item in claim.line_items
        ],
        documents=[
            ClaimDocumentCamelOut(
                id=str(doc.id),
                claimId=str(doc.claim_id),
                filename=doc.filename,
                contentType=doc.content_type,
                sizeBytes=int(doc.size_bytes),
                sha256Checksum=doc.sha256_checksum,
                storageKey=doc.storage_key,
                documentType=doc.document_type.value,
                createdAt=_iso_utc(doc.created_at),
            )
            for doc in claim.documents
        ],
        extractedFields=extracted_fields,
    )
