"""Liveness and infrastructure readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.deps import get_app_settings, get_db, get_queue, get_storage, get_vector_store
from backend.app.core.config import Settings

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check(settings: Settings = Depends(get_app_settings)) -> dict[str, str]:
    """Liveness probe for Nginx and container orchestration."""
    return {"status": "ok", "service": settings.app_name}


@router.get("/ready")
def readiness_check(
    response: Response,
    db: Session = Depends(get_db),
    storage: ObjectStorageBackend = Depends(get_storage),
    queue: QueueBackend = Depends(get_queue),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
) -> dict[str, object]:
    """Readiness probe verifying database, object storage, queue, and FAISS vector store."""
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    storage_ok = storage.healthcheck()
    queue_ok = queue.healthcheck()
    faiss_ok = vector_store.healthcheck()
    all_ok = db_ok and storage_ok and queue_ok and faiss_ok

    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if all_ok else "degraded",
        "checks": {
            "database": db_ok,
            "storage": storage_ok,
            "queue": queue_ok,
            "faiss_vector_store": faiss_ok,
        },
        "faiss_indexed_vectors": vector_store.count(),
    }
