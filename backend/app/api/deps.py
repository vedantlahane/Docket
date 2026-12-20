"""FastAPI dependency providers for database sessions, adapters, auth, and RBAC."""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import cast
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import LLMProvider
from backend.app.adapters.ocr import OcrAdapter
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthenticationError, AuthorizationError
from backend.app.core.security import decode_access_token
from backend.app.db.models import Organization, User
from backend.app.db.session import yield_db_session
from backend.app.ingestion.pipeline import PolicyIngestionPipeline
from backend.app.schemas.common import UserRole
from backend.app.worker.runner import ClaimWorker
from backend.app.workflow.graph import ClaimWorkflowOrchestrator

_bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    """Return Settings attached to app.state."""
    return cast(Settings, request.app.state.settings)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Provide a request-scoped SQLAlchemy Session."""
    yield from yield_db_session(request.app.state.session_factory)


def get_storage(request: Request) -> ObjectStorageBackend:
    """Return configured object storage adapter (local or AWS S3)."""
    return cast(ObjectStorageBackend, request.app.state.storage)


def get_queue(request: Request) -> QueueBackend:
    """Return configured queue adapter (in-memory or Redis)."""
    return cast(QueueBackend, request.app.state.queue)


def get_embedder(request: Request) -> EmbeddingProvider:
    """Return configured text embedding provider."""
    return cast(EmbeddingProvider, request.app.state.embedder)


def get_ocr(request: Request) -> OcrAdapter:
    """Return configured OCR adapter."""
    return cast(OcrAdapter, request.app.state.ocr)


def get_llm(request: Request) -> LLMProvider:
    """Return configured LLM provider wrapper."""
    return cast(LLMProvider, request.app.state.llm)


def get_vector_store(request: Request) -> FaissPolicyVectorStore:
    """Return configured FAISS policy vector store."""
    return cast(FaissPolicyVectorStore, request.app.state.vector_store)


def get_orchestrator(request: Request) -> ClaimWorkflowOrchestrator:
    """Return configured LangGraph workflow orchestrator."""
    return cast(ClaimWorkflowOrchestrator, request.app.state.orchestrator)


def get_ingestion_pipeline(request: Request) -> PolicyIngestionPipeline:
    """Return configured policy knowledge base ingestion pipeline."""
    return cast(PolicyIngestionPipeline, request.app.state.ingestion_pipeline)


def get_worker(request: Request) -> ClaimWorker:
    """Return configured background claim processing worker."""
    return cast(ClaimWorker, request.app.state.worker)


def get_session_factory(request: Request) -> sessionmaker[Session]:
    """Return SQLAlchemy session factory for short-lived streaming DB reads."""
    return cast(sessionmaker[Session], request.app.state.session_factory)


def authenticate_bearer_token(db: Session, *, token: str, settings: Settings) -> User:
    """Validate JWT token and return the corresponding active User."""
    claims = decode_access_token(token, secret_key=settings.secret_key)
    try:
        user_id = UUID(str(claims["sub"]))
    except ValueError as exc:
        raise AuthenticationError("Invalid user identifier in token.") from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User account does not exist or is inactive.")
    token_tenant = claims.get("tenant_id")
    if token_tenant is not None and str(token_tenant) != str(user.tenant_id):
        raise AuthenticationError("Access token tenant mismatch.")
    org = db.get(Organization, user.tenant_id)
    if org is not None and not org.is_active:
        raise AuthenticationError("Organization is inactive.")
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Decode JWT bearer token and load active user from database."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing or invalid Bearer authorization header.")
    return authenticate_bearer_token(db, token=credentials.credentials, settings=settings)


def require_roles(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Build a FastAPI dependency enforcing RBAC role membership."""
    allowed = set(allowed_roles)

    def _dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            role_names = ", ".join(sorted(r.value for r in allowed))
            raise AuthorizationError(
                f"Role '{current_user.role.value}' is not authorized; requires one of: {role_names}."
            )
        return current_user

    return _dependency
