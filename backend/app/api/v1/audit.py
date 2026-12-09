"""Read-only endpoints over append-only AuditEvent records."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db, require_roles
from backend.app.db.models import AuditEvent, User
from backend.app.schemas.audit import AuditEventOut
from backend.app.schemas.common import UserRole
from backend.app.services.audit_service import AuditService

router = APIRouter(prefix="/audit", tags=["Audit Trail"])


@router.get("/events", response_model=list[AuditEventOut])
def list_audit_events(
    claim_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _actor: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> list[AuditEvent]:
    """Inspect append-only audit trail events (Reviewer or Admin only)."""
    return AuditService.list_events(
        db,
        claim_id=claim_id,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
