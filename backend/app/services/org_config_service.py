"""Tenant-scoped organization configuration, master data, approval metadata, and publish service."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config_engine.constants import GLOBAL_CATEGORY_SCOPE
from backend.app.config_engine.defaults import seed_baseline_categories
from backend.app.config_engine.resolver import resolve_submission_contract
from backend.app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from backend.app.core.security import hash_password
from backend.app.db.base import utcnow
from backend.app.db.models import (
    ApprovalPolicy,
    ExpenseCategory,
    FieldDefinition,
    MasterDataItem,
    Organization,
    OrgConfigVersion,
    PolicyChunk,
    User,
)
from backend.app.schemas.common import ActorType, UserRole
from backend.app.schemas.org_config import (
    ApprovalPolicyCreateIn,
    ApprovalPolicyUpdateIn,
    ExpenseCategoryCreateIn,
    ExpenseCategoryUpdateIn,
    FieldDefinitionCreateIn,
    FieldDefinitionUpdateIn,
    MasterDataItemCreateIn,
    MasterDataItemUpdateIn,
    OrganizationOut,
    OrganizationUpdateIn,
    OrgOnboardIn,
    OrgUserProfileUpdateIn,
    ResolveContractIn,
    ResolvedSubmissionContractOut,
)
from backend.app.services.audit_service import AuditService


class OrgConfigService:
    """Manages multi-tenant org metadata, categories, field schemas, master data, and config versions."""

    @staticmethod
    def get_organization_out(db: Session, *, tenant_id: UUID) -> OrganizationOut:
        org = db.get(Organization, tenant_id)
        if org is None:
            raise NotFoundError(f"Organization '{tenant_id}' not found.")
        latest_pub = db.scalar(
            select(OrgConfigVersion)
            .where(OrgConfigVersion.tenant_id == tenant_id, OrgConfigVersion.status == "published")
            .order_by(OrgConfigVersion.version.desc())
            .limit(1)
        )
        out = OrganizationOut.model_validate(org)
        if latest_pub is not None:
            out.active_config_version = latest_pub.version
            out.active_config_version_id = latest_pub.id
        return out

    @staticmethod
    def update_organization(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        payload: OrganizationUpdateIn,
    ) -> OrganizationOut:
        org = db.get(Organization, tenant_id)
        if org is None:
            raise NotFoundError(f"Organization '{tenant_id}' not found.")
        updates = payload.model_dump(exclude_unset=True)
        for key, value in updates.items():
            if key == "name" and isinstance(value, str):
                value = value.strip()
            setattr(org, key, value)
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"updated_fields": sorted(updates.keys())},
        )
        db.commit()
        db.refresh(org)
        return OrgConfigService.get_organization_out(db, tenant_id=tenant_id)

    @staticmethod
    def onboard_organization(db: Session, *, payload: OrgOnboardIn) -> tuple[OrganizationOut, User]:
        """Atomically create a new isolated organization and its initial admin user."""
        slug = payload.org_slug.strip().lower()
        if db.scalar(select(Organization).where(Organization.slug == slug)) is not None:
            raise ConflictError(f"Organization slug '{slug}' is already taken.")
        email = payload.admin_email.strip().lower()
        if db.scalar(select(User).where(User.email == email)) is not None:
            raise ConflictError(f"A user with email '{email}' already exists.")

        org = Organization(
            slug=slug,
            name=payload.org_name.strip(),
            is_active=True,
            default_currency=payload.default_currency.upper(),
            country_code=payload.country_code.upper(),
            tax_regime=payload.tax_regime,
            settings_json={},
        )
        db.add(org)
        db.flush()

        if payload.seed_default_categories:
            seed_baseline_categories(db, tenant_id=org.id)

        admin_user = User(
            tenant_id=org.id,
            email=email,
            full_name=payload.admin_full_name.strip(),
            role=UserRole.ADMIN,
            password_hash=hash_password(payload.admin_password),
            is_active=True,
        )
        db.add(admin_user)
        db.flush()

        AuditService.record_event(
            db,
            tenant_id=org.id,
            event_type="org.created",
            actor_type=ActorType.SYSTEM,
            actor_id=admin_user.id,
            actor_name=admin_user.full_name,
            payload={"org_slug": org.slug, "org_name": org.name},
        )
        db.commit()
        db.refresh(admin_user)
        return OrgConfigService.get_organization_out(db, tenant_id=org.id), admin_user

    # ------------------------------------------------------------------
    # Categories
    # ------------------------------------------------------------------
    @staticmethod
    def list_categories(
        db: Session,
        *,
        tenant_id: UUID,
        include_inactive: bool = False,
    ) -> list[ExpenseCategory]:
        stmt = (
            select(ExpenseCategory)
            .where(ExpenseCategory.tenant_id == tenant_id)
            .order_by(ExpenseCategory.display_order.asc(), ExpenseCategory.code.asc())
        )
        if not include_inactive:
            stmt = stmt.where(ExpenseCategory.is_active.is_(True))
        return list(db.scalars(stmt).all())

    @staticmethod
    def create_category(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        payload: ExpenseCategoryCreateIn,
    ) -> ExpenseCategory:
        existing = db.scalar(
            select(ExpenseCategory).where(
                ExpenseCategory.tenant_id == tenant_id,
                ExpenseCategory.code == payload.code,
            )
        )
        if existing is not None:
            raise ConflictError(f"Category code '{payload.code}' already exists in this organization.")
        cat = ExpenseCategory(
            tenant_id=tenant_id,
            code=payload.code,
            label=payload.label.strip(),
            description=payload.description,
            canonical_archetype=payload.canonical_archetype,
            aliases_json=[a.strip().lower() for a in payload.aliases_json if a.strip()],
            display_order=payload.display_order,
            requires_receipt_default=payload.requires_receipt_default,
            is_active=payload.is_active,
        )
        db.add(cat)
        db.flush()
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.category_created",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"category_id": str(cat.id), "code": cat.code, "label": cat.label},
        )
        db.commit()
        db.refresh(cat)
        return cat

    @staticmethod
    def update_category(
        db: Session,
        *,
        tenant_id: UUID,
        category_id: UUID,
        actor: User,
        payload: ExpenseCategoryUpdateIn,
    ) -> ExpenseCategory:
        cat = db.scalar(
            select(ExpenseCategory).where(
                ExpenseCategory.id == category_id,
                ExpenseCategory.tenant_id == tenant_id,
            )
        )
        if cat is None:
            raise NotFoundError(f"Category '{category_id}' not found.")
        updates = payload.model_dump(exclude_unset=True)
        for key, value in updates.items():
            if key == "label" and isinstance(value, str):
                value = value.strip()
            if key == "aliases_json" and isinstance(value, list):
                value = [str(a).strip().lower() for a in value if str(a).strip()]
            setattr(cat, key, value)
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.category_updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"category_id": str(cat.id), "code": cat.code, "updated_fields": sorted(updates.keys())},
        )
        db.commit()
        db.refresh(cat)
        return cat

    @staticmethod
    def delete_category(
        db: Session,
        *,
        tenant_id: UUID,
        category_id: UUID,
        actor: User,
    ) -> None:
        cat = db.scalar(
            select(ExpenseCategory).where(
                ExpenseCategory.id == category_id,
                ExpenseCategory.tenant_id == tenant_id,
            )
        )
        if cat is None:
            raise NotFoundError(f"Category '{category_id}' not found.")
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.category_deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"category_id": str(cat.id), "code": cat.code},
        )
        db.delete(cat)
        db.commit()

    # ------------------------------------------------------------------
    # Field Definitions (fields, declarations, attachments)
    # ------------------------------------------------------------------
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
            raise DomainValidationError(
                f"Source policy chunk '{chunk_id}' does not exist in this organization."
            )

    @staticmethod
    def list_fields(
        db: Session,
        *,
        tenant_id: UUID,
        category_code: str | None = None,
        kind: str | None = None,
        include_inactive: bool = False,
    ) -> list[FieldDefinition]:
        stmt = (
            select(FieldDefinition)
            .where(FieldDefinition.tenant_id == tenant_id)
            .order_by(FieldDefinition.category_code.asc(), FieldDefinition.display_order.asc())
        )
        if category_code is not None:
            norm = category_code.strip().lower()
            stmt = stmt.where(FieldDefinition.category_code.in_([GLOBAL_CATEGORY_SCOPE, norm]))
        if kind is not None:
            stmt = stmt.where(FieldDefinition.kind == kind.strip().lower())
        if not include_inactive:
            stmt = stmt.where(FieldDefinition.is_active.is_(True))
        return list(db.scalars(stmt).all())

    @staticmethod
    def create_field(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        payload: FieldDefinitionCreateIn,
    ) -> FieldDefinition:
        existing = db.scalar(
            select(FieldDefinition).where(
                FieldDefinition.tenant_id == tenant_id,
                FieldDefinition.category_code == payload.category_code,
                FieldDefinition.field_key == payload.field_key,
            )
        )
        if existing is not None:
            raise ConflictError(
                f"Field '{payload.field_key}' already exists for scope '{payload.category_code}'."
            )
        OrgConfigService._verify_source_chunk(db, tenant_id=tenant_id, chunk_id=payload.source_chunk_id)

        fdef = FieldDefinition(
            tenant_id=tenant_id,
            category_code=payload.category_code,
            field_key=payload.field_key,
            kind=payload.kind,
            label=payload.label.strip(),
            description=payload.description,
            field_type=payload.field_type,
            widget_hint=payload.widget_hint,
            options_json=[opt.model_dump() for opt in payload.options_json],
            lookup_source=payload.lookup_source.strip().lower() if payload.lookup_source else None,
            is_required=payload.is_required,
            visible_when=payload.visible_when,
            required_when=payload.required_when,
            validation_json=payload.validation_json,
            extraction_hint=payload.extraction_hint,
            prompt_hint=payload.prompt_hint,
            source_chunk_id=payload.source_chunk_id,
            source_rule_code=payload.source_rule_code.strip().upper() if payload.source_rule_code else None,
            display_order=payload.display_order,
            is_active=payload.is_active,
        )
        db.add(fdef)
        db.flush()
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.field_created",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "field_id": str(fdef.id),
                "category_code": fdef.category_code,
                "field_key": fdef.field_key,
                "kind": fdef.kind,
            },
        )
        db.commit()
        db.refresh(fdef)
        return fdef

    @staticmethod
    def update_field(
        db: Session,
        *,
        tenant_id: UUID,
        field_id: UUID,
        actor: User,
        payload: FieldDefinitionUpdateIn,
    ) -> FieldDefinition:
        fdef = db.scalar(
            select(FieldDefinition).where(
                FieldDefinition.id == field_id,
                FieldDefinition.tenant_id == tenant_id,
            )
        )
        if fdef is None:
            raise NotFoundError(f"Field definition '{field_id}' not found.")
        updates = payload.model_dump(exclude_unset=True)
        if "source_chunk_id" in updates:
            OrgConfigService._verify_source_chunk(
                db, tenant_id=tenant_id, chunk_id=updates["source_chunk_id"]
            )
        for key, value in updates.items():
            if key == "label" and isinstance(value, str):
                value = value.strip()
            if key == "lookup_source" and isinstance(value, str):
                value = value.strip().lower() or None
            if key == "source_rule_code" and isinstance(value, str):
                value = value.strip().upper() or None
            setattr(fdef, key, value)
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.field_updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "field_id": str(fdef.id),
                "field_key": fdef.field_key,
                "updated_fields": sorted(updates.keys()),
            },
        )
        db.commit()
        db.refresh(fdef)
        return fdef

    @staticmethod
    def delete_field(
        db: Session,
        *,
        tenant_id: UUID,
        field_id: UUID,
        actor: User,
    ) -> None:
        fdef = db.scalar(
            select(FieldDefinition).where(
                FieldDefinition.id == field_id,
                FieldDefinition.tenant_id == tenant_id,
            )
        )
        if fdef is None:
            raise NotFoundError(f"Field definition '{field_id}' not found.")
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.field_deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"field_id": str(fdef.id), "field_key": fdef.field_key},
        )
        db.delete(fdef)
        db.commit()

    # ------------------------------------------------------------------
    # Master Data
    # ------------------------------------------------------------------
    @staticmethod
    def list_master_data(
        db: Session,
        *,
        tenant_id: UUID,
        data_type: str | None = None,
        include_inactive: bool = False,
    ) -> list[MasterDataItem]:
        stmt = (
            select(MasterDataItem)
            .where(MasterDataItem.tenant_id == tenant_id)
            .order_by(MasterDataItem.data_type.asc(), MasterDataItem.code.asc())
        )
        if data_type is not None:
            stmt = stmt.where(MasterDataItem.data_type == data_type.strip().lower().replace(" ", "_"))
        if not include_inactive:
            stmt = stmt.where(MasterDataItem.is_active.is_(True))
        return list(db.scalars(stmt).all())

    @staticmethod
    def create_master_data(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        payload: MasterDataItemCreateIn,
    ) -> MasterDataItem:
        existing = db.scalar(
            select(MasterDataItem).where(
                MasterDataItem.tenant_id == tenant_id,
                MasterDataItem.data_type == payload.data_type,
                MasterDataItem.code == payload.code,
            )
        )
        if existing is not None:
            raise ConflictError(
                f"Master data item '{payload.data_type}:{payload.code}' already exists in this organization."
            )
        item = MasterDataItem(
            tenant_id=tenant_id,
            data_type=payload.data_type,
            code=payload.code,
            label=payload.label.strip(),
            attributes_json=payload.attributes_json,
            is_active=payload.is_active,
        )
        db.add(item)
        db.flush()
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.master_data_created",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"item_id": str(item.id), "data_type": item.data_type, "code": item.code},
        )
        db.commit()
        db.refresh(item)
        return item

    @staticmethod
    def bulk_upsert_master_data(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        items: list[MasterDataItemCreateIn],
    ) -> list[MasterDataItem]:
        results: list[MasterDataItem] = []
        for entry in items:
            existing = db.scalar(
                select(MasterDataItem).where(
                    MasterDataItem.tenant_id == tenant_id,
                    MasterDataItem.data_type == entry.data_type,
                    MasterDataItem.code == entry.code,
                )
            )
            if existing is not None:
                existing.label = entry.label.strip()
                existing.attributes_json = entry.attributes_json
                existing.is_active = entry.is_active
                results.append(existing)
            else:
                new_item = MasterDataItem(
                    tenant_id=tenant_id,
                    data_type=entry.data_type,
                    code=entry.code,
                    label=entry.label.strip(),
                    attributes_json=entry.attributes_json,
                    is_active=entry.is_active,
                )
                db.add(new_item)
                results.append(new_item)
        db.flush()
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.master_data_bulk_upserted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"count": len(results)},
        )
        db.commit()
        for row in results:
            db.refresh(row)
        return results

    @staticmethod
    def update_master_data(
        db: Session,
        *,
        tenant_id: UUID,
        item_id: UUID,
        actor: User,
        payload: MasterDataItemUpdateIn,
    ) -> MasterDataItem:
        item = db.scalar(
            select(MasterDataItem).where(
                MasterDataItem.id == item_id,
                MasterDataItem.tenant_id == tenant_id,
            )
        )
        if item is None:
            raise NotFoundError(f"Master data item '{item_id}' not found.")
        updates = payload.model_dump(exclude_unset=True)
        for key, value in updates.items():
            if key == "label" and isinstance(value, str):
                value = value.strip()
            setattr(item, key, value)
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.master_data_updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"item_id": str(item.id), "updated_fields": sorted(updates.keys())},
        )
        db.commit()
        db.refresh(item)
        return item

    @staticmethod
    def delete_master_data(
        db: Session,
        *,
        tenant_id: UUID,
        item_id: UUID,
        actor: User,
    ) -> None:
        item = db.scalar(
            select(MasterDataItem).where(
                MasterDataItem.id == item_id,
                MasterDataItem.tenant_id == tenant_id,
            )
        )
        if item is None:
            raise NotFoundError(f"Master data item '{item_id}' not found.")
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.master_data_deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"item_id": str(item.id), "data_type": item.data_type, "code": item.code},
        )
        db.delete(item)
        db.commit()

    # ------------------------------------------------------------------
    # Approval Policies (metadata layered atop Docket's deterministic router)
    # ------------------------------------------------------------------
    @staticmethod
    def list_approval_policies(
        db: Session,
        *,
        tenant_id: UUID,
        include_inactive: bool = False,
    ) -> list[ApprovalPolicy]:
        stmt = (
            select(ApprovalPolicy)
            .where(ApprovalPolicy.tenant_id == tenant_id)
            .order_by(ApprovalPolicy.priority.asc(), ApprovalPolicy.code.asc())
        )
        if not include_inactive:
            stmt = stmt.where(ApprovalPolicy.is_active.is_(True))
        return list(db.scalars(stmt).all())

    @staticmethod
    def create_approval_policy(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        payload: ApprovalPolicyCreateIn,
    ) -> ApprovalPolicy:
        existing = db.scalar(
            select(ApprovalPolicy).where(
                ApprovalPolicy.tenant_id == tenant_id,
                ApprovalPolicy.code == payload.code,
            )
        )
        if existing is not None:
            raise ConflictError(f"Approval policy '{payload.code}' already exists in this organization.")
        policy = ApprovalPolicy(
            tenant_id=tenant_id,
            code=payload.code,
            name=payload.name.strip(),
            priority=payload.priority,
            when_predicate=payload.when_predicate,
            steps_json=[step.model_dump() for step in payload.steps_json],
            is_active=payload.is_active,
        )
        db.add(policy)
        db.flush()
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.approval_policy_created",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"policy_id": str(policy.id), "code": policy.code},
        )
        db.commit()
        db.refresh(policy)
        return policy

    @staticmethod
    def update_approval_policy(
        db: Session,
        *,
        tenant_id: UUID,
        policy_id: UUID,
        actor: User,
        payload: ApprovalPolicyUpdateIn,
    ) -> ApprovalPolicy:
        policy = db.scalar(
            select(ApprovalPolicy).where(
                ApprovalPolicy.id == policy_id,
                ApprovalPolicy.tenant_id == tenant_id,
            )
        )
        if policy is None:
            raise NotFoundError(f"Approval policy '{policy_id}' not found.")
        updates = payload.model_dump(exclude_unset=True)
        for key, value in updates.items():
            if key == "name" and isinstance(value, str):
                value = value.strip()
            setattr(policy, key, value)
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.approval_policy_updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"policy_id": str(policy.id), "updated_fields": sorted(updates.keys())},
        )
        db.commit()
        db.refresh(policy)
        return policy

    @staticmethod
    def delete_approval_policy(
        db: Session,
        *,
        tenant_id: UUID,
        policy_id: UUID,
        actor: User,
    ) -> None:
        policy = db.scalar(
            select(ApprovalPolicy).where(
                ApprovalPolicy.id == policy_id,
                ApprovalPolicy.tenant_id == tenant_id,
            )
        )
        if policy is None:
            raise NotFoundError(f"Approval policy '{policy_id}' not found.")
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.approval_policy_deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"policy_id": str(policy.id), "code": policy.code},
        )
        db.delete(policy)
        db.commit()

    # ------------------------------------------------------------------
    # Config Version Publishing (immutable snapshots)
    # ------------------------------------------------------------------
    @staticmethod
    def list_config_versions(db: Session, *, tenant_id: UUID) -> list[OrgConfigVersion]:
        return list(
            db.scalars(
                select(OrgConfigVersion)
                .where(OrgConfigVersion.tenant_id == tenant_id)
                .order_by(OrgConfigVersion.version.desc())
            ).all()
        )

    @staticmethod
    def publish_config_version(
        db: Session,
        *,
        tenant_id: UUID,
        actor: User,
        summary: str | None = None,
    ) -> OrgConfigVersion:
        """Freeze current active org categories, fields, and approval policies into an immutable version."""
        org = db.get(Organization, tenant_id)
        if org is None:
            raise NotFoundError(f"Organization '{tenant_id}' not found.")

        max_ver = int(
            db.scalar(
                select(func.max(OrgConfigVersion.version)).where(OrgConfigVersion.tenant_id == tenant_id)
            )
            or 0
        )
        next_ver = max_ver + 1

        prev_published = list(
            db.scalars(
                select(OrgConfigVersion).where(
                    OrgConfigVersion.tenant_id == tenant_id,
                    OrgConfigVersion.status == "published",
                )
            ).all()
        )
        for prev in prev_published:
            prev.status = "archived"

        categories = OrgConfigService.list_categories(db, tenant_id=tenant_id, include_inactive=False)
        fields = OrgConfigService.list_fields(db, tenant_id=tenant_id, include_inactive=False)
        approvals = OrgConfigService.list_approval_policies(db, tenant_id=tenant_id, include_inactive=False)

        snapshot = {
            "organization": {
                "slug": org.slug,
                "name": org.name,
                "default_currency": org.default_currency,
                "country_code": org.country_code,
                "tax_regime": org.tax_regime,
            },
            "categories": [
                {
                    "code": c.code,
                    "label": c.label,
                    "canonical_archetype": c.canonical_archetype,
                    "aliases": list(c.aliases_json or []),
                    "requires_receipt_default": c.requires_receipt_default,
                }
                for c in categories
            ],
            "fields": [
                {
                    "category_code": f.category_code,
                    "field_key": f.field_key,
                    "kind": f.kind,
                    "label": f.label,
                    "field_type": f.field_type,
                    "widget_hint": f.widget_hint,
                    "lookup_source": f.lookup_source,
                    "is_required": f.is_required,
                    "visible_when": f.visible_when,
                    "required_when": f.required_when,
                    "validation": dict(f.validation_json or {}),
                    "source_chunk_id": str(f.source_chunk_id) if f.source_chunk_id else None,
                    "source_rule_code": f.source_rule_code,
                }
                for f in fields
            ],
            "approval_policies": [
                {
                    "code": ap.code,
                    "name": ap.name,
                    "priority": ap.priority,
                    "when_predicate": ap.when_predicate,
                    "steps": list(ap.steps_json or []),
                }
                for ap in approvals
            ],
        }

        cfg_ver = OrgConfigVersion(
            tenant_id=tenant_id,
            version=next_ver,
            status="published",
            summary=summary.strip() if summary else f"Published configuration v{next_ver}",
            schema_snapshot_json=snapshot,
            published_by=actor.id,
            published_at=utcnow(),
        )
        db.add(cfg_ver)
        db.flush()

        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.config_published",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "config_version_id": str(cfg_ver.id),
                "version": next_ver,
                "categories_count": len(categories),
                "fields_count": len(fields),
                "approval_policies_count": len(approvals),
            },
        )
        db.commit()
        db.refresh(cfg_ver)
        return cfg_ver

    # ------------------------------------------------------------------
    # Tenant Users & Employee Profile Management
    # ------------------------------------------------------------------
    @staticmethod
    def list_users(db: Session, *, tenant_id: UUID) -> list[User]:
        return list(
            db.scalars(
                select(User)
                .where(User.tenant_id == tenant_id)
                .order_by(User.full_name.asc(), User.email.asc())
            ).all()
        )

    @staticmethod
    def update_user_profile(
        db: Session,
        *,
        tenant_id: UUID,
        user_id: UUID,
        actor: User,
        payload: OrgUserProfileUpdateIn,
    ) -> User:
        target = db.scalar(select(User).where(User.id == user_id, User.tenant_id == tenant_id))
        if target is None:
            raise NotFoundError(f"User '{user_id}' not found in this organization.")
        updates = payload.model_dump(exclude_unset=True)
        if updates.get("manager_id") is not None:
            mgr = db.scalar(select(User).where(User.id == updates["manager_id"], User.tenant_id == tenant_id))
            if mgr is None:
                raise DomainValidationError("Manager must belong to the same organization.")
        for key, value in updates.items():
            if key == "full_name" and isinstance(value, str):
                value = value.strip()
            setattr(target, key, value)
        AuditService.record_event(
            db,
            tenant_id=tenant_id,
            event_type="org.user_profile_updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"target_user_id": str(target.id), "updated_fields": sorted(updates.keys())},
        )
        db.commit()
        db.refresh(target)
        return target

    # ------------------------------------------------------------------
    # Runtime Contract Resolution
    # ------------------------------------------------------------------
    @staticmethod
    def resolve_contract(
        db: Session,
        *,
        actor: User,
        payload: ResolveContractIn,
    ) -> ResolvedSubmissionContractOut:
        employee_ctx = (
            payload.simulated_employee
            if (payload.simulated_employee is not None and actor.role == UserRole.ADMIN)
            else actor
        )
        return resolve_submission_contract(
            db,
            tenant_id=actor.tenant_id,
            category=payload.category,
            currency=payload.currency,
            total_amount=payload.total_amount,
            expense_date=payload.expense_date or date.today(),
            employee=employee_ctx,
            vendor_gstin=payload.vendor_gstin,
            has_receipt=payload.has_receipt,
            attached_doc_types=payload.attached_doc_types,
            fields=payload.fields,
            declarations=payload.declarations,
        )
