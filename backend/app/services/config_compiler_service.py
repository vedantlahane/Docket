"""Service layer for compiling policy chunks into staged ConfigProposals and publishing approved diffs."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.adapters.llm import LLMProvider
from backend.app.config_engine.constants import (
    CANONICAL_ARCHETYPES,
    GLOBAL_CATEGORY_SCOPE,
    SUPPORTED_FIELD_TYPES,
    SUPPORTED_PER_UNIT_BASES,
    SUPPORTED_WIDGET_HINTS,
)
from backend.app.config_engine.predicates import validate_predicate
from backend.app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from backend.app.db.base import utcnow
from backend.app.db.models import (
    ApprovalPolicy,
    ConfigProposal,
    ConfigProposalItem,
    ExpenseCategory,
    FieldDefinition,
    OrgConfigVersion,
    Policy,
    PolicyChunk,
    PolicyRule,
    User,
)
from backend.app.ingestion.config_compiler import compile_policy_to_proposal
from backend.app.schemas.common import ActorType, UserRole
from backend.app.schemas.config_compiler import (
    ConfigProposalItemOut,
    ConfigProposalOut,
    ProposalBulkDecideIn,
    ProposalCompileIn,
    ProposalItemReviewIn,
    ProposalPublishIn,
    ProposalPublishResultOut,
)
from backend.app.services.audit_service import AuditService
from backend.app.services.org_config_service import OrgConfigService


def _to_decimal_or_none(value: Any) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).replace(",", "").strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise DomainValidationError(f"Invalid decimal amount '{value}'.") from None


def _snapshot_existing_entity(
    db: Session,
    *,
    tenant_id: UUID,
    item_type: str,
    payload: dict[str, Any],
) -> tuple[str, dict[str, Any] | None]:
    """Compare a compiled candidate against live tenant configuration.

    Returns ``(operation, existing_payload_json)`` where ``operation`` is one of
    ``'create'``, ``'update'``, ``'unchanged'``, or ``'conflict'``.
    """
    if item_type == "category":
        code = str(payload.get("code") or "").strip().lower()
        row = db.scalar(
            select(ExpenseCategory).where(
                ExpenseCategory.tenant_id == tenant_id, ExpenseCategory.code == code
            )
        )
        if row is None:
            return "create", None
        existing = {
            "code": row.code,
            "label": row.label,
            "canonical_archetype": row.canonical_archetype,
            "aliases_json": list(row.aliases_json or []),
            "requires_receipt_default": row.requires_receipt_default,
        }
        same = existing["label"] == payload.get("label") and existing["canonical_archetype"] == payload.get(
            "canonical_archetype"
        )
        return ("unchanged" if same else "update"), existing

    if item_type in {"field", "declaration", "attachment"}:
        cat_code = str(payload.get("category_code") or GLOBAL_CATEGORY_SCOPE).strip().lower()
        fkey = str(payload.get("field_key") or "").strip().lower()
        f_row = db.scalar(
            select(FieldDefinition).where(
                FieldDefinition.tenant_id == tenant_id,
                FieldDefinition.category_code == cat_code,
                FieldDefinition.field_key == fkey,
            )
        )
        if f_row is None:
            return "create", None
        existing = {
            "category_code": f_row.category_code,
            "field_key": f_row.field_key,
            "kind": f_row.kind,
            "label": f_row.label,
            "field_type": f_row.field_type,
            "widget_hint": f_row.widget_hint,
            "lookup_source": f_row.lookup_source,
            "is_required": f_row.is_required,
            "required_when": f_row.required_when,
            "visible_when": f_row.visible_when,
        }
        same = (
            existing["kind"] == payload.get("kind")
            and existing["is_required"] == bool(payload.get("is_required", existing["is_required"]))
            and existing["required_when"] == payload.get("required_when")
        )
        return ("unchanged" if same else "update"), existing

    if item_type == "rule":
        rcode = str(payload.get("rule_code") or "").strip().upper()
        r_row = db.scalar(
            select(PolicyRule).where(
                PolicyRule.tenant_id == tenant_id,
                PolicyRule.rule_code == rcode,
                PolicyRule.is_active.is_(True),
            )
        )
        if r_row is None:
            # Also check for another verified rule covering same (category, currency, per_unit)
            cat = str(payload.get("category") or "").strip().lower()
            ccy = str(payload.get("currency") or "INR").strip().upper()
            pu = payload.get("per_unit")
            similar = db.scalar(
                select(PolicyRule).where(
                    PolicyRule.tenant_id == tenant_id,
                    PolicyRule.category == cat,
                    PolicyRule.currency == ccy,
                    PolicyRule.is_active.is_(True),
                    PolicyRule.is_verified.is_(True),
                )
            )
            if (
                similar is not None
                and similar.per_unit == pu
                and similar.scope_predicate == payload.get("scope_predicate")
            ):
                existing_sim = {
                    "rule_code": similar.rule_code,
                    "name": similar.name,
                    "category": similar.category,
                    "currency": similar.currency,
                    "max_amount": f"{similar.max_amount:.2f}" if similar.max_amount is not None else None,
                    "per_unit": similar.per_unit,
                    "requires_receipt_over": (
                        f"{similar.requires_receipt_over:.2f}"
                        if similar.requires_receipt_over is not None
                        else None
                    ),
                    "approval_role_required": similar.approval_role_required.value,
                    "is_verified": similar.is_verified,
                }
                return "conflict", existing_sim
            return "create", None

        existing = {
            "rule_code": r_row.rule_code,
            "name": r_row.name,
            "category": r_row.category,
            "currency": r_row.currency,
            "max_amount": f"{r_row.max_amount:.2f}" if r_row.max_amount is not None else None,
            "per_unit": r_row.per_unit,
            "requires_receipt_over": (
                f"{r_row.requires_receipt_over:.2f}" if r_row.requires_receipt_over is not None else None
            ),
            "approval_role_required": r_row.approval_role_required.value,
            "scope_predicate": r_row.scope_predicate,
            "is_verified": r_row.is_verified,
        }
        same = (
            existing["max_amount"] == payload.get("max_amount")
            and existing["per_unit"] == payload.get("per_unit")
            and existing["requires_receipt_over"] == payload.get("requires_receipt_over")
            and existing["scope_predicate"] == payload.get("scope_predicate")
        )
        if same and r_row.is_verified:
            return "unchanged", existing
        if same and not r_row.is_verified:
            return "update", existing
        return ("conflict" if r_row.is_verified else "update"), existing

    # approval_policy
    ap_code = str(payload.get("code") or "").strip().upper()
    ap_row = db.scalar(
        select(ApprovalPolicy).where(
            ApprovalPolicy.tenant_id == tenant_id,
            ApprovalPolicy.code == ap_code,
        )
    )
    if ap_row is None:
        return "create", None
    existing = {
        "code": ap_row.code,
        "name": ap_row.name,
        "priority": ap_row.priority,
        "when_predicate": ap_row.when_predicate,
        "steps_json": list(ap_row.steps_json or []),
    }
    same = existing["when_predicate"] == payload.get("when_predicate") and existing[
        "steps_json"
    ] == payload.get("steps_json")
    return ("unchanged" if same else "update"), existing


def _validate_edited_payload(item_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(payload)
    for pred_key in ("scope_predicate", "required_when", "visible_when", "when_predicate"):
        if pred_key in cleaned and cleaned[pred_key] is not None:
            cleaned[pred_key] = validate_predicate(cleaned[pred_key])

    if item_type == "category":
        code = str(cleaned.get("code") or "").strip().lower()
        if not code:
            raise DomainValidationError("Category 'code' is required.")
        arch = str(cleaned.get("canonical_archetype") or "generic").strip().lower()
        if arch not in CANONICAL_ARCHETYPES:
            raise DomainValidationError(f"Unsupported canonical_archetype '{arch}'.")
        cleaned["code"] = code
        cleaned["canonical_archetype"] = arch
    elif item_type in {"field", "declaration", "attachment"}:
        if not str(cleaned.get("field_key") or "").strip():
            raise DomainValidationError("Field 'field_key' is required.")
        ftype = str(cleaned.get("field_type") or "text").strip().lower()
        if ftype not in SUPPORTED_FIELD_TYPES:
            raise DomainValidationError(f"Unsupported field_type '{ftype}'.")
        widget = str(cleaned.get("widget_hint") or "input").strip().lower()
        if widget not in SUPPORTED_WIDGET_HINTS:
            raise DomainValidationError(f"Unsupported widget_hint '{widget}'.")
        cleaned["field_type"] = ftype
        cleaned["widget_hint"] = widget
        cleaned["kind"] = item_type
    elif item_type == "rule":
        if not str(cleaned.get("rule_code") or "").strip():
            raise DomainValidationError("Rule 'rule_code' is required.")
        pu = cleaned.get("per_unit")
        if pu is not None and pu != "" and str(pu).strip().lower() not in SUPPORTED_PER_UNIT_BASES:
            raise DomainValidationError(f"Unsupported per_unit '{pu}'.")
        if "max_amount" in cleaned and cleaned["max_amount"] is not None:
            dec_max = _to_decimal_or_none(cleaned["max_amount"])
            cleaned["max_amount"] = f"{dec_max:.2f}" if dec_max is not None else None
        if "requires_receipt_over" in cleaned and cleaned["requires_receipt_over"] is not None:
            dec_rec = _to_decimal_or_none(cleaned["requires_receipt_over"])
            cleaned["requires_receipt_over"] = f"{dec_rec:.2f}" if dec_rec is not None else None
    elif item_type == "approval_policy":
        if not str(cleaned.get("code") or "").strip():
            raise DomainValidationError("Approval policy 'code' is required.")
        steps = cleaned.get("steps_json")
        if not isinstance(steps, list) or not steps:
            raise DomainValidationError("Approval policy requires a non-empty 'steps_json' list.")
    return cleaned


def _load_proposal(db: Session, *, proposal_id: UUID, tenant_id: UUID) -> ConfigProposal:
    proposal = db.scalar(
        select(ConfigProposal)
        .where(ConfigProposal.id == proposal_id, ConfigProposal.tenant_id == tenant_id)
        .options(selectinload(ConfigProposal.items))
        .execution_options(populate_existing=True)
    )
    if proposal is None:
        raise NotFoundError(f"Config proposal '{proposal_id}' not found.")
    return proposal


def _to_proposal_out(db: Session, proposal: ConfigProposal) -> ConfigProposalOut:
    policy = db.get(Policy, proposal.policy_id)
    sorted_items = sorted(proposal.items, key=lambda it: (it.item_type, it.target_key))
    return ConfigProposalOut(
        id=proposal.id,
        tenant_id=proposal.tenant_id,
        policy_id=proposal.policy_id,
        policy_title=policy.title if policy else None,
        policy_version=proposal.policy_version,
        base_config_version_id=proposal.base_config_version_id,
        base_config_version=proposal.base_config_version,
        status=proposal.status,  # type: ignore[arg-type]
        compiler_engine=proposal.compiler_engine,
        source_chunk_hashes_json=dict(proposal.source_chunk_hashes_json or {}),
        diff_summary_json=dict(proposal.diff_summary_json or {}),
        summary=proposal.summary,
        warnings_json=list(proposal.warnings_json or []),
        created_by=proposal.created_by,
        reviewed_by=proposal.reviewed_by,
        reviewed_at=proposal.reviewed_at,
        published_config_version_id=proposal.published_config_version_id,
        created_at=proposal.created_at,
        updated_at=proposal.updated_at,
        items=[ConfigProposalItemOut.model_validate(it) for it in sorted_items],
    )


class ConfigCompilerService:
    """Compiles policies into staged ConfigProposals and applies admin-approved items atomically."""

    @staticmethod
    def compile_proposal(
        db: Session,
        *,
        actor: User,
        payload: ProposalCompileIn,
        llm: LLMProvider | None = None,
    ) -> ConfigProposalOut:
        policy = db.scalar(
            select(Policy).where(
                Policy.id == payload.policy_id,
                Policy.tenant_id == actor.tenant_id,
                Policy.deleted_at.is_(None),
            )
        )
        if policy is None:
            raise NotFoundError(f"Policy '{payload.policy_id}' not found.")

        all_chunks = list(
            db.scalars(
                select(PolicyChunk)
                .where(PolicyChunk.policy_id == policy.id, PolicyChunk.tenant_id == actor.tenant_id)
                .order_by(PolicyChunk.page_number.asc(), PolicyChunk.chunk_index.asc())
            ).all()
        )
        if not all_chunks:
            raise DomainValidationError(
                "Policy has no indexed chunks yet. Run ingestion before compiling configuration."
            )

        current_hashes = {
            str(ch.id): (ch.content_hash or "") for ch in all_chunks if ch.content_hash is not None
        }
        # Incremental diffing: reuse content_hash values from prior proposals for the same policy title series
        prior_hashes: set[str] = set()
        if payload.incremental:
            prior_proposals = list(
                db.scalars(
                    select(ConfigProposal)
                    .join(Policy, Policy.id == ConfigProposal.policy_id)
                    .where(
                        ConfigProposal.tenant_id == actor.tenant_id,
                        Policy.title == policy.title,
                        ConfigProposal.status.in_(["published", "partially_published"]),
                    )
                    .order_by(ConfigProposal.created_at.desc())
                    .limit(5)
                ).all()
            )
            for pp in prior_proposals:
                prior_hashes.update(str(h) for h in (pp.source_chunk_hashes_json or {}).values() if h)

        chunks_to_compile = (
            [ch for ch in all_chunks if not ch.content_hash or ch.content_hash not in prior_hashes]
            if prior_hashes
            else all_chunks
        )
        skipped_chunks = len(all_chunks) - len(chunks_to_compile)

        existing_cat_codes = {
            c.code.lower()
            for c in db.scalars(
                select(ExpenseCategory).where(
                    ExpenseCategory.tenant_id == actor.tenant_id,
                    ExpenseCategory.is_active.is_(True),
                )
            ).all()
        }
        latest_pub = db.scalar(
            select(OrgConfigVersion)
            .where(OrgConfigVersion.tenant_id == actor.tenant_id, OrgConfigVersion.status == "published")
            .order_by(OrgConfigVersion.version.desc())
            .limit(1)
        )

        bundle = compile_policy_to_proposal(
            policy_id=policy.id,
            policy_title=policy.title,
            default_category=policy.category,
            chunks=chunks_to_compile,
            existing_category_codes=existing_cat_codes,
            llm=llm,
        )

        proposal_id = uuid.uuid4()
        proposal = ConfigProposal(
            id=proposal_id,
            tenant_id=actor.tenant_id,
            policy_id=policy.id,
            policy_version=policy.version,
            base_config_version_id=latest_pub.id if latest_pub else None,
            base_config_version=latest_pub.version if latest_pub else None,
            status="draft",
            compiler_engine=bundle.compiler_engine,
            source_chunk_hashes_json=current_hashes,
            diff_summary_json={},
            summary=payload.summary or f"Compiled from {policy.title} ({policy.version})",
            warnings_json=list(bundle.warnings),
            created_by=actor.id,
        )
        db.add(proposal)
        db.flush()

        op_counts: dict[str, int] = {"create": 0, "update": 0, "unchanged": 0, "conflict": 0}
        for cand in bundle.items:
            op, existing_snap = _snapshot_existing_entity(
                db,
                tenant_id=actor.tenant_id,
                item_type=cand.item_type,
                payload=cand.payload,
            )
            op_counts[op] = op_counts.get(op, 0) + 1
            item_status = "pending" if op != "unchanged" else "rejected"
            note = "Already matches active org configuration." if op == "unchanged" else None
            db.add(
                ConfigProposalItem(
                    id=uuid.uuid4(),
                    proposal_id=proposal.id,
                    tenant_id=actor.tenant_id,
                    item_type=cand.item_type,
                    operation=op,
                    target_key=cand.target_key[:160],
                    title=cand.title[:200],
                    proposed_payload_json=cand.payload,
                    existing_payload_json=existing_snap,
                    source_chunk_id=cand.source_chunk_id,
                    source_section=cand.source_section[:200] if cand.source_section else None,
                    source_page=cand.source_page,
                    source_excerpt=cand.source_excerpt,
                    citation_verified=cand.citation_verified,
                    confidence=cand.confidence,
                    status=item_status,
                    reviewer_note=note,
                )
            )

        proposal.diff_summary_json = {
            **op_counts,
            "total_items": len(bundle.items),
            "total_chunks": len(all_chunks),
            "compiled_chunks": len(chunks_to_compile),
            "skipped_unchanged_chunks": skipped_chunks,
        }
        AuditService.record_event(
            db,
            tenant_id=actor.tenant_id,
            event_type="config.proposal_compiled",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "proposal_id": str(proposal.id),
                "policy_id": str(policy.id),
                "policy_version": policy.version,
                "compiler_engine": bundle.compiler_engine,
                "diff_summary": proposal.diff_summary_json,
            },
        )
        db.commit()
        loaded = _load_proposal(db, proposal_id=proposal.id, tenant_id=actor.tenant_id)
        return _to_proposal_out(db, loaded)

    @staticmethod
    def list_proposals(
        db: Session,
        *,
        tenant_id: UUID,
        status: str | None = None,
        policy_id: UUID | None = None,
    ) -> list[ConfigProposalOut]:
        stmt = (
            select(ConfigProposal)
            .where(ConfigProposal.tenant_id == tenant_id)
            .options(selectinload(ConfigProposal.items))
            .order_by(ConfigProposal.created_at.desc())
        )
        if status:
            stmt = stmt.where(ConfigProposal.status == status.strip().lower())
        if policy_id is not None:
            stmt = stmt.where(ConfigProposal.policy_id == policy_id)
        rows = list(db.scalars(stmt).all())
        return [_to_proposal_out(db, row) for row in rows]

    @staticmethod
    def get_proposal(db: Session, *, proposal_id: UUID, tenant_id: UUID) -> ConfigProposalOut:
        row = _load_proposal(db, proposal_id=proposal_id, tenant_id=tenant_id)
        return _to_proposal_out(db, row)

    @staticmethod
    def review_item(
        db: Session,
        *,
        proposal_id: UUID,
        item_id: UUID,
        actor: User,
        payload: ProposalItemReviewIn,
    ) -> ConfigProposalOut:
        proposal = _load_proposal(db, proposal_id=proposal_id, tenant_id=actor.tenant_id)
        if proposal.status in {"published", "rejected"}:
            raise ConflictError(f"Proposal is '{proposal.status}' and can no longer be edited.")
        item = next((it for it in proposal.items if it.id == item_id), None)
        if item is None:
            raise NotFoundError(f"Proposal item '{item_id}' not found.")
        if item.status == "published":
            raise ConflictError("Published proposal items are immutable.")

        if payload.proposed_payload_json is not None:
            validated = _validate_edited_payload(item.item_type, payload.proposed_payload_json)
            item.proposed_payload_json = validated
            op, existing_snap = _snapshot_existing_entity(
                db,
                tenant_id=actor.tenant_id,
                item_type=item.item_type,
                payload=validated,
            )
            item.operation = op
            item.existing_payload_json = existing_snap

        if payload.reviewer_note is not None:
            item.reviewer_note = payload.reviewer_note.strip() or None

        if payload.status is not None:
            if payload.status == "approved" and not item.citation_verified and not payload.allow_unverified:
                raise DomainValidationError(
                    "Unverified citation items cannot be approved unless allow_unverified=true is confirmed."
                )
            item.status = payload.status

        AuditService.record_event(
            db,
            tenant_id=actor.tenant_id,
            event_type="config.proposal_item_reviewed",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "proposal_id": str(proposal.id),
                "item_id": str(item.id),
                "target_key": item.target_key,
                "status": item.status,
            },
        )
        db.commit()
        loaded = _load_proposal(db, proposal_id=proposal.id, tenant_id=actor.tenant_id)
        return _to_proposal_out(db, loaded)

    @staticmethod
    def bulk_decide(
        db: Session,
        *,
        proposal_id: UUID,
        actor: User,
        payload: ProposalBulkDecideIn,
    ) -> ConfigProposalOut:
        proposal = _load_proposal(db, proposal_id=proposal_id, tenant_id=actor.tenant_id)
        if proposal.status in {"published", "rejected"}:
            raise ConflictError(f"Proposal is '{proposal.status}' and can no longer be edited.")
        target_ids = set(payload.item_ids)
        new_status = "approved" if payload.action == "approve" else "rejected"
        changed = 0
        for item in proposal.items:
            if item.status == "published":
                continue
            if target_ids and item.id not in target_ids:
                continue
            if not target_ids and item.status != "pending":
                continue
            if new_status == "approved" and payload.only_verified and not item.citation_verified:
                continue
            item.status = new_status
            if payload.reviewer_note:
                item.reviewer_note = payload.reviewer_note.strip()
            changed += 1
        AuditService.record_event(
            db,
            tenant_id=actor.tenant_id,
            event_type="config.proposal_bulk_decided",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "proposal_id": str(proposal.id),
                "action": payload.action,
                "changed_count": changed,
            },
        )
        db.commit()
        loaded = _load_proposal(db, proposal_id=proposal.id, tenant_id=actor.tenant_id)
        return _to_proposal_out(db, loaded)

    @staticmethod
    def publish_proposal(
        db: Session,
        *,
        proposal_id: UUID,
        actor: User,
        payload: ProposalPublishIn,
    ) -> ProposalPublishResultOut:
        proposal = _load_proposal(db, proposal_id=proposal_id, tenant_id=actor.tenant_id)
        if proposal.status == "rejected":
            raise ConflictError("Rejected proposals cannot be published.")
        approved = [it for it in proposal.items if it.status == "approved"]
        if not approved:
            raise DomainValidationError("Approve at least one proposal item before publishing.")

        policy = db.get(Policy, proposal.policy_id)
        effective_dt = policy.effective_date if policy is not None else date.today()
        applied_counts: dict[str, int] = {
            "category": 0,
            "field": 0,
            "declaration": 0,
            "attachment": 0,
            "rule": 0,
            "approval_policy": 0,
        }
        org_config_touched = False

        # Apply categories first so subsequent fields/rules reference valid codes
        order = {
            "category": 0,
            "field": 1,
            "declaration": 2,
            "attachment": 3,
            "rule": 4,
            "approval_policy": 5,
        }
        for item in sorted(approved, key=lambda x: order.get(x.item_type, 9)):
            p = dict(item.proposed_payload_json or {})
            entity_id: str | None = None

            if item.item_type == "category":
                code = str(p["code"]).strip().lower()
                existing_cat = db.scalar(
                    select(ExpenseCategory).where(
                        ExpenseCategory.tenant_id == actor.tenant_id, ExpenseCategory.code == code
                    )
                )
                if existing_cat is not None:
                    existing_cat.label = str(p.get("label") or existing_cat.label)[:120]
                    existing_cat.canonical_archetype = str(
                        p.get("canonical_archetype") or existing_cat.canonical_archetype
                    )
                    existing_cat.aliases_json = list(p.get("aliases_json") or existing_cat.aliases_json)
                    existing_cat.is_active = True
                    entity_id = str(existing_cat.id)
                else:
                    cat = ExpenseCategory(
                        tenant_id=actor.tenant_id,
                        code=code,
                        label=str(p.get("label") or code)[:120],
                        canonical_archetype=str(p.get("canonical_archetype") or "generic"),
                        aliases_json=list(p.get("aliases_json") or []),
                        requires_receipt_default=bool(p.get("requires_receipt_default", True)),
                        is_active=True,
                    )
                    db.add(cat)
                    db.flush()
                    entity_id = str(cat.id)
                org_config_touched = True

            elif item.item_type in {"field", "declaration", "attachment"}:
                cat_code = str(p.get("category_code") or GLOBAL_CATEGORY_SCOPE).strip().lower()
                fkey = str(p["field_key"]).strip().lower()
                existing_fld = db.scalar(
                    select(FieldDefinition).where(
                        FieldDefinition.tenant_id == actor.tenant_id,
                        FieldDefinition.category_code == cat_code,
                        FieldDefinition.field_key == fkey,
                    )
                )
                req_when = validate_predicate(p.get("required_when")) if p.get("required_when") else None
                vis_when = validate_predicate(p.get("visible_when")) if p.get("visible_when") else None
                if existing_fld is not None:
                    existing_fld.kind = item.item_type
                    existing_fld.label = str(p.get("label") or existing_fld.label)[:160]
                    existing_fld.field_type = str(p.get("field_type") or existing_fld.field_type)
                    existing_fld.widget_hint = str(p.get("widget_hint") or existing_fld.widget_hint)
                    existing_fld.lookup_source = p.get("lookup_source") or existing_fld.lookup_source
                    existing_fld.is_required = bool(p.get("is_required", existing_fld.is_required))
                    existing_fld.required_when = req_when
                    existing_fld.visible_when = vis_when
                    existing_fld.prompt_hint = p.get("prompt_hint") or existing_fld.prompt_hint
                    existing_fld.source_chunk_id = item.source_chunk_id or existing_fld.source_chunk_id
                    existing_fld.is_active = True
                    entity_id = str(existing_fld.id)
                else:
                    fld = FieldDefinition(
                        tenant_id=actor.tenant_id,
                        category_code=cat_code,
                        field_key=fkey,
                        kind=item.item_type,
                        label=str(p.get("label") or fkey)[:160],
                        description=p.get("description"),
                        field_type=str(p.get("field_type") or "text"),
                        widget_hint=str(p.get("widget_hint") or "input"),
                        lookup_source=p.get("lookup_source"),
                        is_required=bool(p.get("is_required", item.item_type != "field")),
                        required_when=req_when,
                        visible_when=vis_when,
                        prompt_hint=p.get("prompt_hint"),
                        source_chunk_id=item.source_chunk_id,
                        is_active=True,
                    )
                    db.add(fld)
                    db.flush()
                    entity_id = str(fld.id)
                org_config_touched = True

            elif item.item_type == "rule":
                rcode = str(p["rule_code"]).strip().upper()[:64]
                existing_rule = db.scalar(
                    select(PolicyRule).where(
                        PolicyRule.tenant_id == actor.tenant_id,
                        PolicyRule.rule_code == rcode,
                        PolicyRule.is_active.is_(True),
                    )
                )
                role_str = str(p.get("approval_role_required") or "reviewer").strip().lower()
                role_enum = UserRole.ADMIN if role_str == "admin" else UserRole.REVIEWER
                scope_pred = (
                    validate_predicate(p.get("scope_predicate")) if p.get("scope_predicate") else None
                )
                max_amt = _to_decimal_or_none(p.get("max_amount"))
                rec_over = _to_decimal_or_none(p.get("requires_receipt_over"))
                if existing_rule is not None:
                    existing_rule.name = str(p.get("name") or existing_rule.name)[:200]
                    existing_rule.category = str(p.get("category") or existing_rule.category).strip().lower()
                    existing_rule.currency = str(p.get("currency") or existing_rule.currency).strip().upper()
                    existing_rule.max_amount = max_amt
                    existing_rule.per_unit = p.get("per_unit")
                    existing_rule.requires_receipt_over = rec_over
                    existing_rule.approval_role_required = role_enum
                    existing_rule.scope_predicate = scope_pred
                    existing_rule.required_fields_json = list(p.get("required_fields_json") or [])
                    existing_rule.required_doc_types_json = list(p.get("required_doc_types_json") or [])
                    existing_rule.required_declarations_json = list(p.get("required_declarations_json") or [])
                    existing_rule.source_chunk_id = item.source_chunk_id or existing_rule.source_chunk_id
                    existing_rule.source_excerpt = item.source_excerpt or existing_rule.source_excerpt
                    existing_rule.is_verified = True
                    entity_id = str(existing_rule.id)
                else:
                    rule = PolicyRule(
                        tenant_id=actor.tenant_id,
                        policy_id=proposal.policy_id,
                        rule_code=rcode,
                        name=str(p.get("name") or rcode)[:200],
                        category=str(p.get("category") or "general").strip().lower(),
                        currency=str(p.get("currency") or "INR").strip().upper()[:3],
                        max_amount=max_amt,
                        per_unit=p.get("per_unit"),
                        requires_receipt_over=rec_over,
                        approval_role_required=role_enum,
                        effective_date=effective_dt,
                        is_verified=True,
                        is_active=True,
                        scope_predicate=scope_pred,
                        required_fields_json=list(p.get("required_fields_json") or []),
                        required_doc_types_json=list(p.get("required_doc_types_json") or []),
                        required_declarations_json=list(p.get("required_declarations_json") or []),
                        source_chunk_id=item.source_chunk_id,
                        source_excerpt=item.source_excerpt,
                        conditions_json=dict(p.get("conditions_json") or {"auto_extracted": True}),
                    )
                    db.add(rule)
                    db.flush()
                    entity_id = str(rule.id)

            elif item.item_type == "approval_policy":
                ap_code = str(p["code"]).strip().upper()[:64]
                existing_ap = db.scalar(
                    select(ApprovalPolicy).where(
                        ApprovalPolicy.tenant_id == actor.tenant_id, ApprovalPolicy.code == ap_code
                    )
                )
                when_pred = validate_predicate(p.get("when_predicate")) if p.get("when_predicate") else None
                steps = list(p.get("steps_json") or [])
                if existing_ap is not None:
                    existing_ap.name = str(p.get("name") or existing_ap.name)[:200]
                    existing_ap.priority = int(p.get("priority", existing_ap.priority))
                    existing_ap.when_predicate = when_pred
                    existing_ap.steps_json = steps
                    existing_ap.is_active = True
                    entity_id = str(existing_ap.id)
                else:
                    ap = ApprovalPolicy(
                        tenant_id=actor.tenant_id,
                        code=ap_code,
                        name=str(p.get("name") or ap_code)[:200],
                        priority=int(p.get("priority", 100)),
                        when_predicate=when_pred,
                        steps_json=steps,
                        is_active=True,
                    )
                    db.add(ap)
                    db.flush()
                    entity_id = str(ap.id)
                org_config_touched = True

            item.status = "published"
            item.published_entity_id = entity_id
            applied_counts[item.item_type] = applied_counts.get(item.item_type, 0) + 1

        remaining_pending = any(it.status == "pending" for it in proposal.items)
        proposal.status = "partially_published" if remaining_pending else "published"
        proposal.reviewed_by = actor.id
        proposal.reviewed_at = utcnow()

        AuditService.record_event(
            db,
            tenant_id=actor.tenant_id,
            event_type="config.proposal_published",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "proposal_id": str(proposal.id),
                "applied_counts": applied_counts,
                "status": proposal.status,
            },
        )
        db.commit()

        published_ver_num: int | None = None
        published_ver_id: UUID | None = None
        if payload.publish_org_version and org_config_touched:
            ver_summary = payload.summary or f"Published proposal from {proposal.policy_version}"
            cfg_ver = OrgConfigService.publish_config_version(
                db,
                tenant_id=actor.tenant_id,
                actor=actor,
                summary=ver_summary,
            )
            published_ver_num = cfg_ver.version
            published_ver_id = cfg_ver.id
            prop_row = db.get(ConfigProposal, proposal.id)
            if prop_row is not None:
                prop_row.published_config_version_id = cfg_ver.id
                db.commit()

        loaded = _load_proposal(db, proposal_id=proposal.id, tenant_id=actor.tenant_id)
        return ProposalPublishResultOut(
            proposal=_to_proposal_out(db, loaded),
            applied_counts=applied_counts,
            published_config_version=published_ver_num,
            published_config_version_id=published_ver_id,
        )

    @staticmethod
    def reject_proposal(
        db: Session,
        *,
        proposal_id: UUID,
        actor: User,
        reason: str | None = None,
    ) -> ConfigProposalOut:
        proposal = _load_proposal(db, proposal_id=proposal_id, tenant_id=actor.tenant_id)
        if proposal.status == "published":
            raise ConflictError("Published proposals cannot be rejected.")
        proposal.status = "rejected"
        proposal.reviewed_by = actor.id
        proposal.reviewed_at = utcnow()
        for it in proposal.items:
            if it.status in {"pending", "approved"}:
                it.status = "rejected"
                if reason:
                    it.reviewer_note = reason.strip()
        AuditService.record_event(
            db,
            tenant_id=actor.tenant_id,
            event_type="config.proposal_rejected",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"proposal_id": str(proposal.id), "reason": reason},
        )
        db.commit()
        loaded = _load_proposal(db, proposal_id=proposal.id, tenant_id=actor.tenant_id)
        return _to_proposal_out(db, loaded)
