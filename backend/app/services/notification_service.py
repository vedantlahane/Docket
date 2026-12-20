"""Notification service delivering claim status updates to submitters and reviewers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import AuthorizationError, NotFoundError
from backend.app.db.models import Claim, Notification


class NotificationService:
    """Persists and queries status-update and clarification notifications."""

    @staticmethod
    def notify_claim_status_change(
        db: Session,
        *,
        claim: Claim,
        event_type: str,
        message: str,
        recipient_id: UUID | None = None,
        question: str | None = None,
    ) -> Notification:
        """Create a persistent notification for the target user (defaults to claim submitter)."""
        notification = Notification(
            tenant_id=claim.tenant_id,
            recipient_id=recipient_id or claim.submitter_id,
            claim_id=claim.id,
            claim_number=claim.claim_number,
            event_type=event_type,
            message=message,
            question=question,
        )
        db.add(notification)
        return notification

    @staticmethod
    def mark_claim_clarifications_read(
        db: Session,
        *,
        claim_id: UUID,
        recipient_id: UUID,
    ) -> int:
        """Mark unread clarification-request notifications for `(claim_id, recipient_id)` as read."""
        unread = list(
            db.scalars(
                select(Notification).where(
                    Notification.claim_id == claim_id,
                    Notification.recipient_id == recipient_id,
                    Notification.is_read.is_(False),
                )
            ).all()
        )
        for note in unread:
            note.is_read = True
        return len(unread)

    @staticmethod
    def list_for_user(
        db: Session,
        *,
        user_id: UUID,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Notification]:
        """List notifications belonging to a specific user."""
        stmt = (
            select(Notification)
            .where(Notification.recipient_id == user_id)
            .order_by(Notification.created_at.desc())
        )
        if unread_only:
            stmt = stmt.where(Notification.is_read.is_(False))
        return list(db.scalars(stmt.offset(offset).limit(limit)).all())

    @staticmethod
    def mark_read(db: Session, *, notification_id: UUID, user_id: UUID) -> Notification:
        """Mark a notification as read after checking ownership."""
        notification = db.get(Notification, notification_id)
        if notification is None:
            raise NotFoundError(f"Notification '{notification_id}' not found.")
        if notification.recipient_id != user_id:
            raise AuthorizationError("Cannot modify another user's notification.")
        notification.is_read = True
        db.commit()
        db.refresh(notification)
        return notification
