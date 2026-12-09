"""Append-only audit event ledger service (Section 13)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import AuditEvent
from backend.app.schemas.common import ActorType


class AuditService:
    """Writes immutable audit records and provides read-only audit queries."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        event_type: str,
        actor_type: ActorType,
        actor_id: UUID | None = None,
        claim_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AuditEvent:
        """Append a single immutable audit event to the current database session."""
        event = AuditEvent(
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            claim_id=claim_id,
            payload=payload or {},
        )
        db.add(event)
        return event

    @staticmethod
    def list_events(
        db: Session,
        *,
        claim_id: UUID | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AuditEvent]:
        """Query append-only audit events in reverse chronological order."""
        stmt = select(AuditEvent).order_by(AuditEvent.created_at.desc())
        if claim_id is not None:
            stmt = stmt.where(AuditEvent.claim_id == claim_id)
        if event_type is not None:
            stmt = stmt.where(AuditEvent.event_type == event_type)
        stmt = stmt.offset(offset).limit(limit)
        return list(db.scalars(stmt).all())
