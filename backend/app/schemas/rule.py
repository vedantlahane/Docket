"""Schemas for the Structured Policy Rules Service (Section 3 & 8)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.common import UserRole


class PolicyRuleCreateIn(BaseModel):
    """Create a structured numeric limit or approval rule."""

    policy_id: UUID | None = None
    rule_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    category: str = Field(..., min_length=1, max_length=64)
    max_amount: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    requires_receipt_over: Decimal | None = Field(default=None, ge=0)
    approval_role_required: UserRole = UserRole.REVIEWER
    effective_date: date
    is_active: bool = True
    conditions_json: dict[str, Any] = Field(default_factory=dict)


class PolicyRuleUpdateIn(BaseModel):
    """Update fields on an existing structured policy rule."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    max_amount: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    requires_receipt_over: Decimal | None = Field(default=None, ge=0)
    approval_role_required: UserRole | None = None
    effective_date: date | None = None
    is_active: bool | None = None
    is_verified: bool | None = None
    conditions_json: dict[str, Any] | None = None


class PolicyRuleOut(BaseModel):
    """Structured policy rule representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    policy_id: UUID | None
    rule_code: str
    name: str
    category: str
    max_amount: Decimal | None
    currency: str
    requires_receipt_over: Decimal | None
    approval_role_required: UserRole
    effective_date: date
    is_verified: bool
    is_active: bool
    conditions_json: dict[str, Any]
    created_at: datetime


class RuleDeleteOut(BaseModel):
    """Confirmation payload after deleting a structured policy rule."""

    deleted: bool = True
    id: UUID
