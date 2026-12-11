"""Human-in-the-loop finance review queue, decisions, and manual corrections."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.core.config import Settings
from backend.app.core.exceptions import (
    AuthorizationError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from backend.app.core.pagination import decode_time_uuid_cursor, encode_time_uuid_cursor
from backend.app.db.models import Claim, ExtractedField, ReviewDecision, User
from backend.app.schemas.common import ActorType, ClaimStatus, ReviewAction, UserRole
from backend.app.schemas.review import ManualCorrectionIn, ReviewDecisionIn
from backend.app.services.audit_service import AuditService
from backend.app.services.claim_service import compute_claim_fingerprint
from backend.app.services.notification_service import NotificationService
from backend.app.workflow.models import EXTRACTED_FIELD_LABELS

REVIEW_QUEUE_STATUSES = (
    ClaimStatus.NEEDS_MANUAL_CORRECTION,
    ClaimStatus.COMPLIANT,
    ClaimStatus.NEEDS_INFORMATION,
    ClaimStatus.NON_COMPLIANT,
    ClaimStatus.ESCALATED,
)

TERMINAL_CLAIM_STATUSES = {ClaimStatus.APPROVED, ClaimStatus.REJECTED}

_ACTION_TO_STATUS = {
    ReviewAction.APPROVE: ClaimStatus.APPROVED,
    ReviewAction.REJECT: ClaimStatus.REJECTED,
    ReviewAction.REQUEST_CLARIFICATION: ClaimStatus.CLARIFICATION_REQUESTED,
    ReviewAction.ESCALATE: ClaimStatus.ESCALATED,
}


class ReviewService:
    """Coordinates Finance Reviewer queue, manual corrections, and final claim status updates."""

    @staticmethod
    def list_review_queue(
        db: Session,
        *,
        status: ClaimStatus | None = None,
        limit: int = 20,
        offset: int = 0,
        cursor: str | None = None,
    ) -> tuple[list[Claim], int, str | None]:
        """Fetch claims awaiting human review or manual correction."""
        base_stmt = select(Claim)
        count_stmt = select(func.count(Claim.id))

        if status is not None:
            base_stmt = base_stmt.where(Claim.status == status)
            count_stmt = count_stmt.where(Claim.status == status)
        else:
            base_stmt = base_stmt.where(Claim.status.in_(REVIEW_QUEUE_STATUSES))
            count_stmt = count_stmt.where(Claim.status.in_(REVIEW_QUEUE_STATUSES))

        total = int(db.scalar(count_stmt) or 0)
        ordered_stmt = base_stmt.order_by(Claim.updated_at.asc(), Claim.id.asc())
        if cursor is not None:
            cursor_ts, cursor_id = decode_time_uuid_cursor(cursor)
            ordered_stmt = ordered_stmt.where(
                or_(
                    Claim.updated_at > cursor_ts,
                    and_(Claim.updated_at == cursor_ts, Claim.id > cursor_id),
                )
            ).limit(limit + 1)
        else:
            ordered_stmt = ordered_stmt.offset(offset).limit(limit + 1)

        rows = list(db.scalars(ordered_stmt).all())
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = (
            encode_time_uuid_cursor(items[-1].updated_at, items[-1].id) if has_more and items else None
        )
        return items, total, next_cursor

    @staticmethod
    def submit_decision(
        db: Session,
        *,
        claim_id: UUID,
        reviewer: User,
        payload: ReviewDecisionIn,
    ) -> ReviewDecision:
        """Record a reviewer decision, update final claim status, and notify submitter."""
        if reviewer.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise AuthorizationError("Only finance reviewers or admins can submit review decisions.")

        if payload.action == ReviewAction.MANUAL_CORRECTION:
            raise DomainValidationError("Use the manual-correction endpoint for correcting extracted fields.")

        claim = db.get(Claim, claim_id)
        if claim is None:
            raise NotFoundError(f"Claim '{claim_id}' not found.")

        if claim.status in TERMINAL_CLAIM_STATUSES:
            raise InvalidStateTransitionError(
                f"Claim '{claim.claim_number}' is already in terminal status '{claim.status.value}'."
            )

        previous_status = claim.status
        new_status = _ACTION_TO_STATUS[payload.action]
        claim.status = new_status

        decision = ReviewDecision(
            claim_id=claim.id,
            reviewer_id=reviewer.id,
            action=payload.action,
            previous_status=previous_status,
            new_status=new_status,
            notes=payload.notes,
        )
        db.add(decision)

        AuditService.record_event(
            db,
            event_type="review.decision_recorded",
            actor_type=ActorType.USER,
            actor_id=reviewer.id,
            claim_id=claim.id,
            payload={
                "action": payload.action.value,
                "previous_status": previous_status.value,
                "new_status": new_status.value,
                "notes": payload.notes,
            },
        )

        NotificationService.notify_claim_status_change(
            db,
            claim=claim,
            event_type=f"claim.{new_status.value}",
            message=(
                f"Your claim {claim.claim_number} status changed from "
                f"{previous_status.value} to {new_status.value}."
            ),
        )

        db.commit()
        db.refresh(decision)
        return decision

    @staticmethod
    def submit_manual_correction(
        db: Session,
        *,
        claim_id: UUID,
        actor: User,
        payload: ManualCorrectionIn,
        queue: QueueBackend,
        settings: Settings,
    ) -> ReviewDecision:
        """Apply manual field corrections (Section 6 Quality Gate) and optionally requeue."""
        claim = db.get(Claim, claim_id)
        if claim is None:
            raise NotFoundError(f"Claim '{claim_id}' not found.")

        is_privileged = actor.role in {UserRole.REVIEWER, UserRole.ADMIN}
        is_owner = claim.submitter_id == actor.id
        if not is_privileged and not is_owner:
            raise AuthorizationError("You are not authorized to correct this claim.")

        if claim.status in TERMINAL_CLAIM_STATUSES:
            raise InvalidStateTransitionError(
                f"Cannot modify claim in terminal status '{claim.status.value}'."
            )

        if not is_privileged and claim.status not in {
            ClaimStatus.NEEDS_MANUAL_CORRECTION,
            ClaimStatus.NEEDS_INFORMATION,
            ClaimStatus.CLARIFICATION_REQUESTED,
        }:
            raise InvalidStateTransitionError(
                "Submitter manual corrections are only permitted when clarification or correction is requested."
            )

        corrected_fields: dict[str, object] = {}
        scalar_updates = {
            "vendor_name": payload.vendor_name.strip() if payload.vendor_name else None,
            "invoice_number": payload.invoice_number.strip() if payload.invoice_number else None,
            "invoice_date": payload.invoice_date,
            "currency": payload.currency,
            "subtotal": payload.subtotal,
            "tax_amount": payload.tax_amount,
            "total_amount": payload.total_amount,
            "category": payload.category.strip().lower() if payload.category else None,
        }
        for field_name, new_val in scalar_updates.items():
            if new_val is not None:
                setattr(claim, field_name, new_val)
                corrected_fields[field_name] = str(new_val)

        if not corrected_fields:
            raise DomainValidationError("At least one corrected field must be supplied.")

        existing_ef = {
            ef.field_key: ef
            for ef in db.scalars(select(ExtractedField).where(ExtractedField.claim_id == claim.id)).all()
        }
        for field_name, str_val in corrected_fields.items():
            ef = existing_ef.get(field_name)
            if ef is not None:
                ef.value = str(str_val)
                ef.confidence = 1.0
                ef.source = "manual"
                ef.corrected_by = actor.id
            else:
                db.add(
                    ExtractedField(
                        claim_id=claim.id,
                        document_id=None,
                        field_key=field_name,
                        label=EXTRACTED_FIELD_LABELS.get(field_name, field_name),
                        value=str(str_val),
                        confidence=1.0,
                        bbox_json=None,
                        source="manual",
                        corrected_by=actor.id,
                    )
                )

        claim.fingerprint = compute_claim_fingerprint(
            vendor_name=claim.vendor_name,
            total_amount=claim.total_amount,
            invoice_date=claim.invoice_date,
            invoice_number=claim.invoice_number,
        )

        previous_status = claim.status
        new_status = ClaimStatus.SUBMITTED if payload.requeue_processing else previous_status
        claim.status = new_status

        decision = ReviewDecision(
            claim_id=claim.id,
            reviewer_id=actor.id,
            action=ReviewAction.MANUAL_CORRECTION,
            previous_status=previous_status,
            new_status=new_status,
            notes=payload.notes,
            corrected_fields=corrected_fields,
        )
        db.add(decision)

        AuditService.record_event(
            db,
            event_type="claim.manual_correction",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            claim_id=claim.id,
            payload={
                "corrected_fields": corrected_fields,
                "requeue_processing": payload.requeue_processing,
            },
        )

        if payload.requeue_processing:
            job_id = queue.enqueue(
                settings.claim_processing_queue,
                {
                    "claim_id": str(claim.id),
                    "submitter_id": str(claim.submitter_id),
                    "requeued_after_correction": True,
                },
            )
            AuditService.record_event(
                db,
                event_type="claim.requeued",
                actor_type=ActorType.SYSTEM,
                actor_id=actor.id,
                claim_id=claim.id,
                payload={"queue": settings.claim_processing_queue, "job_id": job_id},
            )

        db.commit()
        db.refresh(decision)
        return decision
