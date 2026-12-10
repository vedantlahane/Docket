"""Structured Policy Rules Service (numeric limits, thresholds, approval matrix)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ConflictError, NotFoundError
from backend.app.db.models import Policy, PolicyRule, User
from backend.app.schemas.common import ActorType
from backend.app.schemas.rule import PolicyRuleCreateIn, PolicyRuleUpdateIn
from backend.app.services.audit_service import AuditService


class RuleService:
    """Manages structured numeric caps and approval rules stored in SQL."""

    @staticmethod
    def create_rule(db: Session, *, actor: User, payload: PolicyRuleCreateIn) -> PolicyRule:
        """Create a structured policy rule linked optionally to a policy document."""
        clean_code = payload.rule_code.strip().upper()
        if payload.is_active:
            existing = db.scalar(
                select(PolicyRule).where(
                    PolicyRule.rule_code == clean_code,
                    PolicyRule.is_active.is_(True),
                )
            )
            if existing is not None:
                raise ConflictError(f"An active policy rule with code '{clean_code}' already exists.")

        if payload.policy_id is not None and db.get(Policy, payload.policy_id) is None:
            raise NotFoundError(f"Linked policy '{payload.policy_id}' not found.")

        rule = PolicyRule(
            policy_id=payload.policy_id,
            rule_code=clean_code,
            name=payload.name.strip(),
            category=payload.category.strip().lower(),
            max_amount=payload.max_amount,
            currency=payload.currency,
            requires_receipt_over=payload.requires_receipt_over,
            approval_role_required=payload.approval_role_required,
            effective_date=payload.effective_date,
            is_verified=False,
            is_active=payload.is_active,
            conditions_json=payload.conditions_json,
        )
        db.add(rule)
        db.flush()

        AuditService.record_event(
            db,
            event_type="rule.created",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"rule_id": str(rule.id), "rule_code": clean_code, "category": rule.category},
        )
        db.commit()
        db.refresh(rule)
        return rule

    @staticmethod
    def update_rule(db: Session, *, rule_id: UUID, actor: User, payload: PolicyRuleUpdateIn) -> PolicyRule:
        """Update structured limits or metadata on an existing rule."""
        rule = db.get(PolicyRule, rule_id)
        if rule is None:
            raise NotFoundError(f"Policy rule '{rule_id}' not found.")

        updates = payload.model_dump(exclude_unset=True)
        if updates.get("is_active") is True and not rule.is_active:
            active_conflict = db.scalar(
                select(PolicyRule).where(
                    PolicyRule.rule_code == rule.rule_code,
                    PolicyRule.is_active.is_(True),
                    PolicyRule.id != rule.id,
                )
            )
            if active_conflict is not None:
                raise ConflictError(f"An active policy rule with code '{rule.rule_code}' already exists.")
        for field_name, value in updates.items():
            if field_name == "name" and isinstance(value, str):
                value = value.strip()
            setattr(rule, field_name, value)

        AuditService.record_event(
            db,
            event_type="rule.updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"rule_id": str(rule.id), "updated_fields": list(updates.keys())},
        )
        db.commit()
        db.refresh(rule)
        return rule

    @staticmethod
    def verify_rule(db: Session, *, rule_id: UUID, actor: User) -> PolicyRule:
        """Mark an extracted or drafted structured rule as verified by a Policy Admin."""
        rule = db.get(PolicyRule, rule_id)
        if rule is None:
            raise NotFoundError(f"Policy rule '{rule_id}' not found.")

        rule.is_verified = True
        AuditService.record_event(
            db,
            event_type="rule.verified",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"rule_id": str(rule.id), "rule_code": rule.rule_code},
        )
        db.commit()
        db.refresh(rule)
        return rule

    @staticmethod
    def lookup_active_rules(
        db: Session,
        *,
        policy_id: UUID | None = None,
        category: str | None = None,
        as_of_date: date | None = None,
        verified_only: bool = False,
        is_verified: bool | None = None,
        include_inactive: bool = False,
    ) -> list[PolicyRule]:
        """Return structured rules matching policy, category, verification, and date constraints."""
        stmt = select(PolicyRule).order_by(PolicyRule.effective_date.desc(), PolicyRule.rule_code.asc())
        if not include_inactive:
            stmt = stmt.where(PolicyRule.is_active.is_(True))
        if policy_id is not None:
            stmt = stmt.where(PolicyRule.policy_id == policy_id)
        if category is not None:
            stmt = stmt.where(PolicyRule.category == category.strip().lower())
        if as_of_date is not None:
            stmt = stmt.where(PolicyRule.effective_date <= as_of_date)
        if verified_only:
            stmt = stmt.where(PolicyRule.is_verified.is_(True))
        elif is_verified is not None:
            stmt = stmt.where(PolicyRule.is_verified.is_(is_verified))
        return list(db.scalars(stmt).all())
