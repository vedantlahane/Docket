"""Claim submission, idempotency handling, status transitions, and retrieval."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.app.adapters.queue import QueueBackend
from backend.app.config_engine.resolver import resolve_submission_contract
from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthorizationError, ConflictError, NotFoundError
from backend.app.core.pagination import decode_time_uuid_cursor, encode_time_uuid_cursor
from backend.app.db.base import utcnow
from backend.app.db.models import Claim, ClaimLineItem, IdempotencyKey, User
from backend.app.schemas.claim import ClaimCreateIn
from backend.app.schemas.common import ActorType, ClaimStatus, RiskLevel, UserRole
from backend.app.services.audit_service import AuditService
from backend.app.services.ops_service import OpsService
from backend.app.utils.gst import clean_gstin


def compute_claim_fingerprint(
    *,
    vendor_name: str | None,
    total_amount: Decimal,
    invoice_date: date | None,
    invoice_number: str | None,
) -> str | None:
    """Compute a normalized SHA-256 fingerprint for duplicate claim detection."""
    if not vendor_name and not invoice_number:
        return None
    normalized_parts = [
        (vendor_name or "").strip().lower(),
        f"{total_amount:.2f}",
        invoice_date.isoformat() if invoice_date else "",
        (invoice_number or "").strip().lower(),
    ]
    raw = "|".join(normalized_parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class ClaimService:
    """Manages expense claim lifecycle, idempotency, and processing queue dispatch."""

    @staticmethod
    def _generate_claim_number() -> str:
        stamp = datetime.now(UTC).strftime("%Y%m%d")
        suffix = uuid.uuid4().hex[:6].upper()
        return f"CLM-{stamp}-{suffix}"

    @staticmethod
    def _load_claim_detail(db: Session, claim_id: UUID) -> Claim | None:
        stmt = (
            select(Claim)
            .where(Claim.id == claim_id)
            .options(
                selectinload(Claim.submitter),
                selectinload(Claim.line_items),
                selectinload(Claim.documents),
                selectinload(Claim.extracted_records),
                selectinload(Claim.extracted_fields),
            )
        )
        return db.scalar(stmt)

    @classmethod
    def create_claim(
        cls,
        db: Session,
        *,
        submitter: User,
        payload: ClaimCreateIn,
        idempotency_key: str | None,
        queue: QueueBackend,
        settings: Settings,
    ) -> tuple[Claim, bool]:
        """Create a claim idempotently and optionally queue asynchronous processing."""
        clean_key = idempotency_key.strip() if idempotency_key else None
        if clean_key == "":
            clean_key = None

        request_hash = hashlib.sha256(
            json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        if clean_key is not None:
            idem = db.scalar(
                select(IdempotencyKey).where(
                    IdempotencyKey.actor_id == submitter.id,
                    IdempotencyKey.scope == "claims:create",
                    IdempotencyKey.key == clean_key,
                    IdempotencyKey.expires_at > utcnow(),
                )
            )
            if idem is not None:
                if idem.request_hash != request_hash:
                    raise ConflictError("Idempotency-Key was already used with a different request payload.")
                if idem.resource_id is not None:
                    existing = cls._load_claim_detail(db, idem.resource_id)
                    if existing is not None:
                        return existing, False

            existing_claim = db.scalar(
                select(Claim)
                .where(Claim.submitter_id == submitter.id, Claim.idempotency_key == clean_key)
                .options(
                    selectinload(Claim.line_items),
                    selectinload(Claim.documents),
                    selectinload(Claim.extracted_records),
                )
            )
            if existing_claim is not None:
                return existing_claim, False

        tenant_id = submitter.tenant_id
        fingerprint = compute_claim_fingerprint(
            vendor_name=payload.vendor_name,
            total_amount=payload.total_amount,
            invoice_date=payload.invoice_date,
            invoice_number=payload.invoice_number,
        )
        contract = resolve_submission_contract(
            db,
            tenant_id=tenant_id,
            category=payload.category.strip().lower(),
            currency=payload.currency,
            total_amount=payload.total_amount,
            expense_date=payload.invoice_date or date.today(),
            employee=submitter,
            vendor_gstin=payload.vendor_gstin,
            has_receipt=False,
            fields=payload.metadata_json,
            declarations={k: bool(v) for k, v in (payload.declarations_json or {}).items()},
        )
        approval_snapshot = [m.model_dump(mode="json") for m in contract.approval_chain]

        claim = Claim(
            tenant_id=tenant_id,
            claim_number=cls._generate_claim_number(),
            submitter_id=submitter.id,
            idempotency_key=clean_key,
            status=ClaimStatus.SUBMITTED,
            vendor_name=payload.vendor_name.strip() if payload.vendor_name else None,
            invoice_number=payload.invoice_number.strip() if payload.invoice_number else None,
            invoice_date=payload.invoice_date,
            currency=payload.currency,
            subtotal=payload.subtotal,
            tax_amount=payload.tax_amount,
            total_amount=payload.total_amount,
            category=payload.category.strip().lower(),
            description=payload.description,
            department=payload.department.strip() if payload.department else submitter.department,
            cost_center_code=(
                payload.cost_center_code.strip() if payload.cost_center_code else submitter.cost_center_code
            ),
            config_version_id=UUID(contract.config_version_id) if contract.config_version_id else None,
            config_version=contract.config_version,
            metadata_json=dict(payload.metadata_json or {}),
            declarations_json=dict(payload.declarations_json or {}),
            approval_chain_snapshot=approval_snapshot,
            vendor_gstin=(clean_gstin(payload.vendor_gstin) or "")[:15] or None,
            buyer_gstin=(clean_gstin(payload.buyer_gstin) or "")[:15] or None,
            fingerprint=fingerprint,
        )
        for item in payload.line_items:
            claim.line_items.append(
                ClaimLineItem(
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    amount=item.amount,
                    category=item.category.strip().lower() if item.category else None,
                )
            )

        db.add(claim)
        try:
            db.flush()
            if clean_key is not None:
                db.add(
                    IdempotencyKey(
                        actor_id=submitter.id,
                        scope="claims:create",
                        key=clean_key,
                        request_hash=request_hash,
                        response_status=201,
                        resource_id=claim.id,
                        response_body={"claim_id": str(claim.id), "claim_number": claim.claim_number},
                        expires_at=utcnow() + timedelta(hours=24),
                    )
                )
                db.flush()
        except IntegrityError:
            db.rollback()
            if clean_key is not None:
                idem = db.scalar(
                    select(IdempotencyKey).where(
                        IdempotencyKey.actor_id == submitter.id,
                        IdempotencyKey.scope == "claims:create",
                        IdempotencyKey.key == clean_key,
                    )
                )
                if idem is not None:
                    if idem.request_hash != request_hash:
                        raise ConflictError(
                            "Idempotency-Key was already used with a different request payload."
                        ) from None
                    if idem.resource_id is not None:
                        existing = cls._load_claim_detail(db, idem.resource_id)
                        if existing is not None:
                            return existing, False
                existing = db.scalar(
                    select(Claim)
                    .where(Claim.submitter_id == submitter.id, Claim.idempotency_key == clean_key)
                    .options(
                        selectinload(Claim.line_items),
                        selectinload(Claim.documents),
                        selectinload(Claim.extracted_records),
                    )
                )
                if existing is not None:
                    return existing, False
            raise

        AuditService.record_event(
            db,
            event_type="claim.created",
            actor_type=ActorType.USER,
            actor_id=submitter.id,
            claim_id=claim.id,
            payload={
                "claim_number": claim.claim_number,
                "total_amount": str(claim.total_amount),
                "currency": claim.currency,
                "category": claim.category,
            },
        )

        if payload.enqueue_processing:
            job_record_id = uuid.uuid4()
            OpsService.create_queued_job(
                db,
                tenant_id=tenant_id,
                job_id=job_record_id,
                job_type="claim_processing",
                target_id=str(claim.id),
                target_label=f"{claim.claim_number} ({claim.vendor_name or 'Pending'})",
                max_retries=settings.max_job_retries,
                idempotency_key=f"claim:{claim.id}",
            )
            db.flush()
            job_id = queue.enqueue(
                settings.claim_processing_queue,
                {
                    "tenant_id": str(tenant_id),
                    "claim_id": str(claim.id),
                    "submitter_id": str(submitter.id),
                    "idempotency_key": clean_key,
                    "job_record_id": str(job_record_id),
                },
            )
            AuditService.record_event(
                db,
                event_type="claim.queued",
                actor_type=ActorType.SYSTEM,
                actor_id=submitter.id,
                claim_id=claim.id,
                payload={
                    "queue": settings.claim_processing_queue,
                    "job_id": job_id,
                    "job_record_id": str(job_record_id),
                },
            )

        db.commit()
        loaded = cls._load_claim_detail(db, claim.id)
        assert loaded is not None
        return loaded, True

    @classmethod
    def get_claim_for_actor(cls, db: Session, *, claim_id: UUID, actor: User) -> Claim:
        """Fetch detailed claim after enforcing submitter/reviewer/admin RBAC."""
        claim = cls._load_claim_detail(db, claim_id)
        if claim is None or claim.tenant_id != actor.tenant_id:
            if claim is not None:
                raise AuthorizationError("You do not have permission to view this claim.")
            raise NotFoundError(f"Claim '{claim_id}' not found.")
        if claim.submitter_id != actor.id and actor.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise AuthorizationError("You do not have permission to view this claim.")
        return claim

    @staticmethod
    def list_claims_for_actor(
        db: Session,
        *,
        actor: User,
        status: ClaimStatus | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
        cursor: str | None = None,
    ) -> tuple[list[Claim], int, str | None]:
        """List claims visible to the actor with cursor or offset pagination."""
        base_stmt = select(Claim).where(Claim.tenant_id == actor.tenant_id)
        count_stmt = select(func.count(Claim.id)).where(Claim.tenant_id == actor.tenant_id)

        if actor.role == UserRole.EMPLOYEE:
            base_stmt = base_stmt.where(Claim.submitter_id == actor.id)
            count_stmt = count_stmt.where(Claim.submitter_id == actor.id)

        if status is not None:
            base_stmt = base_stmt.where(Claim.status == status)
            count_stmt = count_stmt.where(Claim.status == status)

        if category is not None:
            norm_cat = category.strip().lower()
            base_stmt = base_stmt.where(Claim.category == norm_cat)
            count_stmt = count_stmt.where(Claim.category == norm_cat)

        total = int(db.scalar(count_stmt) or 0)
        ordered_stmt = base_stmt.order_by(Claim.created_at.desc(), Claim.id.desc())
        if cursor is not None:
            cursor_ts, cursor_id = decode_time_uuid_cursor(cursor)
            ordered_stmt = ordered_stmt.where(
                or_(
                    Claim.created_at < cursor_ts,
                    and_(Claim.created_at == cursor_ts, Claim.id < cursor_id),
                )
            ).limit(limit + 1)
        else:
            ordered_stmt = ordered_stmt.offset(offset).limit(limit + 1)

        rows = list(db.scalars(ordered_stmt).all())
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = (
            encode_time_uuid_cursor(items[-1].created_at, items[-1].id) if has_more and items else None
        )
        return items, total, next_cursor

    @classmethod
    def update_status(
        cls,
        db: Session,
        *,
        claim: Claim,
        new_status: ClaimStatus,
        actor_type: ActorType,
        actor_id: UUID | None = None,
        risk_level: RiskLevel | None = None,
        reason: str | None = None,
    ) -> Claim:
        """Update claim status and record an append-only status transition audit event."""
        previous_status = claim.status
        claim.status = new_status
        if risk_level is not None:
            claim.risk_level = risk_level

        AuditService.record_event(
            db,
            event_type="claim.status_changed",
            actor_type=actor_type,
            actor_id=actor_id,
            claim_id=claim.id,
            payload={
                "previous_status": previous_status.value,
                "new_status": new_status.value,
                "risk_level": claim.risk_level.value if claim.risk_level else None,
                "reason": reason,
            },
        )
        db.commit()
        loaded = cls._load_claim_detail(db, claim.id)
        assert loaded is not None
        return loaded
