"""Ephemeral, admin-controlled chaos/failure simulation state for agent/workflow fault injection."""

from __future__ import annotations

import json
import time

from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthorizationError
from backend.app.core.logging import get_logger
from backend.app.db.models import User
from backend.app.schemas.common import ActorType
from backend.app.schemas.ops import (
    FailureSimulationConfigIn,
    FailureSimulationConfigOut,
)
from backend.app.services.audit_service import AuditService

_CHAOS_CACHE_KEY = "ops:failure_simulation"
_LOGGER = get_logger("docket.chaos")


def _default_config() -> FailureSimulationConfigOut:
    return FailureSimulationConfigOut(enabled=False, agent="policy_rag", mode="transient")


class ChaosService:
    """Manages ephemeral failure simulation switches stored in queue/Redis TTL cache."""

    @staticmethod
    def get_config(queue: QueueBackend | None, settings: Settings) -> FailureSimulationConfigOut:
        """Return active failure simulation switch, auto-expiring after `chaos_ttl_seconds`."""
        if settings.app_env == "production" and not settings.allow_chaos_in_production:
            return _default_config()
        if queue is None:
            return _default_config()

        raw = queue.cache_get(_CHAOS_CACHE_KEY)
        if not raw:
            return _default_config()

        try:
            parsed = json.loads(raw)
        except Exception:
            return _default_config()

        expires_at = float(parsed.get("expires_at", 0.0) or 0.0)
        if expires_at and time.time() >= expires_at:
            return _default_config()

        return FailureSimulationConfigOut(
            enabled=bool(parsed.get("enabled", False)),
            agent=parsed.get("agent", "policy_rag"),
            mode=parsed.get("mode", "transient"),
        )

    @staticmethod
    def set_config(
        db: Session,
        *,
        actor: User,
        payload: FailureSimulationConfigIn,
        queue: QueueBackend,
        settings: Settings,
    ) -> FailureSimulationConfigOut:
        """Update ephemeral chaos switch (disabled in production unless explicitly permitted)."""
        if settings.app_env == "production" and payload.enabled and not settings.allow_chaos_in_production:
            raise AuthorizationError("Failure simulation cannot be enabled in production.")

        expires_at = time.time() + settings.chaos_ttl_seconds
        serialized = json.dumps(
            {
                "enabled": payload.enabled,
                "agent": payload.agent,
                "mode": payload.mode,
                "expires_at": expires_at,
                "updated_by": str(actor.id),
            }
        )
        queue.cache_set(_CHAOS_CACHE_KEY, serialized, ttl_seconds=settings.chaos_ttl_seconds)

        if payload.enabled:
            _LOGGER.warning(
                "chaos.failure_simulation_enabled",
                agent=payload.agent,
                mode=payload.mode,
                ttl_seconds=settings.chaos_ttl_seconds,
                actor_id=str(actor.id),
            )
        else:
            _LOGGER.info(
                "chaos.failure_simulation_disabled",
                agent=payload.agent,
                actor_id=str(actor.id),
            )

        AuditService.record_event(
            db,
            event_type="ops.failure_simulation_updated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "enabled": payload.enabled,
                "agent": payload.agent,
                "mode": payload.mode,
                "ttl_seconds": settings.chaos_ttl_seconds,
            },
        )
        db.commit()
        return FailureSimulationConfigOut(
            enabled=payload.enabled,
            agent=payload.agent,
            mode=payload.mode,
        )

    @staticmethod
    def check_agent_fault(
        queue: QueueBackend | None,
        settings: Settings,
        *,
        agent: str,
        attempt: int = 1,
    ) -> tuple[bool, str | None]:
        """Return `(True, mode)` when active failure simulation targets `agent`."""
        cfg = ChaosService.get_config(queue, settings)
        if not cfg.enabled or cfg.agent != agent:
            return False, None

        _LOGGER.warning(
            "chaos.fault_injected",
            agent=agent,
            mode=cfg.mode,
            attempt=attempt,
        )
        return True, cfg.mode
