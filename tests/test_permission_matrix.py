"""Server-side RBAC and object-level authorization matrix across all /api/v1 routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_role_by_route_permission_matrix(
    client: TestClient,
    employee_headers: dict[str, str],
    employee2_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    # Setup: Employee 1 submits a claim + document; Admin creates a policy + rule
    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Matrix Hotel",
            "invoice_number": "MX-100",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "100.00",
            "tax_amount": "10.00",
            "total_amount": "110.00",
            "category": "lodging",
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    doc_resp = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("invoice.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        data={"document_type": "invoice"},
    )
    assert doc_resp.status_code == 201
    doc_id = doc_resp.json()["id"]

    policy_resp = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        data={
            "title": "Travel Policy",
            "category": "lodging",
            "version": "1.0",
            "effective_date": "2026-01-01",
        },
        files={"file": ("policy.txt", b"Hotel receipts required above 25 USD.", "text/plain")},
    )
    assert policy_resp.status_code == 201
    policy_id = policy_resp.json()["id"]

    rule_resp = client.post(
        "/api/v1/rules",
        headers=admin_headers,
        json={
            "policy_id": policy_id,
            "rule_code": "MX_LODGING_01",
            "name": "Lodging cap",
            "category": "lodging",
            "max_amount": "300.00",
            "currency": "USD",
            "requires_receipt_over": "25.00",
            "approval_role_required": "reviewer",
            "effective_date": "2026-01-01",
        },
    )
    assert rule_resp.status_code == 201
    rule_id = rule_resp.json()["id"]

    role_headers: dict[str, dict[str, str]] = {
        "anon": {},
        "emp1": employee_headers,
        "emp2": employee2_headers,
        "reviewer": reviewer_headers,
        "admin": admin_headers,
    }

    # Tuple: (method, path, payload_kwargs, expected_by_role)
    matrix = [
        (
            "GET",
            "/api/v1/auth/me",
            {},
            {"anon": 401, "emp1": 200, "emp2": 200, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            "/api/v1/auth/users",
            {
                "json": {
                    "email": "x@example.com",
                    "full_name": "X",
                    "password": "Password123!",
                    "role": "employee",
                }
            },
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403},
        ),
        (
            "GET",
            "/api/v1/claims",
            {},
            {"anon": 401, "emp1": 200, "emp2": 200, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            f"/api/v1/claims/{claim_id}",
            {},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            f"/api/v1/claims/{claim_id}/findings",
            {},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            f"/api/v1/claims/{claim_id}/trace",
            {},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/claims/{claim_id}/resume",
            {"json": {"notes": "noop", "requeueProcessing": False}},
            {"anon": 401, "emp2": 403},
        ),
        (
            "GET",
            f"/api/v1/documents/{doc_id}",
            {},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/claims/{claim_id}/clarification-reply",
            {"json": {"message": "reply", "documentIds": []}},
            {"anon": 401, "emp2": 403},
        ),
        (
            "GET",
            f"/api/v1/claims/{claim_id}/chat",
            {},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/claims/{claim_id}/chat",
            {"json": {"question": "Why was this flagged?"}},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            "/api/v1/reviews/batch-approve",
            {"json": {"claimIds": [claim_id]}},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 409, "admin": 409},
        ),
        (
            "GET",
            "/api/v1/reviews/queue",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/reviews/claims/{claim_id}/decision",
            {"json": {"action": "approve", "notes": "ok"}},
            {"anon": 401, "emp1": 403, "emp2": 403},
        ),
        (
            "GET",
            f"/api/v1/reviews/claims/{claim_id}/decisions",
            {},
            {"anon": 401, "emp1": 200, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/policies",
            {},
            {"anon": 401, "emp1": 200, "emp2": 200, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            f"/api/v1/policies/{policy_id}",
            {},
            {"anon": 401, "emp1": 200, "emp2": 200, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/policies/{policy_id}/ingest",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/policies/{policy_id}/deactivate",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/rules",
            {},
            {"anon": 401, "emp1": 200, "emp2": 200, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/rules/{rule_id}/verify",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/notifications",
            {},
            {"anon": 401, "emp1": 200, "emp2": 200, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/audit/events",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/audit/verify",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/audit/export.csv",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "GET",
            "/api/v1/insights",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 200, "admin": 200},
        ),
        (
            "POST",
            "/api/v1/insights/evaluations/run",
            {"json": {"datasetName": "rbac_check"}},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403},
        ),
        (
            "GET",
            "/api/v1/ops/jobs",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 200},
        ),
        (
            "POST",
            f"/api/v1/ops/jobs/{claim_id}/retry",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 404},
        ),
        (
            "GET",
            "/api/v1/ops/failure-simulation",
            {},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 200},
        ),
        (
            "PUT",
            "/api/v1/ops/failure-simulation",
            {"json": {"enabled": False, "agent": "policy_rag", "mode": "transient"}},
            {"anon": 401, "emp1": 403, "emp2": 403, "reviewer": 403, "admin": 200},
        ),
    ]

    for method, path, kwargs, expectations in matrix:
        for role_key, expected_status in expectations.items():
            resp = client.request(method, path, headers=role_headers[role_key], **kwargs)
            assert resp.status_code == expected_status, (
                f"{method} {path} as {role_key} returned {resp.status_code} != {expected_status}: {resp.text}"
            )
            if expected_status >= 400:
                assert "error" in resp.json()
                assert "request_id" in resp.json()["error"]

    # Process claim before verifying SSE stream RBAC so terminal events finish immediately.
    assert client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers).status_code == 200
    for role_key, expected_status in {
        "anon": 401,
        "emp1": 200,
        "emp2": 403,
        "reviewer": 200,
        "admin": 200,
    }.items():
        resp = client.get(f"/api/v1/claims/{claim_id}/stream", headers=role_headers[role_key])
        assert resp.status_code == expected_status, f"/stream as {role_key}: {resp.status_code}"


@pytest.mark.parametrize("path", ["/api/v1/health", "/api/v1/healthz", "/api/v1/ready", "/api/v1/readyz"])
def test_health_probes_accessible_without_auth(client: TestClient, path: str) -> None:
    resp = client.get(path)
    assert resp.status_code == 200
