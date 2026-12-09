"""End-to-end tests for LangGraph workflow, Quality Gate, parallel audit agents, and routing."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _seed_lodging_policy_and_rule(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    policy_resp = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        files={
            "file": (
                "travel_policy.md",
                b"# Travel Policy\nHotel lodging limit is 300 USD per night. Receipt required over 25 USD.",
                "text/markdown",
            )
        },
        data={
            "title": "Corporate Lodging Policy",
            "category": "lodging",
            "version": "v1.0",
            "effective_date": "2026-01-01",
        },
    )
    assert policy_resp.status_code == 201
    policy_id = policy_resp.json()["id"]

    chunks_resp = client.post(
        f"/api/v1/policies/{policy_id}/chunks",
        headers=admin_headers,
        json={
            "chunks": [
                {
                    "section": "4.1 Lodging Allowance",
                    "page_number": 3,
                    "content": "Hotel lodging reimbursement cap is 300 USD per night; itemized receipt required over 25 USD.",
                }
            ]
        },
    )
    assert chunks_resp.status_code == 201

    rule_resp = client.post(
        "/api/v1/rules",
        headers=admin_headers,
        json={
            "policy_id": policy_id,
            "rule_code": "LODGING_MAX_300",
            "name": "Hotel Nightly Limit",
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
    assert client.post(f"/api/v1/rules/{rule_id}/verify", headers=admin_headers).status_code == 200


def test_compliant_claim_end_to_end_via_worker_drain(
    app: FastAPI,
    client: TestClient,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    employee_headers: dict[str, str],
) -> None:
    _seed_lodging_policy_and_rule(client, admin_headers)

    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Marriott Downtown",
            "invoice_number": "MAR-1001",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "200.00",
            "tax_amount": "20.00",
            "total_amount": "220.00",
            "category": "lodging",
            "description": "Client onsite hotel stay",
            "line_items": [
                {
                    "description": "Room charge",
                    "quantity": "1",
                    "unit_price": "200.00",
                    "amount": "200.00",
                    "category": "lodging",
                }
            ],
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    invoice_txt = (
        b"Vendor: Marriott Downtown\n"
        b"Invoice Number: MAR-1001\n"
        b"Invoice Date: 2026-12-01\n"
        b"Total: 220.00\n"
    )
    upload = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("marriott.txt", invoice_txt, "text/plain")},
        data={"document_type": "invoice"},
    )
    assert upload.status_code == 201

    # Employee cannot call /worker/drain
    assert client.post("/api/v1/worker/drain", headers=employee_headers).status_code == 403

    # Reviewer drains queue -> executes LangGraph workflow
    drain = client.post("/api/v1/worker/drain", headers=reviewer_headers)
    assert drain.status_code == 200, drain.text
    drain_data = drain.json()
    assert drain_data["processed_count"] == 1
    result = drain_data["results"][0]
    assert result["status"] == "compliant"
    assert result["risk_level"] == "low"
    assert result["passed_quality_gate"] is True

    # Verify parallel agent nodes executed and persisted findings + extracted data
    executed_nodes = {step["node"] for step in result["trace"]}
    assert {
        "retrieve_documents",
        "ocr_extract",
        "normalize_and_check_confidence",
        "start_parallel_analysis",
        "validation_agent",
        "duplicate_agent",
        "policy_rag_agent",
        "audit_synthesis",
    }.issubset(executed_nodes)

    findings = client.get(f"/api/v1/claims/{claim_id}/findings", headers=reviewer_headers).json()
    agent_types = {f["agent_type"] for f in findings}
    assert agent_types == {"validation", "duplicate", "policy_rag", "synthesis"}

    detail = client.get(f"/api/v1/claims/{claim_id}", headers=employee_headers).json()
    assert detail["status"] == "compliant"
    assert len(detail["extracted_records"]) == 1
    assert detail["extracted_records"][0]["passed_quality_gate"] is True

    # Audit trail contains workflow.completed trace and metrics
    events = client.get(
        f"/api/v1/audit/events?claim_id={claim_id}&event_type=workflow.completed",
        headers=reviewer_headers,
    ).json()
    assert len(events) == 1
    assert events[0]["payload"]["checkpoint_thread_id"] == result["checkpoint_thread_id"]


def test_quality_gate_failure_manual_correction_and_reprocess_flow(
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    # Claim missing vendor_name, invoice_date, and with an unreadable image scan
    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "currency": "USD",
            "total_amount": "0.00",
            "category": "lodging",
            "enqueue_processing": False,
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    upload = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("blurry_scan.png", b"\x89PNG\r\n\x1a\nbad", "image/png")},
    )
    assert upload.status_code == 201

    proc1 = client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers)
    assert proc1.status_code == 200, proc1.text
    assert proc1.json()["passed_quality_gate"] is False
    assert proc1.json()["status"] == "needs_manual_correction"
    assert proc1.json()["findings_count"] == 0

    # Employee cannot bypass manual correction by calling /process directly once outside 'submitted'
    assert client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers).status_code == 403

    # Employee received quality-gate notification
    notifs = client.get("/api/v1/notifications?unread_only=true", headers=employee_headers).json()
    assert len(notifs) == 1
    assert "manual correction" in notifs[0]["message"].lower()

    # Employee supplies missing fields via manual correction & requeues
    corr = client.post(
        f"/api/v1/reviews/claims/{claim_id}/manual-correction",
        headers=employee_headers,
        json={
            "vendor_name": "Hyatt Regency",
            "invoice_number": "HY-77",
            "invoice_date": "2026-12-03",
            "subtotal": "120.00",
            "tax_amount": "12.00",
            "total_amount": "132.00",
            "notes": "Filled missing details from blurry receipt",
            "requeue_processing": True,
        },
    )
    assert corr.status_code == 200

    # Draining queue passes Quality Gate (human manual correction verified fields) and finishes audit
    drain = client.post("/api/v1/worker/drain", headers=reviewer_headers)
    assert drain.status_code == 200
    assert drain.json()["processed_count"] == 1
    assert drain.json()["results"][0]["passed_quality_gate"] is True
    assert drain.json()["results"][0]["status"] == "compliant"


def test_validation_cap_violation_missing_receipt_and_duplicate_escalation(
    client: TestClient,
    admin_headers: dict[str, str],
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    _seed_lodging_policy_and_rule(client, admin_headers)

    # 1) Missing receipt warning -> needs_information
    missing_receipt = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Boutique Inn",
            "invoice_number": "BI-01",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "80.00",
            "tax_amount": "8.00",
            "total_amount": "88.00",
            "category": "lodging",
            "enqueue_processing": False,
        },
    ).json()
    res_mr = client.post(f"/api/v1/claims/{missing_receipt['id']}/process", headers=employee_headers)
    assert res_mr.status_code == 200
    assert res_mr.json()["status"] == "needs_information"

    # 2) Exceeds verified cap (450 > 300) + math mismatch -> non_compliant
    over_cap = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Luxury Suites",
            "invoice_number": "LS-900",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "400.00",
            "tax_amount": "20.00",
            "total_amount": "450.00",
            "category": "lodging",
            "enqueue_processing": False,
        },
    ).json()
    res_oc = client.post(f"/api/v1/claims/{over_cap['id']}/process", headers=employee_headers)
    assert res_oc.status_code == 200
    assert res_oc.json()["status"] == "non_compliant"
    oc_codes = {
        f["rule_code"]
        for f in client.get(
            f"/api/v1/claims/{over_cap['id']}/findings", headers=reviewer_headers
        ).json()
    }
    assert {"LODGING_MAX_300", "TOTAL_RECALCULATION_MISMATCH"}.issubset(oc_codes)

    # 3) Exact duplicate of Luxury Suites LS-900 -> escalated (CRITICAL)
    dup_claim = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Luxury Suites",
            "invoice_number": "LS-900",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "400.00",
            "tax_amount": "50.00",
            "total_amount": "450.00",
            "category": "lodging",
            "enqueue_processing": False,
        },
    ).json()
    res_dup = client.post(f"/api/v1/claims/{dup_claim['id']}/process", headers=employee_headers)
    assert res_dup.status_code == 200
    assert res_dup.json()["status"] == "escalated"
    assert res_dup.json()["risk_level"] == "critical"

    # 4) Fuzzy duplicate of Boutique Inn (slightly misspelled vendor + nearby date) -> fuzzy warning
    fuzzy_claim = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Boutique Inns",
            "invoice_number": "BI-02",
            "invoice_date": "2026-12-02",
            "currency": "USD",
            "subtotal": "80.00",
            "tax_amount": "8.00",
            "total_amount": "88.00",
            "category": "lodging",
            "enqueue_processing": False,
        },
    ).json()
    assert client.post(
        f"/api/v1/claims/{fuzzy_claim['id']}/documents",
        headers=employee_headers,
        files={"file": ("bi.txt", b"Vendor: Boutique Inns\nTotal: 88.00\n", "text/plain")},
    ).status_code == 201
    res_fuzzy = client.post(f"/api/v1/claims/{fuzzy_claim['id']}/process", headers=employee_headers)
    assert res_fuzzy.status_code == 200
    assert res_fuzzy.json()["status"] == "needs_information"
    fuzzy_codes = {
        f["rule_code"]
        for f in client.get(
            f"/api/v1/claims/{fuzzy_claim['id']}/findings", headers=reviewer_headers
        ).json()
    }
    assert "FUZZY_DUPLICATE_CANDIDATE" in fuzzy_codes
