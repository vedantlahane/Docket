"""Shared pytest fixtures for isolated Docket API and FAISS tests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.db.models import User
from backend.app.factory import create_app
from backend.app.ingestion.pipeline import PolicyIngestionPipeline
from backend.app.schemas.auth import UserRegisterIn
from backend.app.schemas.common import UserRole
from backend.app.services.auth_service import AuthService
from backend.app.worker.runner import ClaimWorker
from backend.app.workflow.graph import ClaimWorkflowOrchestrator, WorkflowRuntime
from tests.fakes import FakeLLMProvider, FakeObjectStorage, FakeOcrAdapter


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated settings backed by temporary SQLite, storage, and FAISS paths."""
    return Settings(
        app_env="test",
        debug=True,
        secret_key="test-secret-key-at-least-32-bytes-long",
        database_url=f"sqlite:///{tmp_path / 'docket_test.db'}",
        storage_backend="local",
        local_storage_dir=tmp_path / "s3",
        max_upload_size_bytes=1024 * 64,  # 64 KB for fast oversized-upload tests
        queue_backend="memory",
        faiss_index_path=tmp_path / "faiss" / "policies.index",
        embedding_backend="local_hash",
        embedding_dimension=384,
        llm_provider="fallback",
        llm_api_key=None,
        llm_fallback_provider="fallback",
        llm_fallback_api_key=None,
        llm_tertiary_provider="fallback",
        llm_tertiary_api_key=None,
    )


@pytest.fixture()
def app(test_settings: Settings) -> FastAPI:
    """Instantiate an isolated FastAPI app."""
    return create_app(test_settings)


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient."""
    with TestClient(app) as test_client:
        yield test_client


def _provision_user(app: FastAPI, email: str, full_name: str, password: str, role: UserRole) -> User:
    session_factory = app.state.session_factory
    with session_factory() as db:
        return AuthService.create_user(
            db,
            payload=UserRegisterIn(
                email=email,
                full_name=full_name,
                password=password,
                role=role,
            ),
            allow_privileged_roles=True,
        )


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    """Log in via API and return Bearer authorization headers."""
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def admin_headers(app: FastAPI, client: TestClient) -> dict[str, str]:
    _provision_user(app, "admin@example.com", "Policy Admin", "StrongPass123!", UserRole.ADMIN)
    return login_headers(client, "admin@example.com", "StrongPass123!")


@pytest.fixture()
def reviewer_headers(app: FastAPI, client: TestClient) -> dict[str, str]:
    _provision_user(app, "reviewer@example.com", "Finance Reviewer", "StrongPass123!", UserRole.REVIEWER)
    return login_headers(client, "reviewer@example.com", "StrongPass123!")


@pytest.fixture()
def employee_headers(app: FastAPI, client: TestClient) -> dict[str, str]:
    _provision_user(app, "alice@example.com", "Alice Employee", "StrongPass123!", UserRole.EMPLOYEE)
    return login_headers(client, "alice@example.com", "StrongPass123!")


@pytest.fixture()
def employee2_headers(app: FastAPI, client: TestClient) -> dict[str, str]:
    _provision_user(app, "bob@example.com", "Bob Employee", "StrongPass123!", UserRole.EMPLOYEE)
    return login_headers(client, "bob@example.com", "StrongPass123!")


@pytest.fixture()
def fake_llm() -> FakeLLMProvider:
    return FakeLLMProvider()


@pytest.fixture()
def fake_ocr() -> FakeOcrAdapter:
    return FakeOcrAdapter()


@pytest.fixture()
def fake_storage() -> FakeObjectStorage:
    return FakeObjectStorage()


@pytest.fixture()
def offline_app(
    test_settings: Settings,
    fake_llm: FakeLLMProvider,
    fake_ocr: FakeOcrAdapter,
    fake_storage: FakeObjectStorage,
) -> FastAPI:
    """FastAPI app wired with in-memory FakeObjectStorage, FakeOcrAdapter, and FakeLLMProvider."""
    app = create_app(test_settings)
    runtime = WorkflowRuntime(
        settings=test_settings,
        session_factory=app.state.session_factory,
        storage=fake_storage,
        embedder=app.state.embedder,
        vector_store=app.state.vector_store,
        ocr=fake_ocr,
        llm=fake_llm,
    )
    orchestrator = ClaimWorkflowOrchestrator(runtime)
    ingestion_pipeline = PolicyIngestionPipeline(
        session_factory=app.state.session_factory,
        storage=fake_storage,
        embedder=app.state.embedder,
        vector_store=app.state.vector_store,
    )
    worker = ClaimWorker(
        settings=test_settings,
        session_factory=app.state.session_factory,
        queue=app.state.queue,
        orchestrator=orchestrator,
        ingestion_pipeline=ingestion_pipeline,
    )
    app.state.storage = fake_storage
    app.state.ocr = fake_ocr
    app.state.llm = fake_llm
    app.state.orchestrator = orchestrator
    app.state.ingestion_pipeline = ingestion_pipeline
    app.state.worker = worker
    return app


@pytest.fixture()
def offline_client(offline_app: FastAPI) -> Generator[TestClient, None, None]:
    """TestClient backed by offline fake LLM, OCR, and storage adapters."""
    with TestClient(offline_app) as test_client:
        yield test_client
