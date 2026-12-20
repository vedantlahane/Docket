"""Client telemetry ingestion endpoint feeding the redacted Diagnostics ring buffer."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field

from backend.app.api.deps import get_app_settings
from backend.app.core.config import Settings
from backend.app.core.diagnostics import DiagnosticsBuffer
from backend.app.core.security import decode_access_token

router = APIRouter(prefix="/telemetry", tags=["Observability"])


class TelemetryEventIn(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    timestamp: str | None = Field(default=None, max_length=64)
    source: Literal["frontend", "http"] = "frontend"
    level: Literal["error", "warn", "info"] = "error"
    event_type: str = Field(..., min_length=1, max_length=80)
    message: str = Field(..., min_length=1, max_length=1500)
    request_id: str | None = Field(default=None, max_length=128)
    method: str | None = Field(default=None, max_length=12)
    path: str | None = Field(default=None, max_length=256)
    route: str | None = Field(default=None, max_length=256)
    status_code: int | None = Field(default=None, ge=0, le=999)
    duration_ms: float | None = Field(default=None, ge=0.0, le=600_000.0)
    error_code: str | None = Field(default=None, max_length=64)
    stack: str | None = Field(default=None, max_length=4000)
    release: str | None = Field(default=None, max_length=64)
    context: dict[str, Any] = Field(default_factory=dict)


class TelemetryBatchIn(BaseModel):
    events: list[TelemetryEventIn] = Field(..., min_length=1, max_length=20)


class TelemetryIngestOut(BaseModel):
    accepted: int


def _extract_optional_identity(request: Request, settings: Settings) -> tuple[str | None, str | None]:
    auth_header = request.headers.get("Authorization") or ""
    if not auth_header.lower().startswith("bearer "):
        return None, None
    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        return None, None
    try:
        claims = decode_access_token(token, secret_key=settings.secret_key)
    except Exception:
        return None, None
    tenant_id = claims.get("tenant_id")
    user_id = claims.get("sub")
    return (str(tenant_id) if tenant_id else None, str(user_id) if user_id else None)


@router.post("/events", response_model=TelemetryIngestOut, status_code=status.HTTP_202_ACCEPTED)
def ingest_telemetry_events(
    payload: TelemetryBatchIn,
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> TelemetryIngestOut:
    """Ingest sanitized frontend/HTTP diagnostic events without requiring login (pre-auth safe)."""
    rate_limiter = getattr(request.app.state, "rate_limiter", None)
    if rate_limiter is not None:
        rate_limiter.check(request, scope="telemetry:events", limit_spec="60/minute")

    buffer: DiagnosticsBuffer | None = getattr(request.app.state, "diagnostics", None)
    if buffer is None:
        return TelemetryIngestOut(accepted=0)

    tenant_id, user_id = _extract_optional_identity(request, settings)
    user_agent = request.headers.get("User-Agent")

    accepted = 0
    for ev in payload.events:
        saved = buffer.record(
            event_id=ev.id,
            timestamp=ev.timestamp,
            source=ev.source,
            level=ev.level,
            event_type=ev.event_type,
            message=ev.message,
            request_id=ev.request_id,
            method=ev.method,
            path=ev.path,
            route=ev.route,
            status_code=ev.status_code,
            duration_ms=ev.duration_ms,
            error_code=ev.error_code,
            stack=ev.stack,
            user_agent=user_agent,
            release=ev.release,
            tenant_id=tenant_id,
            user_id=user_id,
            context=ev.context,
        )
        if saved is not None:
            accepted += 1
    return TelemetryIngestOut(accepted=accepted)
