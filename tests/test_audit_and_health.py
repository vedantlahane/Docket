"""Tests for health/readiness probes and append-only audit trail access."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_readiness_endpoints(client: TestClient) -> None:
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = client.get("/api/v1/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["checks"] == {
        "database": True,
        "storage": True,
        "queue": True,
        "faiss_vector_store": True,
    }
    assert body["faiss_indexed_vectors"] == 0


def test_audit_events_rbac_and_claim_filtering(
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    claim = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Uber",
            "invoice_number": "UB-42",
            "total_amount": "32.50",
            "category": "ground_transport",
        },
    )
    assert claim.status_code == 201
    claim_id = claim.json()["id"]

    # Employees cannot query global audit trail
    assert client.get("/api/v1/audit/events", headers=employee_headers).status_code == 403

    # Reviewer can query claim audit events
    events_resp = client.get(
        f"/api/v1/audit/events?claim_id={claim_id}",
        headers=reviewer_headers,
    )
    assert events_resp.status_code == 200
    event_types = {ev["event_type"] for ev in events_resp.json()}
    assert {"claim.created", "claim.queued"}.issubset(event_types)
