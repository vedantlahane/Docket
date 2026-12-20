"""Structured Policy Rules Service (numeric limits, thresholds, approval matrix)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from backend.app.db.models import Policy, PolicyChunk, PolicyRule, User
from backend.app.schemas.common import ActorType
from backend.app.schemas.rule import PolicyRuleCreateIn, PolicyRuleUpdateIn
from backend.app.services.audit_service import AuditService

_VALUE_MUTATION_FIELDS = frozenset(
    {
        "name",
        "max_amount",
        "currency",
        "per_unit",
        "priority",
        "requires_receipt_over",
        "approval_role_required",
        "effective_date",
        "scope_predicate",
        "required_fields_json",
        "required_doc_types_json",
        "required_declarations_json",
        "conditions_json",
    }
)


class RuleService:
    """Manages structured numeric caps, conditional scopes, and approval rules stored in SQL."""

    @staticmethod
    def _verify_source_chunk(db: Session, *, tenant_id: UUID, chunk_id: UUID | None) -> None:
        if chunk_id is None:
            return
        chunk = db.scalar(
            select(PolicyChunk).where(
                PolicyChunk.id == chunk_id,
                PolicyChunk.tenant_id == tenant_id,
            )
        )
        if chunk is None:
            raise DomainValidationError(f"Source policy chunk '{chunk_id}' not found in this organization.")

    @staticmethod
    def create_rule(db: Session, *, actor: User, payload: PolicyRuleCreateIn) -> PolicyRule:
        """Create a structured policy rule linked optionally to a policy document."""
        tenant_id = actor.tenant_id
        clean_code = payload.rule_code.strip().upper()
        if payload.is_active:
            existing = db.scalar(
                select(PolicyRule).where(
                    PolicyRule.tenant_id == tenant_id,
                    PolicyRule.rule_code == clean_code,
                    PolicyRule.is_active.is_(True),
                )
            )
            if existing is not None:
                raise ConflictError(f"An active policy rule with code '{clean_code}' already exists.")

        if payload.policy_id is not None:
            linked_policy = db.get(Policy, payload.policy_id)
            if linked_policy is None or linked_policy.tenant_id != tenant_id:
                raise NotFoundError(f"Linked policy '{payload.policy_id}' not found.")

        RuleService._verify_source_chunk(db, tenant_id=tenant_id, chunk_id=payload.source_chunk_id)

        rule = PolicyRule(
            tenant_id=tenant_id,
            policy_id=payload.policy_id,
            rule_code=clean_code,
            name=payload.name.strip(),
            category=payload.category.strip().lower(),
            max_amount=payload.max_amount,
            currency=payload.currency,
            per_unit=payload.per_unit,
            priority=payload.priority,
            requires_receipt_over=payload.requires_receipt_over,
            approval_role_required=payload.approval_role_required,
            effective_date=payload.effective_date,
            is_verified=False,
            is_active=payload.is_active,
            scope_predicate=payload.scope_predicate,
            required_fields_json=list(payload.required_fields_json),
            required_doc_types_json=list(payload.required_doc_types_json),
            required_declarations_json=list(payload.required_declarations_json),
            source_chunk_id=payload.source_chunk_id,
            source_excerpt=payload.source_excerpt,
            conditions_json=payload.conditions_json,
        )
        db.add(rule)
        db.flush()

        AuditService.record_event(
            db,
            tenant_id=tenant_id,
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
        """Edit a rule; verified rule edits retire the prior version and emit a new version."""
        rule = db.get(PolicyRule, rule_id)
        if rule is None or rule.tenant_id != actor.tenant_id:
            raise NotFoundError(f"Policy rule '{rule_id}' not found.")

        updates = payload.model_dump(exclude_unset=True)
        if "source_chunk_id" in updates:
            RuleService._verify_source_chunk(
                db, tenant_id=actor.tenant_id, chunk_id=updates["source_chunk_id"]
            )
        mutates_values = bool(set(updates.keys()) & _VALUE_MUTATION_FIELDS)

        if rule.is_verified and mutates_values:
            # Never mutate an already-verified rule in place: retire it and create a new version.
            rule.is_active = False
            db.flush()

            merged_cond = dict(rule.conditions_json or {})
            if "conditions_json" in updates and isinstance(updates["conditions_json"], dict):
                merged_cond.update(updates["conditions_json"])
            merged_cond["supersedes_rule_id"] = str(rule.id)

            new_name = str(updates.get("name", rule.name)).strip()
            new_rule = PolicyRule(
                tenant_id=rule.tenant_id,
                policy_id=rule.policy_id,
                rule_code=rule.rule_code,
                name=new_name,
                category=rule.category,
                max_amount=updates.get("max_amount", rule.max_amount),
                currency=updates.get("currency", rule.currency),
                per_unit=updates.get("per_unit", rule.per_unit),
                priority=updates.get("priority", rule.priority),
                requires_receipt_over=updates.get("requires_receipt_over", rule.requires_receipt_over),
                approval_role_required=updates.get("approval_role_required", rule.approval_role_required),
                effective_date=updates.get("effective_date", rule.effective_date),
                is_verified=bool(updates.get("is_verified", False)),
                is_active=bool(updates.get("is_active", True)),
                scope_predicate=updates.get("scope_predicate", rule.scope_predicate),
                required_fields_json=list(updates.get("required_fields_json", rule.required_fields_json)),
                required_doc_types_json=list(
                    updates.get("required_doc_types_json", rule.required_doc_types_json)
                ),
                required_declarations_json=list(
                    updates.get("required_declarations_json", rule.required_declarations_json)
                ),
                source_chunk_id=updates.get("source_chunk_id", rule.source_chunk_id),
                source_excerpt=updates.get("source_excerpt", rule.source_excerpt),
                conditions_json=merged_cond,
            )
            db.add(new_rule)
            db.flush()

            AuditService.record_event(
                db,
                tenant_id=rule.tenant_id,
                event_type="rule.version_created",
                actor_type=ActorType.USER,
                actor_id=actor.id,
                payload={
                    "rule_id": str(new_rule.id),
                    "supersedes_rule_id": str(rule.id),
                    "rule_code": new_rule.rule_code,
                    "updated_fields": sorted(updates.keys()),
                },
            )
            db.commit()
            db.refresh(new_rule)
            return new_rule

        if updates.get("is_active") is True and not rule.is_active:
            active_conflict = db.scalar(
                select(PolicyRule).where(
                    PolicyRule.tenant_id == rule.tenant_id,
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
            tenant_id=rule.tenant_id,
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
        if rule is None or rule.tenant_id != actor.tenant_id:
            raise NotFoundError(f"Policy rule '{rule_id}' not found.")

        rule.is_verified = True
        AuditService.record_event(
            db,
            tenant_id=rule.tenant_id,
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
        tenant_id: UUID | None = None,
        policy_id: UUID | None = None,
        category: str | None = None,
        as_of_date: date | None = None,
        verified_only: bool = False,
        is_verified: bool | None = None,
        include_inactive: bool = False,
    ) -> list[PolicyRule]:
        """Return structured rules matching tenant, policy, category, verification, and date constraints."""
        stmt = select(PolicyRule).order_by(
            PolicyRule.priority.asc(), PolicyRule.effective_date.desc(), PolicyRule.rule_code.asc()
        )
        if tenant_id is not None:
            stmt = stmt.where(PolicyRule.tenant_id == tenant_id)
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

    @staticmethod
    def delete_rule(db: Session, *, rule_id: UUID, actor: User) -> None:
        """Delete a structured policy rule and record an audit trail entry."""
        rule = db.get(PolicyRule, rule_id)
        if rule is None or rule.tenant_id != actor.tenant_id:
            raise NotFoundError(f"Policy rule '{rule_id}' not found.")

        AuditService.record_event(
            db,
            tenant_id=rule.tenant_id,
            event_type="rule.deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "rule_id": str(rule.id),
                "rule_code": rule.rule_code,
                "name": rule.name,
                "was_verified": bool(rule.is_verified),
            },
        )
        db.delete(rule)
        db.commit()
