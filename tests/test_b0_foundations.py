"""Milestone B0 foundation tests: config validation, logging/redaction, request IDs, health/metrics, offline fakes."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.adapters.ocr import OcrExtractionResult
from backend.app.core.config import Settings
from backend.app.core.logging import configure_logging, redact_value
from backend.app.factory import create_app
from backend.app.schemas.common import UserRole
from tests.conftest import _provision_user, login_headers
from tests.fakes import FakeLLMProvider, FakeObjectStorage, FakeOcrAdapter


def test_settings_production_validation_fails_fast(tmp_path: Path) -> None:
    # Default secret_key rejected in production
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(
            app_env="prod",
            debug=False,
            secret_key="change-this-in-production-use-at-least-32-bytes",
            database_url="postgresql+psycopg://docket:docket@localhost:5432/docket",
            cors_origins=["https://docket.example.com"],
        )

    # Debug=True rejected in production
    with pytest.raises(ValidationError, match="DEBUG"):
        Settings(
            app_env="production",
            debug=True,
            secret_key="a" * 40,
            database_url="postgresql+psycopg://docket:docket@localhost:5432/docket",
            cors_origins=["https://docket.example.com"],
        )

    # Wildcard CORS rejected in production
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        Settings(
            app_env="production",
            debug=False,
            secret_key="a" * 40,
            database_url="postgresql+psycopg://docket:docket@localhost:5432/docket",
            cors_origins=["*"],
        )

    # SQLite rejected in production
    with pytest.raises(ValidationError, match="PostgreSQL"):
        Settings(
            app_env="production",
            debug=False,
            secret_key="a" * 40,
            database_url=f"sqlite:///{tmp_path / 'prod.db'}",
            cors_origins=["https://docket.example.com"],
        )

    # Non-test openai/gemini without API key rejected
    with pytest.raises(ValidationError, match="LLM_API_KEY"):
        Settings(
            app_env="dev",
            llm_provider="openai",
            llm_api_key="",
        )

    # Valid production settings pass validation
    valid_prod = Settings(
        app_env="prod",
        debug=False,
        secret_key="prod-unique-random-key-with-more-than-32-bytes",
        database_url="postgresql+psycopg://docket:docket@postgres:5432/docket",
        cors_origins=["https://docket.example.com"],
        llm_provider="gemini",
        llm_api_key="test-key-value",
    )
    assert valid_prod.app_env == "production"


def test_request_id_headers_and_unified_error_envelope(client: TestClient) -> None:
    resp = client.get("/api/v1/healthz")
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID")
    assert resp.json()["status"] == "ok"

    # Caller-supplied X-Request-ID is echoed and included in error envelope
    req_id = "req-trace-abc-123"
    unauth = client.get("/api/v1/auth/me", headers={"X-Request-ID": req_id})
    assert unauth.status_code == 401
    assert unauth.headers.get("X-Request-ID") == req_id
    err = unauth.json()["error"]
    assert err["code"] == "authentication_failed"
    assert err["request_id"] == req_id

    # Validation error (422) uses unified error envelope with request_id
    bad_payload = client.post(
        "/api/v1/auth/login",
        headers={"X-Request-ID": req_id},
        json={"email": "x"},
    )
    assert bad_payload.status_code == 422
    assert bad_payload.headers.get("X-Request-ID") == req_id
    assert bad_payload.json()["error"]["code"] == "validation_error"
    assert bad_payload.json()["error"]["request_id"] == req_id


def test_structlog_redacts_secrets_and_ocr_text(capsys: pytest.CaptureFixture[str]) -> None:
    sample = {
        "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.secret",
        "password": "MyPassword123!",
        "raw_text": "Invoice Vendor: Secret Corp $500",
        "nested": {"llm_api_key": "sk-testsecretvalue123456"},
        "note": "Called with Bearer my-jwt-token-value",
    }
    redacted = redact_value(sample, redact_sensitive=True)
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["password"] == "[REDACTED]"
    assert redacted["raw_text"] == "[REDACTED_OCR_TEXT]"
    assert redacted["nested"]["llm_api_key"] == "[REDACTED]"
    assert "my-jwt-token-value" not in redacted["note"]

    configure_logging(debug=False, redact_sensitive=True)
    logger = logging.getLogger("docket.test.redaction")
    logger.info("auth check", extra={"token": "top-secret"})
    captured = capsys.readouterr().out
    assert "auth check" in captured


def test_healthz_readyz_cached_llm_probe_and_metrics(tmp_path: Path) -> None:
    calls = {"count": 0}
    healthy = {"value": True}

    def fake_probe(_settings: Settings) -> bool:
        calls["count"] += 1
        return healthy["value"]

    settings = Settings(
        app_env="test",
        secret_key="test-secret-key-at-least-32-bytes-long",
        database_url=f"sqlite:///{tmp_path / 'readyz.db'}",
        local_storage_dir=tmp_path / "s3",
        faiss_index_path=tmp_path / "faiss" / "policies.index",
        llm_provider="openai",
        llm_api_key="test-key",
        readyz_llm_cache_ttl_seconds=60,
    )
    app = create_app(settings)
    app.state.llm_health_probe = fake_probe

    with TestClient(app) as client:
        # First call probes once and caches result
        r1 = client.get("/api/v1/readyz")
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["status"] == "ready"
        assert body1["checks"]["llm"] is True
        assert body1["llm"]["cached"] is False
        assert calls["count"] == 1

        # Second call within TTL uses cache without invoking probe again
        r2 = client.get("/api/v1/readyz")
        assert r2.status_code == 200
        assert r2.json()["llm"]["cached"] is True
        assert calls["count"] == 1

        # Clearing cache and flipping probe unhealthy triggers 503 degraded
        app.state.llm_health_cache.clear()
        healthy["value"] = False
        r3 = client.get("/api/v1/readyz")
        assert r3.status_code == 503
        assert r3.json()["status"] == "degraded"
        assert r3.json()["checks"]["llm"] is False

        # Prometheus metrics endpoint returns recorded HTTP metrics
        metrics = client.get("/api/v1/metrics")
        assert metrics.status_code == 200
        assert "docket_http_requests_total" in metrics.text
        assert "docket_http_request_duration_seconds" in metrics.text


def test_offline_workflow_runs_with_fake_llm_ocr_and_storage(
    offline_app: FastAPI,
    offline_client: TestClient,
    fake_llm: FakeLLMProvider,
    fake_ocr: FakeOcrAdapter,
    fake_storage: FakeObjectStorage,
) -> None:
    _provision_user(offline_app, "admin.off@example.com", "Admin", "StrongPass123!", UserRole.ADMIN)
    _provision_user(offline_app, "rev.off@example.com", "Reviewer", "StrongPass123!", UserRole.REVIEWER)
    _provision_user(offline_app, "emp.off@example.com", "Employee", "StrongPass123!", UserRole.EMPLOYEE)

    admin_h = login_headers(offline_client, "admin.off@example.com", "StrongPass123!")
    rev_h = login_headers(offline_client, "rev.off@example.com", "StrongPass123!")
    emp_h = login_headers(offline_client, "emp.off@example.com", "StrongPass123!")

    pol = offline_client.post(
        "/api/v1/policies",
        headers=admin_h,
        files={"file": ("travel.md", b"# Travel\nHotel cap is 300 USD per night.", "text/markdown")},
        data={
            "title": "Offline Travel Policy",
            "category": "lodging",
            "version": "v1.0",
            "effective_date": "2026-01-01",
        },
    )
    assert pol.status_code == 201
    assert (
        offline_client.post("/api/v1/worker/drain-policies", headers=admin_h).json()["processed_count"] == 1
    )

    fake_ocr.fixtures["scan.png"] = OcrExtractionResult(
        raw_text="Vendor: Taj Residency\nInvoice Number: TAJ-99\nInvoice Date: 2026-12-01\nTotal: 200.00\n",
        confidence=0.95,
        extracted_fields={
            "vendor_name": "Taj Residency",
            "invoice_number": "TAJ-99",
            "invoice_date": "2026-12-01",
            "total_amount": "200.00",
        },
        engine="fake_ocr_fixture",
    )

    claim = offline_client.post(
        "/api/v1/claims",
        headers=emp_h,
        json={
            "currency": "USD",
            "subtotal": "180.00",
            "tax_amount": "20.00",
            "total_amount": "200.00",
            "category": "lodging",
        },
    )
    assert claim.status_code == 201
    claim_id = claim.json()["id"]

    up = offline_client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=emp_h,
        files={"file": ("scan.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert up.status_code == 201
    assert up.json()["storage_key"] in fake_storage.objects

    drain = offline_client.post("/api/v1/worker/drain", headers=rev_h)
    assert drain.status_code == 200
    assert drain.json()["processed_count"] == 1
    assert drain.json()["results"][0]["status"] == "compliant"
    assert len(fake_ocr.calls) == 1
    assert len(fake_llm.analyze_calls) == 1
    assert len(fake_llm.synthesize_calls) == 1
