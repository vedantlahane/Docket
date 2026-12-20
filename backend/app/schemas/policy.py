"""Schemas for policy management, chunk metadata, and FAISS vector search."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.common import PolicyStatus
from backend.app.schemas.rule import PolicyRuleOut


class PolicyOut(BaseModel):
    """Policy document metadata stored in PostgreSQL/SQLite."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None = None
    title: str
    category: str
    version: str
    effective_date: date
    is_active: bool
    status: PolicyStatus
    ingestion_stage: str = "uploaded"
    ingestion_error: str | None = None
    storage_key: str
    filename: str
    sha256_checksum: str
    uploaded_by: UUID
    created_at: datetime


class PolicyChunkIn(BaseModel):
    """Section-aware policy text chunk to index into FAISS."""

    section: str = Field(..., min_length=1, max_length=200)
    page_number: int = Field(default=1, ge=1)
    content: str = Field(..., min_length=1)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class PolicyIndexChunksIn(BaseModel):
    """Batch of policy chunks to persist and index in FAISS."""

    chunks: list[PolicyChunkIn] = Field(..., min_length=1)


class PolicyChunkOut(BaseModel):
    """Persisted policy chunk linked to a FAISS vector ID."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    policy_id: UUID
    faiss_index_id: int
    version: str
    category: str
    effective_date: date
    section: str
    page_number: int
    chunk_index: int
    content: str
    metadata_json: dict[str, Any]
    created_at: datetime


class PolicySearchIn(BaseModel):
    """Hybrid/semantic policy query against FAISS with metadata filters."""

    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=50)
    category: str | None = None
    version: str | None = None
    effective_on: date | None = None
    tenant_id: UUID | None = None


class PolicySearchHitOut(BaseModel):
    """Retrieved policy chunk with similarity score and citation details."""

    chunk_id: UUID
    policy_id: UUID
    policy_title: str
    version: str
    category: str
    effective_date: date
    section: str
    page_number: int
    score: float
    content: str


class PolicySearchOut(BaseModel):
    """FAISS policy retrieval response."""

    query: str
    hits: list[PolicySearchHitOut]


class PolicyIngestionResultOut(BaseModel):
    """Summary returned after extracting, chunking, FAISS-indexing, and rule-parsing a policy."""

    policy_id: UUID
    title: str
    version: str
    status: PolicyStatus
    pages_extracted: int
    chunks_indexed: int
    extracted_rules: list[PolicyRuleOut] = Field(default_factory=list)


class PolicyWorkerDrainResultOut(BaseModel):
    """Summary emitted by policy ingestion queue drain runs."""

    processed_count: int
    requeued_count: int
    dlq_count: int
    skipped_count: int
    results: list[PolicyIngestionResultOut] = Field(default_factory=list)


class PolicyDeleteOut(BaseModel):
    """Confirmation payload after deleting a policy document."""

    deleted: bool = True
    id: UUID
