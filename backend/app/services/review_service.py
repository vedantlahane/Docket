"""Human-in-the-loop finance review queue, idempotent decisions, batch approve, and clarifications."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.agents.fx import convert_currency
from backend.app.core.config import Settings
from backend.app.core.exceptions import (
    AuthorizationError,
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from backend.app.core.pagination import decode_time_uuid_cursor, encode_time_uuid_cursor
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import (
    AgentFinding,
    AgentRun,
    Claim,
    ClaimDocument,
    Clarification,
    ExtractedField,
    IdempotencyKey,
    ReviewDecision,
    User,
    WorkflowEvent,
)
from backend.app.schemas.common import (
    ActorType,
    ClaimStatus,
    FindingSeverity,
    ReviewAction,
    UserRole,
)
from backend.app.schemas.review import (
    BatchApproveIn,
    BatchApproveOut,
    ClarificationReplyIn,
    ManualCorrectionIn,
    ReviewDecisionCamelOut,
    ReviewDecisionIn,
    ReviewDecisionOut,
)
from backend.app.services.audit_service import AuditService
from backend.app.services.claim_service import ClaimService, compute_claim_fingerprint
from backend.app.services.notification_service import NotificationService
from backend.app.workflow.models import (
    EXTRACTED_FIELD_LABELS,
    ClaimDetailCamelOut,
    ProcessingAgentsStatusOut,
    ProcessingStatusEventOut,
    build_claim_detail_camel,
)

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

_ALLOWED_DECISION_TRANSITIONS: dict[ClaimStatus, frozenset[ReviewAction]] = {
    ClaimStatus.COMPLIANT: frozenset(
        {
            ReviewAction.APPROVE,
            ReviewAction.REJECT,
            ReviewAction.REQUEST_CLARIFICATION,
            ReviewAction.ESCALATE,
        }
    ),
    ClaimStatus.NEEDS_INFORMATION: frozenset(
        {
            ReviewAction.APPROVE,
            ReviewAction.REJECT,
            ReviewAction.REQUEST_CLARIFICATION,
            ReviewAction.ESCALATE,
        }
    ),
    ClaimStatus.NON_COMPLIANT: frozenset(
        {
            ReviewAction.APPROVE,
            ReviewAction.REJECT,
            ReviewAction.REQUEST_CLARIFICATION,
            ReviewAction.ESCALATE,
        }
    ),
    ClaimStatus.ESCALATED: frozenset(
        {
            ReviewAction.APPROVE,
            ReviewAction.REJECT,
            ReviewAction.REQUEST_CLARIFICATION,
            ReviewAction.ESCALATE,
        }
    ),
    ClaimStatus.NEEDS_MANUAL_CORRECTION: frozenset(
        {
            ReviewAction.REJECT,
            ReviewAction.REQUEST_CLARIFICATION,
            ReviewAction.ESCALATE,
        }
    ),
    ClaimStatus.CLARIFICATION_REQUESTED: frozenset(
        {
            ReviewAction.APPROVE,
            ReviewAction.REJECT,
            ReviewAction.ESCALATE,
        }
    ),
}


def _to_decision_out(decision: ReviewDecision, *, reviewer_name: str | None) -> ReviewDecisionOut:
    return ReviewDecisionOut(
        id=decision.id,
        claim_id=decision.claim_id,
        reviewer_id=decision.reviewer_id,
        reviewer_name=reviewer_name,
        action=decision.action,
        previous_status=decision.previous_status,
        new_status=decision.new_status,
        notes=decision.notes,
        corrected_fields=decision.corrected_fields,
        client_request_id=decision.client_request_id,
        created_at=decision.created_at,
    )


def _to_decision_camel(decision: ReviewDecision, *, reviewer_name: str | None) -> ReviewDecisionCamelOut:
    return ReviewDecisionCamelOut(
        id=str(decision.id),
        claimId=str(decision.claim_id),
        reviewerId=str(decision.reviewer_id),
        reviewerName=reviewer_name,
        action=decision.action,
        previousStatus=decision.previous_status,
        newStatus=decision.new_status,
        notes=decision.notes,
        correctedFields=decision.corrected_fields,
        createdAt=ensure_utc(decision.created_at).isoformat(),
    )


def _append_terminal_workflow_event(
    db: Session,
    *,
    claim: Claim,
    message: str,
) -> None:
    if not claim.checkpoint_thread_id:
        return
    max_seq = int(
        db.scalar(select(func.max(WorkflowEvent.seq)).where(WorkflowEvent.claim_id == claim.id)) or 0
    )
    event_model = ProcessingStatusEventOut(
        claimId=str(claim.id),
        stage="done",
        agents=ProcessingAgentsStatusOut(validation="done", duplicate="done", policy_rag="done"),
        retryCount=0,
        maxRetries=1,
        message=message,
        claimStatus=claim.status,
    )
    db.add(
        WorkflowEvent(
            id=uuid.uuid4(),
            seq=max_seq + 1,
            claim_id=claim.id,
            event_type="done",
            payload=event_model.model_dump(mode="json", exclude_none=True),
            created_at=utcnow(),
        )
    )


def _requires_admin_approval(db: Session, *, claim: Claim) -> bool:
    if claim.status == ClaimStatus.ESCALATED:
        return True
    findings = list(
        db.scalars(
            select(AgentFinding).where(
                AgentFinding.claim_id == claim.id,
                AgentFinding.severity.in_([FindingSeverity.VIOLATION, FindingSeverity.CRITICAL]),
            )
        ).all()
    )
    for finding in findings:
        so = finding.structured_output or {}
        if so.get("approval_role_required") == UserRole.ADMIN.value:
            return True
    return False


class ReviewService:
    """Coordinates Finance Reviewer queue, idempotent decisions, batch approval, and clarifications."""

    @staticmethod
    def list_review_queue(
        db: Session,
        *,
        tenant_id: UUID | None = None,
        status: ClaimStatus | None = None,
        limit: int = 20,
        offset: int = 0,
        cursor: str | None = None,
    ) -> tuple[list[Claim], int, str | None]:
        """Fetch claims awaiting human review or manual correction."""
        base_stmt = select(Claim)
        count_stmt = select(func.count(Claim.id))

        if tenant_id is not None:
            base_stmt = base_stmt.where(Claim.tenant_id == tenant_id)
            count_stmt = count_stmt.where(Claim.tenant_id == tenant_id)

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
        idempotency_key: str | None = None,
    ) -> ReviewDecisionOut:
        """Record an idempotent, state-validated reviewer decision and emit audit/notifications."""
        if reviewer.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise AuthorizationError("Only finance reviewers or admins can submit review decisions.")

        if payload.action == ReviewAction.MANUAL_CORRECTION:
            raise DomainValidationError("Use the manual-correction endpoint for correcting extracted fields.")

        claim = db.get(Claim, claim_id)
        if claim is None:
            raise NotFoundError(f"Claim '{claim_id}' not found.")
        if claim.tenant_id != reviewer.tenant_id:
            raise AuthorizationError("Cannot review a claim belonging to another organization.")

        raw_req_id = payload.client_request_id or idempotency_key
        clean_req_id = raw_req_id.strip() if raw_req_id and raw_req_id.strip() else None
        clean_notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None

        if clean_req_id is not None:
            existing_dec = db.scalar(
                select(ReviewDecision).where(
                    ReviewDecision.claim_id == claim.id,
                    ReviewDecision.client_request_id == clean_req_id,
                )
            )
            if existing_dec is not None:
                if existing_dec.action != payload.action or (existing_dec.notes or None) != clean_notes:
                    raise ConflictError(
                        "client_request_id was already used with a different decision action or reason."
                    )
                reviewer_user = db.get(User, existing_dec.reviewer_id)
                return _to_decision_out(
                    existing_dec,
                    reviewer_name=reviewer_user.full_name if reviewer_user else reviewer.full_name,
                )

        if claim.status in TERMINAL_CLAIM_STATUSES:
            raise InvalidStateTransitionError(
                f"Claim '{claim.claim_number}' is already in terminal status '{claim.status.value}'."
            )

        allowed_actions = _ALLOWED_DECISION_TRANSITIONS.get(claim.status)
        if allowed_actions is None:
            raise InvalidStateTransitionError(
                f"Cannot record a decision while claim '{claim.claim_number}' is in '{claim.status.value}' status."
            )
        if payload.action not in allowed_actions:
            raise InvalidStateTransitionError(
                f"Action '{payload.action.value}' is not permitted from claim status '{claim.status.value}'."
            )

        if (
            payload.action == ReviewAction.APPROVE
            and reviewer.role != UserRole.ADMIN
            and _requires_admin_approval(db, claim=claim)
        ):
            raise AuthorizationError("Escalated claims or admin-tier policy breaches require Admin approval.")

        # Require reason for everything except approving an unflagged (COMPLIANT) claim
        is_unflagged_approve = (
            payload.action == ReviewAction.APPROVE and claim.status == ClaimStatus.COMPLIANT
        )
        if not is_unflagged_approve and clean_notes is None:
            raise DomainValidationError("A non-empty reason (notes) is required for this decision.")

        previous_status = claim.status
        new_status = _ACTION_TO_STATUS[payload.action]
        claim.status = new_status
        claim.verdict = new_status.value.replace("_", " ").title()

        if payload.action == ReviewAction.REQUEST_CLARIFICATION:
            claim.clarification_question = clean_notes
            db.add(
                Clarification(
                    claim_id=claim.id,
                    requested_by=reviewer.id,
                    question=clean_notes or "Clarification requested.",
                    status="open",
                )
            )

        decision = ReviewDecision(
            claim_id=claim.id,
            reviewer_id=reviewer.id,
            action=payload.action,
            previous_status=previous_status,
            new_status=new_status,
            notes=clean_notes,
            client_request_id=clean_req_id,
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
                "notes": clean_notes,
                "reviewer_name": reviewer.full_name,
                "client_request_id": clean_req_id,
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
            question=clean_notes if payload.action == ReviewAction.REQUEST_CLARIFICATION else None,
        )

        _append_terminal_workflow_event(
            db,
            claim=claim,
            message=f"Reviewer recorded '{payload.action.value}' ({new_status.value}).",
        )

        db.commit()
        db.refresh(decision)
        return _to_decision_out(decision, reviewer_name=reviewer.full_name)

    @staticmethod
    def batch_approve(
        db: Session,
        *,
        reviewer: User,
        payload: BatchApproveIn,
        idempotency_key: str | None = None,
    ) -> BatchApproveOut:
        """Atomically approve multiple verified compliant claims in a single transaction."""
        if reviewer.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise AuthorizationError("Only finance reviewers or admins can batch approve claims.")

        clean_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None
        req_hash = hashlib.sha256(
            json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if clean_key is not None:
            idem = db.scalar(
                select(IdempotencyKey).where(
                    IdempotencyKey.actor_id == reviewer.id,
                    IdempotencyKey.scope == "reviews:batch_approve",
                    IdempotencyKey.key == clean_key,
                    IdempotencyKey.expires_at > utcnow(),
                )
            )
            if idem is not None:
                if idem.request_hash != req_hash:
                    raise ConflictError("Idempotency-Key was already used with a different batch payload.")
                return BatchApproveOut.model_validate(idem.response_body)

        unique_ids = list(dict.fromkeys(payload.claimIds))
        found_claims = {c.id: c for c in db.scalars(select(Claim).where(Claim.id.in_(unique_ids))).all()}

        ordered_claims: list[Claim] = []
        for cid in unique_ids:
            claim = found_claims.get(cid)
            if claim is None:
                raise NotFoundError(f"Claim '{cid}' not found.")
            if claim.tenant_id != reviewer.tenant_id:
                raise AuthorizationError("Cannot batch approve claims belonging to another organization.")
            if claim.status != ClaimStatus.COMPLIANT:
                raise InvalidStateTransitionError(
                    f"Claim '{claim.claim_number}' has status '{claim.status.value}'; "
                    "fast-lane batch approval only accepts 'compliant' claims."
                )
            if reviewer.role != UserRole.ADMIN and _requires_admin_approval(db, claim=claim):
                raise AuthorizationError(
                    f"Claim '{claim.claim_number}' requires Admin approval per the approval matrix."
                )
            ordered_claims.append(claim)

        currencies = {c.currency for c in ordered_claims}
        if len(currencies) == 1:
            summary_ccy = ordered_claims[0].currency
            total_dec = sum((Decimal(str(c.total_amount)) for c in ordered_claims), Decimal("0.00"))
        else:
            summary_ccy = "INR"
            total_dec = sum(
                (
                    convert_currency(Decimal(str(c.total_amount)), c.currency, "INR", db=db).target_amount
                    for c in ordered_claims
                ),
                Decimal("0.00"),
            )

        clean_notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None
        note_text = clean_notes or "Fast-lane batch approval."

        created_decisions: list[ReviewDecision] = []
        for claim in ordered_claims:
            claim.status = ClaimStatus.APPROVED
            claim.verdict = "Approved"
            dec = ReviewDecision(
                claim_id=claim.id,
                reviewer_id=reviewer.id,
                action=ReviewAction.APPROVE,
                previous_status=ClaimStatus.COMPLIANT,
                new_status=ClaimStatus.APPROVED,
                notes=note_text,
            )
            db.add(dec)
            created_decisions.append(dec)

            AuditService.record_event(
                db,
                event_type="review.batch_approved",
                actor_type=ActorType.USER,
                actor_id=reviewer.id,
                claim_id=claim.id,
                payload={
                    "claim_number": claim.claim_number,
                    "previous_status": ClaimStatus.COMPLIANT.value,
                    "new_status": ClaimStatus.APPROVED.value,
                    "notes": note_text,
                    "reviewer_name": reviewer.full_name,
                },
            )
            NotificationService.notify_claim_status_change(
                db,
                claim=claim,
                event_type="claim.approved",
                message=f"Your claim {claim.claim_number} was approved in fast-lane batch review.",
            )
            _append_terminal_workflow_event(
                db,
                claim=claim,
                message="Claim approved via fast-lane batch action.",
            )

        db.flush()
        result = BatchApproveOut(
            approvedIds=[str(c.id) for c in ordered_claims],
            totalAmount=float(total_dec),
            currency=summary_ccy,
            decisions=[
                _to_decision_camel(dec, reviewer_name=reviewer.full_name) for dec in created_decisions
            ],
        )

        if clean_key is not None:
            db.add(
                IdempotencyKey(
                    actor_id=reviewer.id,
                    scope="reviews:batch_approve",
                    key=clean_key,
                    request_hash=req_hash,
                    response_status=200,
                    resource_id=ordered_claims[0].id,
                    response_body=result.model_dump(mode="json"),
                    expires_at=utcnow() + timedelta(hours=24),
                )
            )

        db.commit()
        return result

    @staticmethod
    def submit_clarification_reply(
        db: Session,
        *,
        claim_id: UUID,
        actor: User,
        payload: ClarificationReplyIn,
    ) -> ClaimDetailCamelOut:
        """Persist employee clarification answer & attachments and return claim to review queue."""
        claim = ClaimService._load_claim_detail(db, claim_id)
        if claim is None:
            raise NotFoundError(f"Claim '{claim_id}' not found.")
        if claim.tenant_id != actor.tenant_id:
            raise AuthorizationError("You are not authorized to reply to this claim's clarification.")

        is_privileged = actor.role in {UserRole.REVIEWER, UserRole.ADMIN}
        is_owner = claim.submitter_id == actor.id
        if not is_privileged and not is_owner:
            raise AuthorizationError("You are not authorized to reply to this claim's clarification.")

        if claim.status != ClaimStatus.CLARIFICATION_REQUESTED:
            raise InvalidStateTransitionError(
                f"Claim '{claim.claim_number}' is in '{claim.status.value}' status, not 'clarification_requested'."
            )

        clean_message = payload.message.strip()
        if not clean_message:
            raise DomainValidationError("Clarification reply message cannot be empty.")

        unique_doc_ids = list(dict.fromkeys(payload.documentIds))
        if unique_doc_ids:
            found_docs = {
                d.id: d
                for d in db.scalars(select(ClaimDocument).where(ClaimDocument.id.in_(unique_doc_ids))).all()
            }
            for doc_id in unique_doc_ids:
                doc = found_docs.get(doc_id)
                if doc is None:
                    raise NotFoundError(f"Supporting document '{doc_id}' not found.")
                if doc.claim_id != claim.id:
                    raise AuthorizationError(
                        f"Document '{doc_id}' does not belong to claim '{claim.claim_number}'."
                    )

        open_clarifications = list(
            db.scalars(
                select(Clarification)
                .where(Clarification.claim_id == claim.id, Clarification.status == "open")
                .order_by(Clarification.created_at.desc())
            ).all()
        )
        requester_ids: set[UUID] = set()
        now_ts = utcnow()
        if open_clarifications:
            for item in open_clarifications:
                item.answer = clean_message
                item.answered_by = actor.id
                item.status = "answered"
                item.answered_at = now_ts
                requester_ids.add(item.requested_by)
        else:
            db.add(
                Clarification(
                    claim_id=claim.id,
                    requested_by=actor.id,
                    question=claim.clarification_question or "Clarification requested.",
                    answer=clean_message,
                    answered_by=actor.id,
                    status="answered",
                    answered_at=now_ts,
                )
            )

        NotificationService.mark_claim_clarifications_read(
            db,
            claim_id=claim.id,
            recipient_id=claim.submitter_id,
        )

        previous_status = claim.status
        claim.status = ClaimStatus.NEEDS_INFORMATION
        claim.verdict = "Clarification received"
        claim.ai_summary = f"Employee replied: {clean_message}"

        AuditService.record_event(
            db,
            event_type="claim.clarification_replied",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            claim_id=claim.id,
            payload={
                "claim_number": claim.claim_number,
                "previous_status": previous_status.value,
                "new_status": ClaimStatus.NEEDS_INFORMATION.value,
                "message": clean_message,
                "document_ids": [str(d) for d in unique_doc_ids],
            },
        )

        for req_uid in requester_ids:
            if req_uid != actor.id:
                NotificationService.notify_claim_status_change(
                    db,
                    claim=claim,
                    recipient_id=req_uid,
                    event_type="claim.clarification_replied",
                    message=f"Clarification reply received on claim {claim.claim_number}: {clean_message[:180]}",
                    question=claim.clarification_question,
                )

        if claim.checkpoint_thread_id:
            db.add(
                AgentRun(
                    id=uuid.uuid4(),
                    claim_id=claim.id,
                    thread_id=claim.checkpoint_thread_id,
                    agent="workflow",
                    tool="clarification_reply",
                    started_at=now_ts,
                    duration_ms=0.0,
                    output_preview=json.dumps(
                        {"status": ClaimStatus.NEEDS_INFORMATION.value, "documents": len(unique_doc_ids)}
                    ),
                )
            )
        _append_terminal_workflow_event(
            db,
            claim=claim,
            message="Employee clarification reply recorded; claim returned to review queue.",
        )

        db.commit()
        db.expire_all()
        refreshed = ClaimService._load_claim_detail(db, claim.id)
        assert refreshed is not None
        return build_claim_detail_camel(refreshed)

    @staticmethod
    def list_claim_decisions(db: Session, *, claim_id: UUID) -> list[ReviewDecisionOut]:
        """List historical decisions with resolved reviewer names."""
        decisions = list(
            db.scalars(
                select(ReviewDecision)
                .where(ReviewDecision.claim_id == claim_id)
                .order_by(ReviewDecision.created_at.asc())
            ).all()
        )
        if not decisions:
            return []
        reviewer_ids = {d.reviewer_id for d in decisions}
        names_by_id = {
            u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(reviewer_ids))).all()
        }
        return [_to_decision_out(d, reviewer_name=names_by_id.get(d.reviewer_id)) for d in decisions]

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
        """Apply manual field corrections (Quality Gate) and optionally requeue."""
        claim = db.get(Claim, claim_id)
        if claim is None:
            raise NotFoundError(f"Claim '{claim_id}' not found.")
        if claim.tenant_id != actor.tenant_id:
            raise AuthorizationError("You are not authorized to correct this claim.")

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

        corrected_fields: dict[str, Any] = {}
        scalar_updates: dict[str, Any] = {
            "vendor_name": payload.vendor_name.strip()
            if payload.vendor_name and payload.vendor_name.strip()
            else None,
            "invoice_number": payload.invoice_number.strip()
            if payload.invoice_number and payload.invoice_number.strip()
            else None,
            "invoice_date": payload.invoice_date,
            "currency": payload.currency,
            "subtotal": payload.subtotal,
            "tax_amount": payload.tax_amount,
            "total_amount": payload.total_amount,
            "category": payload.category.strip().lower()
            if payload.category and payload.category.strip()
            else None,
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
