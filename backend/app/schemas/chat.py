"""CamelCase Pydantic v2 schemas for claim-scoped Ask-Why chat."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PolicyCitationCamelOut(BaseModel):
    """Citation reference matching PolicyCitationSchema in BACKEND_GAPS.md."""

    model_config = ConfigDict(extra="forbid")

    policyId: str
    document: str
    section: str
    page: int = Field(ge=1)
    version: str
    effectiveDate: str
    excerpt: str
    citedSpan: str | None = None
    chunkId: str | None = None
    inForceOnClaimDate: bool | None = None


class AskWhyIn(BaseModel):
    """Ask-Why request body matching AskWhyInSchema."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=1, max_length=1000)


class ChatMessageCamelOut(BaseModel):
    """Persisted Ask-Why message matching ChatMessageSchema."""

    model_config = ConfigDict(extra="forbid")

    id: str
    claimId: str
    role: Literal["user", "assistant"]
    content: str
    citations: list[PolicyCitationCamelOut] = Field(default_factory=list)
    createdAt: str


class ChatHistoryCamelOut(BaseModel):
    """Response for GET /api/v1/claims/{claim_id}/chat."""

    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessageCamelOut]


class AskWhyResponseCamelOut(BaseModel):
    """Response for POST /api/v1/claims/{claim_id}/chat matching AskWhyResponseSchema."""

    model_config = ConfigDict(extra="forbid")

    message: ChatMessageCamelOut
