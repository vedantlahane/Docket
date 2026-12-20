"""Schemas for the Structured Policy Rules Service (Section 3 & 8)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.config_engine.constants import SUPPORTED_PER_UNIT_BASES
from backend.app.config_engine.predicates import validate_predicate
from backend.app.schemas.common import UserRole


class PolicyRuleCreateIn(BaseModel):
    """Create a structured numeric limit or approval rule."""

    policy_id: UUID | None = None
    rule_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    category: str = Field(..., min_length=1, max_length=64)
    max_amount: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    per_unit: str | None = None
    priority: int = Field(default=100, ge=0, le=9999)
    requires_receipt_over: Decimal | None = Field(default=None, ge=0)
    approval_role_required: UserRole = UserRole.REVIEWER
    effective_date: date
    is_active: bool = True
    scope_predicate: dict[str, Any] | None = None
    required_fields_json: list[str] = Field(default_factory=list)
    required_doc_types_json: list[str] = Field(default_factory=list)
    required_declarations_json: list[str] = Field(default_factory=list)
    source_chunk_id: UUID | None = None
    source_excerpt: str | None = Field(default=None, max_length=2000)
    conditions_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("per_unit")
    @classmethod
    def _validate_per_unit(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_PER_UNIT_BASES:
            raise ValueError(
                f"Unsupported per_unit '{value}'. Allowed: {', '.join(SUPPORTED_PER_UNIT_BASES)}."
            )
        return cleaned

    @field_validator("scope_predicate")
    @classmethod
    def _validate_scope(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_predicate(value)


class PolicyRuleUpdateIn(BaseModel):
    """Update fields on an existing structured policy rule."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    max_amount: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    per_unit: str | None = None
    priority: int | None = Field(default=None, ge=0, le=9999)
    requires_receipt_over: Decimal | None = Field(default=None, ge=0)
    approval_role_required: UserRole | None = None
    effective_date: date | None = None
    is_active: bool | None = None
    is_verified: bool | None = None
    scope_predicate: dict[str, Any] | None = None
    required_fields_json: list[str] | None = None
    required_doc_types_json: list[str] | None = None
    required_declarations_json: list[str] | None = None
    source_chunk_id: UUID | None = None
    source_excerpt: str | None = Field(default=None, max_length=2000)
    conditions_json: dict[str, Any] | None = None

    @field_validator("per_unit")
    @classmethod
    def _validate_per_unit(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_PER_UNIT_BASES:
            raise ValueError(
                f"Unsupported per_unit '{value}'. Allowed: {', '.join(SUPPORTED_PER_UNIT_BASES)}."
            )
        return cleaned

    @field_validator("scope_predicate")
    @classmethod
    def _validate_scope(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_predicate(value)


class PolicyRuleOut(BaseModel):
    """Structured policy rule representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None = None
    policy_id: UUID | None
    rule_code: str
    name: str
    category: str
    max_amount: Decimal | None
    currency: str
    per_unit: str | None = None
    priority: int = 100
    requires_receipt_over: Decimal | None
    approval_role_required: UserRole
    effective_date: date
    is_verified: bool
    is_active: bool
    scope_predicate: dict[str, Any] | None = None
    required_fields_json: list[str] = Field(default_factory=list)
    required_doc_types_json: list[str] = Field(default_factory=list)
    required_declarations_json: list[str] = Field(default_factory=list)
    source_chunk_id: UUID | None = None
    source_excerpt: str | None = None
    conditions_json: dict[str, Any]
    created_at: datetime


class RuleDeleteOut(BaseModel):
    """Confirmation payload after deleting a structured policy rule."""

    deleted: bool = True
    id: UUID
