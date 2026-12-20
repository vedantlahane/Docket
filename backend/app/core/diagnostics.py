"""Thread-safe, PII-redacted in-memory diagnostics ring buffer for rapid bug pinpointing."""

from __future__ import annotations

import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from backend.app.config_engine.constants import DEFAULT_TENANT_ID
from backend.app.core.logging import redact_value, scrub_pii_text

DiagnosticSource = Literal["backend", "http", "frontend"]
DiagnosticLevel = Literal["error", "warn", "info"]

_MAX_MESSAGE_LEN = 1500
_MAX_STACK_LEN = 4000
_MAX_UA_LEN = 240
_SKIP_PATHS = ("/ops/diagnostics", "/telemetry/events", "/metrics", "/livez", "/readyz")


def strip_query_string(raw_path: str | None) -> str | None:
    if not raw_path:
        return None
    parts = urlsplit(raw_path)
    return (parts.path or raw_path)[:256]


def _clean_text(value: str | None, max_len: int) -> str | None:
    if not value:
        return None
    return scrub_pii_text(value)[:max_len]


@dataclass(frozen=True)
class DiagnosticEvent:
    id: str
    timestamp: str
    source: DiagnosticSource
    level: DiagnosticLevel
    event_type: str
    message: str
    request_id: str | None = None
    method: str | None = None
    path: str | None = None
    route: str | None = None
    status_code: int | None = None
    duration_ms: float | None = None
    error_code: str | None = None
    stack: str | None = None
    user_agent: str | None = None
    release: str | None = None
    tenant_id: str | None = None
    user_id: str | None = None
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "source": self.source,
            "level": self.level,
            "event_type": self.event_type,
            "message": self.message,
            "request_id": self.request_id,
            "method": self.method,
            "path": self.path,
            "route": self.route,
            "status_code": self.status_code,
            "duration_ms": self.duration_ms,
            "error_code": self.error_code,
            "stack": self.stack,
            "user_agent": self.user_agent,
            "release": self.release,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "context": dict(self.context),
        }


class DiagnosticsBuffer:
    """Bounded thread-safe ring buffer holding recent sanitized backend, HTTP, and UI events."""

    def __init__(self, *, maxlen: int = 500) -> None:
        self._lock = threading.Lock()
        self._events: deque[DiagnosticEvent] = deque(maxlen=maxlen)

    def should_skip_path(self, path: str | None) -> bool:
        if not path:
            return False
        clean = strip_query_string(path) or ""
        return any(clean.endswith(suffix) or suffix in clean for suffix in _SKIP_PATHS)

    def record(
        self,
        *,
        source: DiagnosticSource,
        level: DiagnosticLevel,
        event_type: str,
        message: str,
        request_id: str | None = None,
        method: str | None = None,
        path: str | None = None,
        route: str | None = None,
        status_code: int | None = None,
        duration_ms: float | None = None,
        error_code: str | None = None,
        stack: str | None = None,
        user_agent: str | None = None,
        release: str | None = None,
        tenant_id: str | None = None,
        user_id: str | None = None,
        context: dict[str, Any] | None = None,
        event_id: str | None = None,
        timestamp: str | None = None,
    ) -> DiagnosticEvent | None:
        if path and self.should_skip_path(path):
            return None
        safe_ctx = redact_value(context or {}, redact_sensitive=True)
        if not isinstance(safe_ctx, dict):
            safe_ctx = {}
        event = DiagnosticEvent(
            id=(event_id or str(uuid.uuid4()))[:64],
            timestamp=(timestamp or datetime.now(UTC).isoformat())[:64],
            source=source,
            level=level,
            event_type=(event_type or "event")[:80],
            message=_clean_text(message, _MAX_MESSAGE_LEN) or "Unknown event",
            request_id=request_id[:128] if request_id else None,
            method=method.upper()[:12] if method else None,
            path=strip_query_string(path),
            route=strip_query_string(route),
            status_code=status_code,
            duration_ms=round(float(duration_ms), 2) if duration_ms is not None else None,
            error_code=error_code[:64] if error_code else None,
            stack=_clean_text(stack, _MAX_STACK_LEN),
            user_agent=_clean_text(user_agent, _MAX_UA_LEN),
            release=_clean_text(release, 64),
            tenant_id=tenant_id[:64] if tenant_id else None,
            user_id=user_id[:64] if user_id else None,
            context=safe_ctx,
        )
        with self._lock:
            self._events.append(event)
        return event

    def _visible_to_tenant(self, event: DiagnosticEvent, viewer_tenant_id: str) -> bool:
        if event.tenant_id == viewer_tenant_id:
            return True
        return event.tenant_id is None and viewer_tenant_id == str(DEFAULT_TENANT_ID)

    def query(
        self,
        *,
        tenant_id: str,
        source: str | None = None,
        level: str | None = None,
        request_id: str | None = None,
        search: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        with self._lock:
            snapshot = list(reversed(self._events))

        src_norm = source.strip().lower() if source else None
        lvl_norm = level.strip().lower() if level else None
        req_norm = request_id.strip().lower() if request_id else None
        q_norm = search.strip().lower() if search else None

        visible = [ev for ev in snapshot if self._visible_to_tenant(ev, tenant_id)]
        by_source = {"backend": 0, "http": 0, "frontend": 0}
        errors = 0
        warnings = 0
        for ev in visible:
            by_source[ev.source] = by_source.get(ev.source, 0) + 1
            if ev.level == "error":
                errors += 1
            elif ev.level == "warn":
                warnings += 1

        filtered: list[dict[str, Any]] = []
        for ev in visible:
            if src_norm and src_norm != "all" and ev.source != src_norm:
                continue
            if lvl_norm and lvl_norm != "all" and ev.level != lvl_norm:
                continue
            if req_norm and (ev.request_id or "").lower() != req_norm:
                continue
            if q_norm:
                hay = " ".join(
                    str(x)
                    for x in (ev.event_type, ev.message, ev.path, ev.route, ev.request_id, ev.error_code)
                    if x
                ).lower()
                if q_norm not in hay:
                    continue
            filtered.append(ev.to_dict())
            if len(filtered) >= max(1, min(limit, 500)):
                break

        return {
            "events": filtered,
            "summary": {
                "total": len(visible),
                "errors": errors,
                "warnings": warnings,
                "by_source": by_source,
            },
        }

    def clear(self, *, tenant_id: str) -> int:
        with self._lock:
            before = len(self._events)
            kept = [ev for ev in self._events if not self._visible_to_tenant(ev, tenant_id)]
            self._events = deque(kept, maxlen=self._events.maxlen)
            return before - len(kept)
