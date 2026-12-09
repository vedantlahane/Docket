"""Shared domain enumerations and common response schemas."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class UserRole(str, Enum):
    """Actors defined in Docket Section 1."""

    EMPLOYEE = "employee"
    REVIEWER = "reviewer"
    ADMIN = "admin"


class ClaimStatus(str, Enum):
    """Lifecycle states across ingestion, quality gate, audit routing, and HITL."""

    SUBMITTED = "submitted"
    PROCESSING = "processing"
    NEEDS_MANUAL_CORRECTION = "needs_manual_correction"
    COMPLIANT = "compliant"
    NEEDS_INFORMATION = "needs_information"
    NON_COMPLIANT = "non_compliant"
    ESCALATED = "escalated"
    APPROVED = "approved"
    REJECTED = "rejected"
    CLARIFICATION_REQUESTED = "clarification_requested"


class RiskLevel(str, Enum):
    """Risk stratification assigned by Audit Synthesis."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DocumentType(str, Enum):
    """Supported expense claim upload categories."""

    INVOICE = "invoice"
    REIMBURSEMENT_FORM = "reimbursement_form"
    SUPPORTING = "supporting"


class AgentType(str, Enum):
    """Audit and orchestration agents in Sections 5, 7, and 9."""

    VALIDATION = "validation"
    DUPLICATE = "duplicate"
    POLICY_RAG = "policy_rag"
    SYNTHESIS = "synthesis"


class FindingSeverity(str, Enum):
    """Severity of structured audit findings."""

    INFO = "info"
    WARNING = "warning"
    VIOLATION = "violation"
    CRITICAL = "critical"


class ReviewAction(str, Enum):
    """Reviewer actions in Sections 6 and 11."""

    APPROVE = "approve"
    REJECT = "reject"
    REQUEST_CLARIFICATION = "request_clarification"
    ESCALATE = "escalate"
    MANUAL_CORRECTION = "manual_correction"


class PolicyStatus(str, Enum):
    """Policy document ingestion status."""

    UPLOADED = "uploaded"
    INGESTING = "ingesting"
    INDEXED = "indexed"
    FAILED = "failed"


class ActorType(str, Enum):
    """Origin of an append-only audit event."""

    USER = "user"
    WORKER = "worker"
    AGENT = "agent"
    SYSTEM = "system"


class PaginatedMeta(BaseModel):
    """Standard list metadata."""

    total: int
    limit: int
    offset: int
