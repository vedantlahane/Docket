"""Append-only, SHA-256 hash-chained audit event ledger service."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import threading
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.app.config_engine.constants import DEFAULT_TENANT_ID
from backend.app.core.exceptions import DomainValidationError
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import AuditEvent, Claim, User
from backend.app.schemas.audit import AuditChainVerifyOut
from backend.app.schemas.common import ActorType

GENESIS_PREV_HASH = "0" * 64
_PG_AUDIT_LOCK_ID = 740119001
_SQLITE_AUDIT_RLOCK = threading.RLock()


def canonicalize_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize event payload JSON so write and verification serialization match."""
    return dict(json.loads(json.dumps(payload or {}, sort_keys=True, default=str, ensure_ascii=False)))


def _format_utc_iso(ts: datetime) -> str:
    return ensure_utc(ts).isoformat()


def compute_audit_event_hash(
    *,
    seq: int,
    event_id: UUID,
    claim_id: UUID | None,
    claim_number: str | None,
    actor_id: UUID | None,
    actor_name: str | None,
    actor_type: ActorType | str,
    event_type: str,
    payload: dict[str, Any] | None,
    created_at: datetime,
    prev_hash: str,
) -> str:
    """Compute SHA-256 chain hash over canonical row content concatenated with prev_hash."""
    canonical_row = {
        "seq": seq,
        "id": str(event_id),
        "claim_id": str(claim_id) if claim_id is not None else None,
        "claim_number": claim_number,
        "actor_id": str(actor_id) if actor_id is not None else None,
        "actor_name": actor_name,
        "actor_type": actor_type.value if isinstance(actor_type, ActorType) else str(actor_type),
        "event_type": event_type,
        "payload": canonicalize_payload(payload),
        "created_at": _format_utc_iso(created_at),
        "prev_hash": prev_hash,
    }
    canonical_json = json.dumps(canonical_row, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((canonical_json + prev_hash).encode("utf-8")).hexdigest()


def _sanitize_csv_cell(value: str) -> str:
    """Prevent spreadsheet formula injection in exported CSV text cells."""
    if value and value[0] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + value
    return value


class AuditService:
    """Writes immutable hash-chained audit records and verifies ledger integrity."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        event_type: str,
        actor_type: ActorType,
        actor_id: UUID | None = None,
        claim_id: UUID | None = None,
        tenant_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
        claim_number: str | None = None,
        actor_name: str | None = None,
    ) -> AuditEvent:
        """Append a single immutable, hash-chained audit event in the current session."""
        normalized_payload = canonicalize_payload(payload)
        resolved_tenant_id = tenant_id
        resolved_claim_number = claim_number
        if claim_id is not None and (resolved_claim_number is None or resolved_tenant_id is None):
            claim_obj = db.get(Claim, claim_id)
            if claim_obj is not None:
                if resolved_claim_number is None:
                    resolved_claim_number = claim_obj.claim_number
                if resolved_tenant_id is None:
                    resolved_tenant_id = claim_obj.tenant_id

        resolved_actor_name = actor_name
        if actor_id is not None and (resolved_actor_name is None or resolved_tenant_id is None):
            user_obj = db.get(User, actor_id)
            if user_obj is not None:
                if resolved_actor_name is None:
                    resolved_actor_name = user_obj.full_name
                if resolved_tenant_id is None:
                    resolved_tenant_id = user_obj.tenant_id

        final_tenant_id = resolved_tenant_id or DEFAULT_TENANT_ID

        bind = db.get_bind()
        is_postgres = bind is not None and bind.dialect.name == "postgresql"

        def _append_locked() -> AuditEvent:
            latest = db.execute(
                select(AuditEvent.seq, AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1)
            ).first()
            next_seq = 1 if latest is None else int(latest[0]) + 1
            prev_hash = GENESIS_PREV_HASH if latest is None else str(latest[1])
            event_id = uuid4()
            created_at = utcnow()
            event_hash = compute_audit_event_hash(
                seq=next_seq,
                event_id=event_id,
                claim_id=claim_id,
                claim_number=resolved_claim_number,
                actor_id=actor_id,
                actor_name=resolved_actor_name,
                actor_type=actor_type,
                event_type=event_type,
                payload=normalized_payload,
                created_at=created_at,
                prev_hash=prev_hash,
            )
            event = AuditEvent(
                id=event_id,
                tenant_id=final_tenant_id,
                seq=next_seq,
                claim_id=claim_id,
                claim_number=resolved_claim_number,
                actor_id=actor_id,
                actor_name=resolved_actor_name,
                actor_type=actor_type,
                event_type=event_type,
                payload=normalized_payload,
                prev_hash=prev_hash,
                hash=event_hash,
                created_at=created_at,
            )
            db.add(event)
            db.flush()
            return event

        if is_postgres:
            db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": _PG_AUDIT_LOCK_ID})
            return _append_locked()

        with _SQLITE_AUDIT_RLOCK:
            return _append_locked()

    @staticmethod
    def list_events(
        db: Session,
        *,
        tenant_id: UUID | None = None,
        claim_id: UUID | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
        cursor: str | None = None,
    ) -> list[AuditEvent]:
        """Query append-only audit events in reverse ledger order."""
        stmt = select(AuditEvent).order_by(AuditEvent.seq.desc())
        if tenant_id is not None:
            stmt = stmt.where(AuditEvent.tenant_id == tenant_id)
        if claim_id is not None:
            stmt = stmt.where(AuditEvent.claim_id == claim_id)
        if event_type is not None:
            stmt = stmt.where(AuditEvent.event_type == event_type)
        if cursor is not None:
            try:
                cursor_seq = int(cursor)
            except ValueError as exc:
                raise DomainValidationError("Invalid audit event cursor.") from exc
            stmt = stmt.where(AuditEvent.seq < cursor_seq).limit(limit)
        else:
            stmt = stmt.offset(offset).limit(limit)
        return list(db.scalars(stmt).all())

    @staticmethod
    def verify_chain(db: Session, *, tenant_id: UUID | None = None) -> AuditChainVerifyOut:
        """Recompute SHA-256 chain hashes across audit events and detect tampering."""
        events = list(db.scalars(select(AuditEvent).order_by(AuditEvent.seq.asc())).all())
        if not events:
            return AuditChainVerifyOut(
                intact=True,
                checkedCount=0,
                brokenEventId=None,
                brokenReason=None,
            )

        expected_seq = 1
        expected_prev = GENESIS_PREV_HASH
        tenant_checked = 0
        for checked, event in enumerate(events):
            is_target = tenant_id is None or event.tenant_id == tenant_id
            if is_target:
                tenant_checked += 1
            if event.seq != expected_seq:
                return AuditChainVerifyOut(
                    intact=False,
                    checkedCount=(tenant_checked if tenant_id is not None else checked + 1),
                    brokenEventId=str(event.id) if is_target else None,
                    brokenReason=(
                        f"Sequence gap detected at seq={event.seq} (expected {expected_seq})."
                        if is_target
                        else "Audit ledger integrity check failed."
                    ),
                )
            if event.prev_hash != expected_prev:
                return AuditChainVerifyOut(
                    intact=False,
                    checkedCount=(tenant_checked if tenant_id is not None else checked + 1),
                    brokenEventId=str(event.id) if is_target else None,
                    brokenReason=(
                        f"Previous hash mismatch at seq={event.seq}."
                        if is_target
                        else "Audit ledger integrity check failed."
                    ),
                )
            expected_hash = compute_audit_event_hash(
                seq=event.seq,
                event_id=event.id,
                claim_id=event.claim_id,
                claim_number=event.claim_number,
                actor_id=event.actor_id,
                actor_name=event.actor_name,
                actor_type=event.actor_type,
                event_type=event.event_type,
                payload=event.payload,
                created_at=event.created_at,
                prev_hash=event.prev_hash,
            )
            if event.hash != expected_hash:
                return AuditChainVerifyOut(
                    intact=False,
                    checkedCount=(tenant_checked if tenant_id is not None else checked + 1),
                    brokenEventId=str(event.id) if is_target else None,
                    brokenReason=(
                        f"SHA-256 digest mismatch at seq={event.seq}."
                        if is_target
                        else "Audit ledger integrity check failed."
                    ),
                )
            expected_seq += 1
            expected_prev = event.hash

        return AuditChainVerifyOut(
            intact=True,
            checkedCount=(tenant_checked if tenant_id is not None else len(events)),
            brokenEventId=None,
            brokenReason=None,
        )

    @staticmethod
    def export_events_csv(
        db: Session,
        *,
        tenant_id: UUID | None = None,
        claim_id: UUID | None = None,
        event_type: str | None = None,
    ) -> str:
        """Render matching audit events as an RFC-4180 CSV export."""
        stmt = select(AuditEvent).order_by(AuditEvent.seq.asc())
        if tenant_id is not None:
            stmt = stmt.where(AuditEvent.tenant_id == tenant_id)
        if claim_id is not None:
            stmt = stmt.where(AuditEvent.claim_id == claim_id)
        if event_type is not None:
            stmt = stmt.where(AuditEvent.event_type == event_type)
        events = list(db.scalars(stmt).all())

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "seq",
                "id",
                "created_at",
                "event_type",
                "actor_type",
                "actor_id",
                "actor_name",
                "claim_id",
                "claim_number",
                "prev_hash",
                "hash",
                "payload_json",
            ]
        )
        for ev in events:
            writer.writerow(
                [
                    ev.seq,
                    str(ev.id),
                    _format_utc_iso(ev.created_at),
                    _sanitize_csv_cell(ev.event_type),
                    ev.actor_type.value,
                    str(ev.actor_id) if ev.actor_id else "",
                    _sanitize_csv_cell(ev.actor_name or ""),
                    str(ev.claim_id) if ev.claim_id else "",
                    _sanitize_csv_cell(ev.claim_number or ""),
                    ev.prev_hash,
                    ev.hash,
                    _sanitize_csv_cell(json.dumps(ev.payload, sort_keys=True, ensure_ascii=False)),
                ]
            )
        return buf.getvalue()
