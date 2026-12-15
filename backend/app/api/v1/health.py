"""Liveness, readiness, and Prometheus metrics endpoints."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.deps import get_app_settings, get_db, get_queue, get_storage, get_vector_store
from backend.app.core.config import Settings, resolve_openai_compatible_base_url
from backend.app.core.metrics import render_prometheus_metrics

router = APIRouter(tags=["Health"])


def _probe_llm_reachability(settings: Settings, custom_probe: Callable[[Settings], bool] | None) -> bool:
    if settings.llm_provider == "fallback":
        return True
    if custom_probe is not None:
        return bool(custom_probe(settings))

    timeout = min(settings.llm_timeout_seconds, 3.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            if settings.llm_provider in {"openai", "groq"}:
                base_url = resolve_openai_compatible_base_url(settings.llm_provider, settings.llm_base_url)
                resp = client.get(
                    f"{base_url}/models",
                    headers={"Authorization": f"Bearer {settings.llm_api_key or ''}"},
                )
                return resp.status_code < 500
            if settings.llm_provider == "gemini":
                resp = client.get(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{settings.llm_model}",
                    headers={"X-goog-api-key": settings.llm_api_key or ""},
                )
                return resp.status_code < 500
    except httpx.HTTPError:
        return False
    return False


def _cached_llm_status(request: Request, settings: Settings) -> dict[str, Any]:
    cache: dict[str, Any] = getattr(request.app.state, "llm_health_cache", {})
    custom_probe = getattr(request.app.state, "llm_health_probe", None)
    now = time.monotonic()
    ttl = float(settings.readyz_llm_cache_ttl_seconds)

    cached_entry = cache.get(settings.llm_provider)
    if cached_entry is not None and (now - cached_entry["checked_at"]) < ttl:
        return {
            "provider": settings.llm_provider,
            "reachable": bool(cached_entry["reachable"]),
            "cached": True,
        }

    reachable = _probe_llm_reachability(settings, custom_probe)
    cache[settings.llm_provider] = {"reachable": reachable, "checked_at": now}
    request.app.state.llm_health_cache = cache
    return {
        "provider": settings.llm_provider,
        "reachable": reachable,
        "cached": False,
    }


def _run_core_checks(
    db: Session,
    storage: ObjectStorageBackend,
    queue: QueueBackend,
    vector_store: FaissPolicyVectorStore,
) -> dict[str, bool]:
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return {
        "database": db_ok,
        "storage": storage.healthcheck(),
        "queue": queue.healthcheck(),
        "faiss_vector_store": vector_store.healthcheck(),
    }


@router.get("/health")
def health_check(settings: Settings = Depends(get_app_settings)) -> dict[str, str]:
    """Liveness probe for Nginx and container orchestration."""
    return {"status": "ok", "service": settings.app_name}


@router.get("/healthz")
def healthz_check(settings: Settings = Depends(get_app_settings)) -> dict[str, str]:
    """Standard Kubernetes/compose liveness probe."""
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
    }


@router.get("/ready")
def readiness_check(
    response: Response,
    db: Session = Depends(get_db),
    storage: ObjectStorageBackend = Depends(get_storage),
    queue: QueueBackend = Depends(get_queue),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
) -> dict[str, object]:
    """Readiness probe verifying database, object storage, queue, and FAISS vector store."""
    checks = _run_core_checks(db, storage, queue, vector_store)
    all_ok = all(checks.values())

    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if all_ok else "degraded",
        "checks": checks,
        "faiss_indexed_vectors": vector_store.count(),
    }


@router.get("/readyz")
def readyz_check(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    storage: ObjectStorageBackend = Depends(get_storage),
    queue: QueueBackend = Depends(get_queue),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, object]:
    """Readiness probe verifying database, storage, queue, FAISS, and cached LLM reachability."""
    core_checks = _run_core_checks(db, storage, queue, vector_store)
    llm_info = _cached_llm_status(request, settings)
    checks = {**core_checks, "llm": bool(llm_info["reachable"])}
    all_ok = all(checks.values())

    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if all_ok else "degraded",
        "checks": checks,
        "llm": llm_info,
        "faiss_indexed_vectors": vector_store.count(),
    }


@router.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> Response:
    """Expose Prometheus metrics (must be restricted to internal access via nginx)."""
    payload, content_type = render_prometheus_metrics()
    return Response(content=payload, media_type=content_type)
