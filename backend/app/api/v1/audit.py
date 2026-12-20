"""Read-only endpoints over append-only AuditEvent records and chain verification."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db, require_roles
from backend.app.db.models import AuditEvent, User
from backend.app.schemas.audit import AuditChainVerifyOut, AuditEventOut
from backend.app.schemas.common import UserRole
from backend.app.services.audit_service import AuditService

router = APIRouter(prefix="/audit", tags=["Audit Trail"])


@router.get("/events", response_model=list[AuditEventOut])
def list_audit_events(
    response: Response,
    claim_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    cursor: str | None = Query(default=None),
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> list[AuditEvent]:
    """Inspect append-only audit trail events (Reviewer or Admin only)."""
    events = AuditService.list_events(
        db,
        tenant_id=actor.tenant_id,
        claim_id=claim_id,
        event_type=event_type,
        limit=limit,
        offset=offset,
        cursor=cursor,
    )
    if len(events) == limit and events[-1].seq > 1:
        response.headers["X-Next-Cursor"] = str(events[-1].seq)
    return events


@router.get("/verify", response_model=AuditChainVerifyOut)
def verify_audit_chain(
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> AuditChainVerifyOut:
    """Recompute SHA-256 hash chain over audit events and report integrity."""
    return AuditService.verify_chain(db, tenant_id=actor.tenant_id)


@router.get("/export.csv")
def export_audit_events_csv(
    claim_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
) -> StreamingResponse:
    """Export matching audit events as UTF-8 CSV (Reviewer or Admin only)."""
    csv_body = AuditService.export_events_csv(
        db,
        tenant_id=actor.tenant_id,
        claim_id=claim_id,
        event_type=event_type,
    )
    return StreamingResponse(
        iter([csv_body]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit-events.csv"'},
    )
