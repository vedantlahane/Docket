"""Tests for built-in observability: telemetry ingest, diagnostics buffer, redaction, and isolation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.factory import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{tmp_path / 'diag.db'}",
        storage_backend="local",
        local_storage_dir=str(tmp_path / "storage"),
        queue_backend="memory",
        faiss_index_path=str(tmp_path / "faiss" / "policies.index"),
        faiss_id_map_path=str(tmp_path / "faiss" / "policies.map.json"),
        secret_key="test-secret-key-for-diagnostics-1234567890",
        auto_create_tables=True,
        seed_demo_data=False,
        allow_public_registration=True,
        ocr_mode="text_only",
        llm_provider="fallback",
        embedding_provider="deterministic",
    )
    return TestClient(create_app(settings))


def _onboard_org(
    client: TestClient, *, slug: str, name: str, email: str
) -> tuple[dict[str, Any], dict[str, str]]:
    resp = client.post(
        "/api/v1/auth/register-org",
        json={
            "org_slug": slug,
            "org_name": name,
            "default_currency": "INR",
            "country_code": "IN",
            "tax_regime": "india_gst",
            "seed_default_categories": True,
            "admin_email": email,
            "admin_full_name": f"{name} Admin",
            "admin_password": "StrongPassword123!",
        },
    )
    assert resp.status_code == 201, resp.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPassword123!"})
    assert login.status_code == 200, login.text
    return resp.json(), {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_diagnostics_capture_redaction_correlation_and_tenant_isolation(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _, admin_a = _onboard_org(client, slug="acme", name="Acme", email="admin@acme.test")
        _, admin_b = _onboard_org(client, slug="globex", name="Globex", email="admin@globex.test")

        # Create employee in Org A to verify RBAC
        emp_res = client.post(
            "/api/v1/auth/users",
            headers=admin_a,
            json={
                "email": "emp@acme.test",
                "full_name": "Emp One",
                "password": "EmployeePass123!",
                "role": "employee",
            },
        )
        assert emp_res.status_code == 201
        emp_login = client.post(
            "/api/v1/auth/login",
            json={"email": "emp@acme.test", "password": "EmployeePass123!"},
        )
        emp_headers = {"Authorization": f"Bearer {emp_login.json()['access_token']}"}

        # Employee cannot access diagnostics
        assert client.get("/api/v1/ops/diagnostics", headers=emp_headers).status_code == 403
        assert client.delete("/api/v1/ops/diagnostics", headers=emp_headers).status_code == 403

        # Frontend telemetry ingestion scrubs secrets/PII and strips query strings
        ingest = client.post(
            "/api/v1/telemetry/events",
            headers=admin_a,
            json={
                "events": [
                    {
                        "source": "frontend",
                        "level": "error",
                        "event_type": "ui.error_boundary",
                        "message": "Boom for alice@acme.test with Bearer supersecrettoken12345",
                        "request_id": "req_ui_trace_1",
                        "path": "/api/v1/claims?token=secret",
                        "route": "/submit?mode=guided",
                        "stack": "TypeError: oops\n    at SubmitPage.tsx:10",
                        "context": {"api_key": "sk-1234567890abcdef"},
                    }
                ]
            },
        )
        assert ingest.status_code == 202, ingest.text
        assert ingest.json()["accepted"] == 1

        # Trigger a 404 with custom X-Request-ID -> middleware captures correlated event
        miss = client.get(
            "/api/v1/claims/00000000-0000-0000-0000-000000009999",
            headers={**admin_a, "X-Request-ID": "req_corr_404"},
        )
        assert miss.status_code == 404
        assert miss.headers.get("X-Request-ID") == "req_corr_404"

        # Org A sees both scrubbed frontend event and correlated 404
        diag_a = client.get("/api/v1/ops/diagnostics", headers=admin_a)
        assert diag_a.status_code == 200
        body_a = diag_a.json()
        assert body_a["summary"]["total"] == 2
        ui_ev = next(e for e in body_a["events"] if e["request_id"] == "req_ui_trace_1")
        assert "alice@acme.test" not in ui_ev["message"]
        assert "supersecrettoken12345" not in ui_ev["message"]
        assert "[EMAIL_REDACTED]" in ui_ev["message"]
        assert "Bearer [REDACTED]" in ui_ev["message"]
        assert ui_ev["path"] == "/api/v1/claims"
        assert ui_ev["route"] == "/submit"
        assert ui_ev["context"]["api_key"] == "[REDACTED]"

        corr_ev = client.get("/api/v1/ops/diagnostics?request_id=req_corr_404", headers=admin_a).json()
        assert len(corr_ev["events"]) == 1
        assert corr_ev["events"][0]["status_code"] == 404

        # Cross-tenant isolation: Org B admin sees zero events from Org A
        diag_b = client.get("/api/v1/ops/diagnostics", headers=admin_b).json()
        assert diag_b["events"] == []

        # Clear removes only Org A's events
        cleared = client.delete("/api/v1/ops/diagnostics", headers=admin_a).json()
        assert cleared["cleared"] == 2
        assert client.get("/api/v1/ops/diagnostics", headers=admin_a).json()["events"] == []
