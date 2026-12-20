"""Pydantic schemas for Phase 3 AI policy-to-config compilation and human review proposals."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ProposalItemType = Literal[
    "category",
    "field",
    "declaration",
    "attachment",
    "rule",
    "approval_policy",
]
ProposalOperation = Literal["create", "update", "unchanged", "conflict"]
ProposalItemStatus = Literal["pending", "approved", "rejected", "published"]
ProposalStatus = Literal["draft", "partially_published", "published", "rejected"]


class ProposalCompileIn(BaseModel):
    policy_id: UUID
    incremental: bool = True
    summary: str | None = Field(default=None, max_length=500)


class ProposalItemReviewIn(BaseModel):
    status: Literal["pending", "approved", "rejected"] | None = None
    proposed_payload_json: dict[str, Any] | None = None
    reviewer_note: str | None = Field(default=None, max_length=1000)
    allow_unverified: bool = False


class ProposalBulkDecideIn(BaseModel):
    action: Literal["approve", "reject"]
    item_ids: list[UUID] = Field(default_factory=list)
    only_verified: bool = True
    reviewer_note: str | None = Field(default=None, max_length=1000)


class ProposalPublishIn(BaseModel):
    publish_org_version: bool = True
    summary: str | None = Field(default=None, max_length=500)


class ProposalRejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ConfigProposalItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    proposal_id: UUID
    tenant_id: UUID
    item_type: ProposalItemType
    operation: ProposalOperation
    target_key: str
    title: str
    proposed_payload_json: dict[str, Any] = Field(default_factory=dict)
    existing_payload_json: dict[str, Any] | None = None
    source_chunk_id: UUID | None = None
    source_section: str | None = None
    source_page: int | None = None
    source_excerpt: str | None = None
    citation_verified: bool = False
    confidence: float = 0.8
    status: ProposalItemStatus
    reviewer_note: str | None = None
    published_entity_id: str | None = None
    created_at: datetime
    updated_at: datetime


class ConfigProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    policy_id: UUID
    policy_title: str | None = None
    policy_version: str
    base_config_version_id: UUID | None = None
    base_config_version: int | None = None
    status: ProposalStatus
    compiler_engine: str
    source_chunk_hashes_json: dict[str, str] = Field(default_factory=dict)
    diff_summary_json: dict[str, Any] = Field(default_factory=dict)
    summary: str | None = None
    warnings_json: list[str] = Field(default_factory=list)
    created_by: UUID | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    published_config_version_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    items: list[ConfigProposalItemOut] = Field(default_factory=list)


class ProposalPublishResultOut(BaseModel):
    proposal: ConfigProposalOut
    applied_counts: dict[str, int] = Field(default_factory=dict)
    published_config_version: int | None = None
    published_config_version_id: UUID | None = None
