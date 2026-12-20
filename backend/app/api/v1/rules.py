"""Structured Policy Rules Service endpoints."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user, get_db, require_roles
from backend.app.db.models import PolicyRule, User
from backend.app.schemas.common import UserRole
from backend.app.schemas.rule import (
    PolicyRuleCreateIn,
    PolicyRuleOut,
    PolicyRuleUpdateIn,
    RuleDeleteOut,
)
from backend.app.services.rule_service import RuleService

router = APIRouter(prefix="/rules", tags=["Structured Policy Rules"])


@router.post("", response_model=PolicyRuleOut, status_code=status.HTTP_201_CREATED)
def create_rule(
    payload: PolicyRuleCreateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> PolicyRule:
    """Create a structured policy limit or approval rule (Admin only)."""
    return RuleService.create_rule(db, actor=admin_user, payload=payload)


@router.get("", response_model=list[PolicyRuleOut])
def list_rules(
    policy_id: UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    verified_only: bool = Query(default=False),
    is_verified: bool | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[PolicyRule]:
    """Query active structured rules and numeric thresholds."""
    return RuleService.lookup_active_rules(
        db,
        tenant_id=user.tenant_id,
        policy_id=policy_id,
        category=category,
        as_of_date=as_of_date,
        verified_only=verified_only,
        is_verified=is_verified,
        include_inactive=include_inactive,
    )


@router.patch("/{rule_id}", response_model=PolicyRuleOut)
def update_rule(
    rule_id: UUID,
    payload: PolicyRuleUpdateIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> PolicyRule:
    """Update limits or metadata on a structured policy rule (Admin only)."""
    return RuleService.update_rule(db, rule_id=rule_id, actor=admin_user, payload=payload)


@router.post("/{rule_id}/verify", response_model=PolicyRuleOut)
def verify_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> PolicyRule:
    """Approve and verify an extracted or drafted policy rule (Admin only)."""
    return RuleService.verify_rule(db, rule_id=rule_id, actor=admin_user)


@router.delete("/{rule_id}", response_model=RuleDeleteOut)
def delete_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> RuleDeleteOut:
    """Delete an obsolete or draft policy rule (Admin only)."""
    RuleService.delete_rule(db, rule_id=rule_id, actor=admin_user)
    return RuleDeleteOut(deleted=True, id=rule_id)
