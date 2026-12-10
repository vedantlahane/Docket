"""Per-app API rate limiter using slowapi/limits (isolated memory or Redis)."""

from __future__ import annotations

import time
from typing import Any

from fastapi import Request
from limits import parse
from limits.storage import storage_from_string
from limits.strategies import FixedWindowRateLimiter
from slowapi.util import get_remote_address

from backend.app.core.config import Settings
from backend.app.core.exceptions import RateLimitExceededError


class RateLimiterService:
    """Evaluates per-route rate limits using memory in dev/test and Redis in prod."""

    def __init__(self, settings: Settings) -> None:
        storage_uri = settings.redis_url if settings.queue_backend == "redis" else "memory://"
        self._storage: Any = storage_from_string(storage_uri)
        self._strategy = FixedWindowRateLimiter(self._storage)

    def check(self, request: Request, *, scope: str, limit_spec: str) -> None:
        """Raise RateLimitExceededError if the caller has exhausted its window."""
        parsed = parse(limit_spec)
        client_key = get_remote_address(request) or "unknown"
        if not self._strategy.hit(parsed, scope, client_key):
            stats = self._strategy.get_window_stats(parsed, scope, client_key)
            retry_after = max(1, int(stats.reset_time - time.time()))
            raise RateLimitExceededError(
                f"Rate limit exceeded ({limit_spec}). Retry after {retry_after}s.",
                details={"retry_after_seconds": retry_after, "scope": scope},
                retry_after=retry_after,
            )


def enforce_login_rate_limit(request: Request) -> None:
    """FastAPI dependency applying configured rate limits to authentication attempts."""
    rate_limiter: RateLimiterService | None = getattr(request.app.state, "rate_limiter", None)
    settings: Settings | None = getattr(request.app.state, "settings", None)
    if rate_limiter is None or settings is None:
        return
    rate_limiter.check(request, scope="auth:login", limit_spec=settings.login_rate_limit)
