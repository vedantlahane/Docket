"""Pydantic v2 schemas for multi-tenant org configuration, master data, and contract resolution."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.config_engine.constants import (
    CANONICAL_ARCHETYPES,
    GLOBAL_CATEGORY_SCOPE,
    SUPPORTED_FIELD_KINDS,
    SUPPORTED_FIELD_TYPES,
    SUPPORTED_PER_UNIT_BASES,
    SUPPORTED_TAX_REGIMES,
    SUPPORTED_WIDGET_HINTS,
)
from backend.app.config_engine.predicates import validate_predicate
from backend.app.schemas.common import UserRole


def _clean_slug_or_code(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    name: str
    is_active: bool
    default_currency: str
    country_code: str
    tax_regime: str
    settings_json: dict[str, Any] = Field(default_factory=dict)
    active_config_version: int | None = None
    active_config_version_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class OrganizationUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    country_code: str | None = Field(default=None, min_length=2, max_length=2, pattern=r"^[A-Z]{2}$")
    tax_regime: str | None = None
    settings_json: dict[str, Any] | None = None

    @field_validator("tax_regime")
    @classmethod
    def _validate_tax_regime(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_TAX_REGIMES:
            raise ValueError(
                f"Unsupported tax_regime '{value}'. Allowed: {', '.join(SUPPORTED_TAX_REGIMES)}."
            )
        return cleaned


class OrgOnboardIn(BaseModel):
    """Self-service or admin onboarding payload creating a brand-new tenant + its initial admin."""

    org_slug: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    org_name: str = Field(..., min_length=2, max_length=160)
    default_currency: str = Field(default="INR", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    country_code: str = Field(default="IN", min_length=2, max_length=2, pattern=r"^[A-Z]{2}$")
    tax_regime: str = Field(default="india_gst")
    seed_default_categories: bool = True
    admin_email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    admin_full_name: str = Field(..., min_length=2, max_length=120)
    admin_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("tax_regime")
    @classmethod
    def _validate_tax_regime(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_TAX_REGIMES:
            raise ValueError(
                f"Unsupported tax_regime '{value}'. Allowed: {', '.join(SUPPORTED_TAX_REGIMES)}."
            )
        return cleaned


class OrgOnboardOut(BaseModel):
    organization: OrganizationOut
    admin_user_id: UUID
    admin_email: str


class ExpenseCategoryCreateIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    canonical_archetype: str = Field(default="generic")
    aliases_json: list[str] = Field(default_factory=list)
    display_order: int = Field(default=100, ge=0, le=9999)
    requires_receipt_default: bool = True
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def _norm_code(cls, value: str) -> str:
        cleaned = _clean_slug_or_code(value)
        if not cleaned or not all(ch.isalnum() or ch in {"_", "-"} for ch in cleaned):
            raise ValueError("Category code must contain only letters, numbers, '_' or '-'.")
        return cleaned

    @field_validator("canonical_archetype")
    @classmethod
    def _norm_arch(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in CANONICAL_ARCHETYPES:
            raise ValueError(f"Invalid canonical_archetype. Allowed: {', '.join(CANONICAL_ARCHETYPES)}.")
        return cleaned


class ExpenseCategoryUpdateIn(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    canonical_archetype: str | None = None
    aliases_json: list[str] | None = None
    display_order: int | None = Field(default=None, ge=0, le=9999)
    requires_receipt_default: bool | None = None
    is_active: bool | None = None

    @field_validator("canonical_archetype")
    @classmethod
    def _norm_arch(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in CANONICAL_ARCHETYPES:
            raise ValueError(f"Invalid canonical_archetype. Allowed: {', '.join(CANONICAL_ARCHETYPES)}.")
        return cleaned


class ExpenseCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    code: str
    label: str
    description: str | None
    canonical_archetype: str
    aliases_json: list[str]
    display_order: int
    requires_receipt_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class FieldOptionSpec(BaseModel):
    value: str = Field(..., min_length=1, max_length=100)
    label: str = Field(..., min_length=1, max_length=160)


class FieldDefinitionCreateIn(BaseModel):
    category_code: str = Field(default=GLOBAL_CATEGORY_SCOPE, min_length=1, max_length=64)
    field_key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    kind: str = Field(default="field")
    label: str = Field(..., min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    field_type: str = Field(default="text")
    widget_hint: str = Field(default="input")
    options_json: list[FieldOptionSpec] = Field(default_factory=list)
    lookup_source: str | None = Field(default=None, max_length=48)
    is_required: bool = False
    visible_when: dict[str, Any] | None = None
    required_when: dict[str, Any] | None = None
    validation_json: dict[str, Any] = Field(default_factory=dict)
    extraction_hint: str | None = Field(default=None, max_length=500)
    prompt_hint: str | None = Field(default=None, max_length=500)
    source_chunk_id: UUID | None = None
    source_rule_code: str | None = Field(default=None, max_length=64)
    display_order: int = Field(default=100, ge=0, le=9999)
    is_active: bool = True

    @field_validator("category_code")
    @classmethod
    def _norm_cat(cls, value: str) -> str:
        cleaned = value.strip().lower()
        return GLOBAL_CATEGORY_SCOPE if cleaned in {"", "*", "global", "all"} else cleaned

    @field_validator("kind")
    @classmethod
    def _norm_kind(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_FIELD_KINDS:
            raise ValueError(f"Unsupported kind '{value}'. Allowed: {', '.join(SUPPORTED_FIELD_KINDS)}.")
        return cleaned

    @field_validator("field_type")
    @classmethod
    def _norm_type(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_FIELD_TYPES:
            raise ValueError(
                f"Unsupported field_type '{value}'. Allowed: {', '.join(SUPPORTED_FIELD_TYPES)}."
            )
        return cleaned

    @field_validator("widget_hint")
    @classmethod
    def _norm_widget(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_WIDGET_HINTS:
            raise ValueError(
                f"Unsupported widget_hint '{value}'. Allowed: {', '.join(SUPPORTED_WIDGET_HINTS)}."
            )
        return cleaned

    @field_validator("visible_when", "required_when")
    @classmethod
    def _check_predicate(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_predicate(value)


class FieldDefinitionUpdateIn(BaseModel):
    kind: str | None = None
    label: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    field_type: str | None = None
    widget_hint: str | None = None
    options_json: list[FieldOptionSpec] | None = None
    lookup_source: str | None = Field(default=None, max_length=48)
    is_required: bool | None = None
    visible_when: dict[str, Any] | None = None
    required_when: dict[str, Any] | None = None
    validation_json: dict[str, Any] | None = None
    extraction_hint: str | None = Field(default=None, max_length=500)
    prompt_hint: str | None = Field(default=None, max_length=500)
    source_chunk_id: UUID | None = None
    source_rule_code: str | None = Field(default=None, max_length=64)
    display_order: int | None = Field(default=None, ge=0, le=9999)
    is_active: bool | None = None

    @field_validator("kind")
    @classmethod
    def _norm_kind(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_FIELD_KINDS:
            raise ValueError(f"Unsupported kind '{value}'.")
        return cleaned

    @field_validator("field_type")
    @classmethod
    def _norm_type(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_FIELD_TYPES:
            raise ValueError(f"Unsupported field_type '{value}'.")
        return cleaned

    @field_validator("widget_hint")
    @classmethod
    def _norm_widget(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in SUPPORTED_WIDGET_HINTS:
            raise ValueError(f"Unsupported widget_hint '{value}'.")
        return cleaned

    @field_validator("visible_when", "required_when")
    @classmethod
    def _check_predicate(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_predicate(value)


class FieldDefinitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    category_code: str
    field_key: str
    kind: str
    label: str
    description: str | None
    field_type: str
    widget_hint: str
    options_json: list[dict[str, Any]]
    lookup_source: str | None
    is_required: bool
    visible_when: dict[str, Any] | None
    required_when: dict[str, Any] | None
    validation_json: dict[str, Any]
    extraction_hint: str | None
    prompt_hint: str | None
    source_chunk_id: UUID | None
    source_rule_code: str | None
    display_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MasterDataItemCreateIn(BaseModel):
    data_type: str = Field(..., min_length=1, max_length=48)
    code: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=200)
    attributes_json: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("data_type")
    @classmethod
    def _norm_type(cls, value: str) -> str:
        return _clean_slug_or_code(value)

    @field_validator("code")
    @classmethod
    def _norm_code(cls, value: str) -> str:
        return value.strip()


class MasterDataBulkUpsertIn(BaseModel):
    items: list[MasterDataItemCreateIn] = Field(..., min_length=1, max_length=500)


class MasterDataItemUpdateIn(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    attributes_json: dict[str, Any] | None = None
    is_active: bool | None = None


class MasterDataItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    data_type: str
    code: str
    label: str
    attributes_json: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ApprovalStepSpec(BaseModel):
    step_order: int = Field(..., ge=1, le=20)
    approver_type: Literal["role", "relation"] = "role"
    target: str = Field(..., min_length=1, max_length=64)
    sla_hours: int | None = Field(default=None, ge=1, le=720)
    note: str | None = Field(default=None, max_length=300)


class ApprovalPolicyCreateIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    priority: int = Field(default=100, ge=0, le=9999)
    when_predicate: dict[str, Any] | None = None
    steps_json: list[ApprovalStepSpec] = Field(default_factory=list)
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def _norm_code(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("when_predicate")
    @classmethod
    def _check_predicate(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_predicate(value)


class ApprovalPolicyUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    priority: int | None = Field(default=None, ge=0, le=9999)
    when_predicate: dict[str, Any] | None = None
    steps_json: list[ApprovalStepSpec] | None = None
    is_active: bool | None = None

    @field_validator("when_predicate")
    @classmethod
    def _check_predicate(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_predicate(value)


class ApprovalPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    priority: int
    when_predicate: dict[str, Any] | None
    steps_json: list[dict[str, Any]]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class OrgConfigVersionPublishIn(BaseModel):
    summary: str | None = Field(default=None, max_length=500)


class OrgConfigVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    version: int
    status: str
    summary: str | None
    schema_snapshot_json: dict[str, Any]
    published_by: UUID | None
    published_at: datetime | None
    created_at: datetime


class OrgUserProfileUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    department: str | None = Field(default=None, max_length=80)
    grade: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=120)
    country_code: str | None = Field(default=None, min_length=2, max_length=2, pattern=r"^[A-Z]{2}$")
    cost_center_code: str | None = Field(default=None, max_length=64)
    manager_id: UUID | None = None
    is_active: bool | None = None


class SimulatedEmployeeContext(BaseModel):
    department: str | None = None
    grade: str | None = None
    location: str | None = None
    country_code: str | None = None
    cost_center_code: str | None = None
    role: UserRole = UserRole.EMPLOYEE


class ResolveContractIn(BaseModel):
    category: str = Field(..., min_length=1, max_length=64)
    currency: str = Field(default="INR", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    total_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    expense_date: date | None = None
    vendor_gstin: str | None = None
    has_receipt: bool = False
    attached_doc_types: list[str] = Field(default_factory=list)
    fields: dict[str, Any] = Field(default_factory=dict)
    declarations: dict[str, bool] = Field(default_factory=dict)
    simulated_employee: SimulatedEmployeeContext | None = None


class ResolvedFieldOut(BaseModel):
    field_key: str
    category_code: str
    kind: str
    label: str
    description: str | None = None
    field_type: str
    widget_hint: str
    options: list[dict[str, Any]] = Field(default_factory=list)
    lookup_source: str | None = None
    required: bool
    missing: bool
    value: Any = None
    validation: dict[str, Any] = Field(default_factory=dict)
    extraction_hint: str | None = None
    prompt_hint: str | None = None
    source_chunk_id: str | None = None
    source_rule_code: str | None = None
    source_excerpt: str | None = None
    display_order: int = 100


class ResolvedApplicableRuleOut(BaseModel):
    id: str
    rule_code: str
    name: str
    category: str
    currency: str
    max_amount: Decimal | None = None
    converted_max_amount: Decimal | None = None
    per_unit: str | None = None
    priority: int = 100
    requires_receipt_over: Decimal | None = None
    converted_requires_receipt_over: Decimal | None = None
    approval_role_required: str
    effective_date: date
    required_fields: list[str] = Field(default_factory=list)
    required_doc_types: list[str] = Field(default_factory=list)
    required_declarations: list[str] = Field(default_factory=list)
    source_chunk_id: str | None = None
    source_excerpt: str | None = None


class ResolvedApprovalPolicyMatchOut(BaseModel):
    policy_code: str
    policy_name: str
    priority: int
    steps: list[dict[str, Any]] = Field(default_factory=list)


class ContractValidationErrorOut(BaseModel):
    field_key: str
    code: str
    message: str


class ResolvedSubmissionContractOut(BaseModel):
    """Derived single-source-of-truth contract driving dynamic forms, chat slots, OCR, and validation."""

    tenant_id: str
    config_version_id: str | None = None
    config_version: int | None = None
    category: str
    category_label: str
    canonical_archetype: str
    tax_regime: str
    as_of_date: date
    fields: list[ResolvedFieldOut] = Field(default_factory=list)
    declarations: list[ResolvedFieldOut] = Field(default_factory=list)
    required_attachments: list[ResolvedFieldOut] = Field(default_factory=list)
    applicable_rules: list[ResolvedApplicableRuleOut] = Field(default_factory=list)
    approval_chain: list[ResolvedApprovalPolicyMatchOut] = Field(default_factory=list)
    missing_required_keys: list[str] = Field(default_factory=list)
    validation_errors: list[ContractValidationErrorOut] = Field(default_factory=list)
    ready_to_submit: bool = True


class OrgDeleteOut(BaseModel):
    deleted: bool = True
    id: UUID


def validate_per_unit(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    cleaned = value.strip().lower()
    if cleaned not in SUPPORTED_PER_UNIT_BASES:
        raise ValueError(f"Unsupported per_unit '{value}'. Allowed: {', '.join(SUPPORTED_PER_UNIT_BASES)}.")
    return cleaned
