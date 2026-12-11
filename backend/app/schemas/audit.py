"""Schemas for append-only audit events, findings, and user notifications."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from backend.app.schemas.common import ActorType, AgentType, FindingSeverity


class AgentFindingOut(BaseModel):
    """Structured audit finding produced by validation/duplicate/RAG/synthesis agents."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_id: UUID
    agent_type: AgentType
    severity: FindingSeverity
    rule_code: str | None
    title: str
    explanation: str
    citations: list[dict[str, Any]]
    structured_output: dict[str, Any]
    created_at: datetime


class AuditEventOut(BaseModel):
    """Append-only audit trail entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    seq: int
    claim_id: UUID | None
    claim_number: str | None = None
    actor_id: UUID | None
    actor_name: str | None = None
    actor_type: ActorType
    event_type: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str
    created_at: datetime


class AuditChainVerifyOut(BaseModel):
    """Hash-chain verification summary matching BACKEND_GAPS.md camelCase contract."""

    model_config = ConfigDict(extra="forbid")

    intact: bool
    checkedCount: int
    brokenEventId: str | None
    brokenReason: str | None


class NotificationOut(BaseModel):
    """Status notification delivered to an employee/claim submitter."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    recipient_id: UUID
    claim_id: UUID | None
    claim_number: str | None = None
    event_type: str
    message: str
    question: str | None = None
    is_read: bool
    created_at: datetime
