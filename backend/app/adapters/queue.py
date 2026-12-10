"""Workflow queue and short-lived cache adapters (Redis and in-memory fallback)."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime
from typing import Any, Protocol


class QueueBackend(Protocol):
    """Contract for async job queueing, DLQ routing, and short-lived cache."""

    def enqueue(self, queue_name: str, payload: dict[str, Any]) -> str:
        """Push a job onto `queue_name` and return its assigned job ID."""

    def dequeue(self, queue_name: str) -> dict[str, Any] | None:
        """Pop the next queued job from `queue_name` if available."""

    def send_to_dlq(self, dlq_name: str, payload: dict[str, Any], error: str) -> None:
        """Push an exhausted job onto the dead-letter queue."""

    def queue_depth(self, queue_name: str) -> int:
        """Return number of pending items in `queue_name`."""

    def cache_set(self, key: str, value: str, ttl_seconds: int = 300) -> None:
        """Store a short-lived cache value."""

    def cache_get(self, key: str) -> str | None:
        """Fetch a short-lived cache value if present and unexpired."""

    def healthcheck(self) -> bool:
        """Return True if the queue backend is healthy."""


class InMemoryQueueBackend:
    """Thread-safe in-memory queue and TTL cache for local development and tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queues: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
        self._cache: dict[str, tuple[str, float]] = {}

    def enqueue(self, queue_name: str, payload: dict[str, Any]) -> str:
        job_id = str(uuid.uuid4())
        envelope = {
            "job_id": job_id,
            "enqueued_at": datetime.now(UTC).isoformat(),
            "attempts": 0,
            "payload": payload,
        }
        with self._lock:
            self._queues[queue_name].append(envelope)
        return job_id

    def dequeue(self, queue_name: str) -> dict[str, Any] | None:
        with self._lock:
            q = self._queues.get(queue_name)
            if not q:
                return None
            return q.popleft()

    def send_to_dlq(self, dlq_name: str, payload: dict[str, Any], error: str) -> None:
        dlq_entry = {
            "failed_at": datetime.now(UTC).isoformat(),
            "error": error,
            "job": payload,
        }
        with self._lock:
            self._queues[dlq_name].append(dlq_entry)

    def queue_depth(self, queue_name: str) -> int:
        with self._lock:
            return len(self._queues.get(queue_name, ()))

    def cache_set(self, key: str, value: str, ttl_seconds: int = 300) -> None:
        expires_at = time.monotonic() + max(1, ttl_seconds)
        with self._lock:
            self._cache[key] = (value, expires_at)

    def cache_get(self, key: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            item = self._cache.get(key)
            if item is None:
                return None
            value, expires_at = item
            if now >= expires_at:
                del self._cache[key]
                return None
            return value

    def healthcheck(self) -> bool:
        return True


class RedisQueueBackend:
    """Redis-backed queue, DLQ, and short-lived cache."""

    def __init__(self, redis_url: str) -> None:
        import redis

        self.client = redis.Redis.from_url(redis_url, decode_responses=True)

    def enqueue(self, queue_name: str, payload: dict[str, Any]) -> str:
        job_id = str(uuid.uuid4())
        envelope = {
            "job_id": job_id,
            "enqueued_at": datetime.now(UTC).isoformat(),
            "attempts": 0,
            "payload": payload,
        }
        self.client.lpush(queue_name, json.dumps(envelope, default=str))
        return job_id

    def dequeue(self, queue_name: str) -> dict[str, Any] | None:
        raw = self.client.rpop(queue_name)
        if not isinstance(raw, (str, bytes)):
            return None
        loaded = json.loads(raw)
        return loaded if isinstance(loaded, dict) else None

    def send_to_dlq(self, dlq_name: str, payload: dict[str, Any], error: str) -> None:
        dlq_entry = {
            "failed_at": datetime.now(UTC).isoformat(),
            "error": error,
            "job": payload,
        }
        self.client.lpush(dlq_name, json.dumps(dlq_entry, default=str))

    def queue_depth(self, queue_name: str) -> int:
        return int(self.client.llen(queue_name))

    def cache_set(self, key: str, value: str, ttl_seconds: int = 300) -> None:
        self.client.setex(key, max(1, ttl_seconds), value)

    def cache_get(self, key: str) -> str | None:
        val = self.client.get(key)
        if isinstance(val, bytes):
            return val.decode("utf-8")
        return val if isinstance(val, str) else None

    def healthcheck(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:
            return False
