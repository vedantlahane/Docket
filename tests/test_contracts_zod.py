"""Contract tests validating real FastAPI responses against frontend Zod JSON schemas."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

_CONTRACTS_PATH = Path(__file__).resolve().parent.parent / "contracts" / "frontend-schemas.json"


def _load_contracts() -> dict[str, Any]:
    return dict(json.loads(_CONTRACTS_PATH.read_text(encoding="utf-8")))


def _validate_zod(schema: dict[str, Any], instance: Any) -> None:
    Draft202012Validator(schema).validate(instance)


def test_real_backend_responses_match_frontend_zod_contracts(
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    contracts = _load_contracts()
    schemas = contracts["schemas"]
    gap_endpoints = contracts["gapEndpoints"]

    # 1. Auth login + /auth/me (mapped cleanly as realAuthAdapter does)
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "StrongPass123!"},
    )
    assert login_resp.status_code == 200
    raw_token = login_resp.json()
    mapped_token = {
        "accessToken": raw_token["access_token"],
        "tokenType": raw_token["token_type"],
        "expiresInSeconds": raw_token["expires_in_seconds"],
        "user": {
            "id": raw_token["user"]["id"],
            "email": raw_token["user"]["email"],
            "fullName": raw_token["user"]["full_name"],
            "role": raw_token["user"]["role"],
            "isActive": raw_token["user"]["is_active"],
            "createdAt": raw_token["user"]["created_at"],
        },
    }
    _validate_zod(schemas["TokenOutSchema"], mapped_token)
    _validate_zod(schemas["UserOutSchema"], mapped_token["user"])

    # 2. Submit claim + upload document + list claims -> ClaimDetailSchema & ClaimListSchema
    claim_resp = client.post(
        "/api/v1/claims",
        headers={**employee_headers, "Idempotency-Key": "contract-claim-1"},
        json={
            "vendor_name": "Contract Cafe",
            "invoice_number": "CC-100",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "40.00",
            "tax_amount": "5.00",
            "total_amount": "45.00",
            "category": "meals",
            "description": "Team lunch",
        },
    )
    assert claim_resp.status_code == 201
    c = claim_resp.json()
    mapped_claim = {
        "id": c["id"],
        "claimNumber": c["claim_number"],
        "submitterId": c["submitter_id"],
        "submitterName": c["submitter_id"][:8],
        "status": c["status"],
        "riskLevel": c["risk_level"],
        "vendorName": c["vendor_name"],
        "invoiceNumber": c["invoice_number"],
        "invoiceDate": c["invoice_date"],
        "currency": c["currency"],
        "totalAmount": float(c["total_amount"]),
        "category": c["category"],
        "aiSummary": None,
        "aiConfidence": None,
        "recommendedAction": None,
        "verdict": None,
        "createdAt": c["created_at"],
        "updatedAt": c["updated_at"],
        "idempotencyKey": c["idempotency_key"],
        "subtotal": float(c["subtotal"]),
        "taxAmount": float(c["tax_amount"]),
        "description": c["description"],
        "department": None,
        "fingerprint": c["fingerprint"],
        "passedQualityGate": c["status"] != "needs_manual_correction",
        "missingFields": [],
        "ocrConfidence": None,
        "clarificationQuestion": None,
        "lineItems": [],
        "documents": [],
        "extractedFields": [],
    }
    _validate_zod(schemas["ClaimDetailSchema"], mapped_claim)

    list_resp = client.get("/api/v1/claims", headers=employee_headers)
    assert list_resp.status_code == 200
    cl = list_resp.json()
    mapped_list = {
        "items": [
            {
                "id": it["id"],
                "claimNumber": it["claim_number"],
                "submitterId": it["submitter_id"],
                "submitterName": it["submitter_id"][:8],
                "status": it["status"],
                "riskLevel": it["risk_level"],
                "vendorName": it["vendor_name"],
                "invoiceNumber": it["invoice_number"],
                "invoiceDate": it["invoice_date"],
                "currency": it["currency"],
                "totalAmount": float(it["total_amount"]),
                "category": it["category"],
                "aiSummary": None,
                "aiConfidence": None,
                "recommendedAction": None,
                "verdict": None,
                "createdAt": it["created_at"],
                "updatedAt": it["updated_at"],
            }
            for it in cl["items"]
        ],
        "total": cl["total"],
        "limit": cl["limit"],
        "offset": cl["offset"],
        "nextCursor": cl.get("next_cursor"),
    }
    _validate_zod(schemas["ClaimListSchema"], mapped_list)

    # 3. Direct BACKEND_GAPS.md camelCase endpoint: GET /api/v1/audit/verify
    verify_resp = client.get("/api/v1/audit/verify", headers=reviewer_headers)
    assert verify_resp.status_code == 200
    verify_json = verify_resp.json()
    _validate_zod(schemas["AuditChainVerifySchema"], verify_json)
    _validate_zod(gap_endpoints["GET /api/v1/audit/verify"]["responseSchema"], verify_json)

    # 4. Audit events -> AuditEventSchema
    events_resp = client.get("/api/v1/audit/events?limit=10", headers=reviewer_headers)
    assert events_resp.status_code == 200
    for ev in events_resp.json():
        mapped_ev = {
            "id": ev["id"],
            "claimId": ev["claim_id"],
            "claimNumber": ev["claim_number"],
            "actorId": ev["actor_id"],
            "actorName": ev["actor_name"],
            "actorType": ev["actor_type"],
            "eventType": ev["event_type"],
            "payload": ev["payload"],
            "hash": ev["hash"],
            "prevHash": ev["prev_hash"],
            "createdAt": ev["created_at"],
        }
        _validate_zod(schemas["AuditEventSchema"], mapped_ev)

    # 5. Policy & Rule -> PolicyDocSchema & RuleSchema
    pol_resp = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        data={
            "title": "Contract Policy",
            "category": "meals",
            "version": "1.0",
            "effective_date": "2026-01-01",
        },
        files={"file": ("pol.txt", b"Meals limit 75 USD per day.", "text/plain")},
    )
    assert pol_resp.status_code == 201
    pol = pol_resp.json()
    _validate_zod(
        schemas["PolicyDocSchema"],
        {
            "id": pol["id"],
            "title": pol["title"],
            "category": pol["category"],
            "version": pol["version"],
            "effectiveDate": pol["effective_date"],
            "isActive": pol["is_active"],
            "status": pol["status"],
            "storageKey": pol["storage_key"],
            "filename": pol["filename"],
            "sha256Checksum": pol["sha256_checksum"],
            "uploadedBy": pol["uploaded_by"],
            "createdAt": pol["created_at"],
        },
    )

    rule_resp = client.post(
        "/api/v1/rules",
        headers=admin_headers,
        json={
            "policy_id": pol["id"],
            "rule_code": "CONTRACT_MEAL_01",
            "name": "Contract Meal Limit",
            "category": "meals",
            "max_amount": "75.00",
            "currency": "USD",
            "requires_receipt_over": "15.00",
            "approval_role_required": "reviewer",
            "effective_date": "2026-01-01",
        },
    )
    assert rule_resp.status_code == 201
    r = rule_resp.json()
    _validate_zod(
        schemas["RuleSchema"],
        {
            "id": r["id"],
            "policyId": r["policy_id"],
            "ruleCode": r["rule_code"],
            "name": r["name"],
            "category": r["category"],
            "maxAmount": float(r["max_amount"]) if r["max_amount"] is not None else None,
            "currency": r["currency"],
            "requiresReceiptOver": (
                float(r["requires_receipt_over"]) if r["requires_receipt_over"] is not None else None
            ),
            "approvalRoleRequired": r["approval_role_required"],
            "effectiveDate": r["effective_date"],
            "isVerified": r["is_verified"],
            "isActive": r["is_active"],
            "conditionsJson": r["conditions_json"],
            "createdAt": r["created_at"],
        },
    )

    # 6. Direct B2 BACKEND_GAPS.md endpoints: /process -> /trace, /stream SSE, and /resume
    proc = client.post(f"/api/v1/claims/{c['id']}/process", headers=employee_headers)
    assert proc.status_code == 200

    trace_resp = client.get(f"/api/v1/claims/{c['id']}/trace", headers=reviewer_headers)
    assert trace_resp.status_code == 200
    trace_json = trace_resp.json()
    _validate_zod(schemas["ClaimTraceSchema"], trace_json)
    _validate_zod(gap_endpoints["GET /api/v1/claims/{claim_id}/trace"]["responseSchema"], trace_json)

    stream_resp = client.get(f"/api/v1/claims/{c['id']}/stream", headers=employee_headers)
    assert stream_resp.status_code == 200
    sse_events = [
        json.loads(line.split(":", 1)[1].strip())
        for line in stream_resp.text.splitlines()
        if line.startswith("data:")
    ]
    assert len(sse_events) >= 1
    for sse_payload in sse_events:
        _validate_zod(schemas["ProcessingStatusEventSchema"], sse_payload)
        _validate_zod(gap_endpoints["GET /api/v1/claims/{claim_id}/stream"]["responseSchema"], sse_payload)

    # Incomplete claim pauses at quality gate, allowing submitter to call /resume
    inc_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={"currency": "USD", "total_amount": "0.00", "category": "meals", "enqueue_processing": False},
    )
    assert inc_resp.status_code == 201
    inc_id = inc_resp.json()["id"]
    assert client.post(f"/api/v1/claims/{inc_id}/process", headers=employee_headers).status_code == 200

    resume_req = {
        "vendorName": "Contract Cafe Updated",
        "invoiceNumber": "CC-100-REV",
        "invoiceDate": "2026-12-01",
        "totalAmount": 45.0,
        "notes": "Updated receipt metadata",
        "requeueProcessing": True,
    }
    _validate_zod(gap_endpoints["POST /api/v1/claims/{claim_id}/resume"]["requestSchema"], resume_req)
    resume_resp = client.post(
        f"/api/v1/claims/{inc_id}/resume",
        headers=employee_headers,
        json=resume_req,
    )
    assert resume_resp.status_code == 200, resume_resp.text
    resume_json = resume_resp.json()
    _validate_zod(schemas["ClaimDetailSchema"], resume_json)
    _validate_zod(gap_endpoints["POST /api/v1/claims/{claim_id}/resume"]["responseSchema"], resume_json)

    # 7. B4 HITL contracts: NotificationSchema, ReviewDecisionOutSchema, clarification-reply, and batch-approve
    clar_dec = client.post(
        f"/api/v1/reviews/claims/{inc_id}/decision",
        headers=reviewer_headers,
        json={"action": "request_clarification", "notes": "Confirm attendee list"},
    )
    assert clar_dec.status_code == 200
    dec_json = clar_dec.json()
    _validate_zod(
        schemas["ReviewDecisionOutSchema"],
        {
            "id": dec_json["id"],
            "claimId": dec_json["claim_id"],
            "reviewerId": dec_json["reviewer_id"],
            "reviewerName": dec_json["reviewer_name"],
            "action": dec_json["action"],
            "previousStatus": dec_json["previous_status"],
            "newStatus": dec_json["new_status"],
            "notes": dec_json["notes"],
            "correctedFields": dec_json["corrected_fields"],
            "createdAt": dec_json["created_at"],
        },
    )

    notif_items = client.get("/api/v1/notifications", headers=employee_headers).json()
    assert notif_items
    for note in notif_items:
        _validate_zod(
            schemas["NotificationSchema"],
            {
                "id": note["id"],
                "recipientId": note["recipient_id"],
                "claimId": note["claim_id"],
                "claimNumber": note["claim_number"],
                "eventType": note["event_type"],
                "message": note["message"],
                "question": note["question"],
                "isRead": note["is_read"],
                "createdAt": note["created_at"],
            },
        )

    clar_reply_req = {"message": "Attendees: 2 engineering leads.", "documentIds": []}
    _validate_zod(
        gap_endpoints["POST /api/v1/claims/{claim_id}/clarification-reply"]["requestSchema"],
        clar_reply_req,
    )
    clar_reply_resp = client.post(
        f"/api/v1/claims/{inc_id}/clarification-reply",
        headers=employee_headers,
        json=clar_reply_req,
    )
    assert clar_reply_resp.status_code == 200
    _validate_zod(schemas["ClaimDetailSchema"], clar_reply_resp.json())
    _validate_zod(
        gap_endpoints["POST /api/v1/claims/{claim_id}/clarification-reply"]["responseSchema"],
        clar_reply_resp.json(),
    )

    batch_req = {"claimIds": [c["id"]], "notes": "Fast lane compliant contract check"}
    _validate_zod(gap_endpoints["POST /api/v1/reviews/batch-approve"]["requestSchema"], batch_req)
    batch_resp = client.post("/api/v1/reviews/batch-approve", headers=reviewer_headers, json=batch_req)
    assert batch_resp.status_code == 200
    _validate_zod(schemas["BatchApproveOutSchema"], batch_resp.json())
    _validate_zod(
        gap_endpoints["POST /api/v1/reviews/batch-approve"]["responseSchema"],
        batch_resp.json(),
    )

    # 8. B5 Ask-Why claim chat contracts (with real ingested policy citation)
    assert client.post(f"/api/v1/policies/{pol['id']}/ingest", headers=admin_headers).status_code == 200
    ask_req = {"question": "What is the meal limit in this policy?"}
    _validate_zod(schemas["AskWhyInSchema"], ask_req)
    _validate_zod(gap_endpoints["POST /api/v1/claims/{claim_id}/chat"]["requestSchema"], ask_req)
    ask_resp = client.post(f"/api/v1/claims/{c['id']}/chat", headers=employee_headers, json=ask_req)
    assert ask_resp.status_code == 200, ask_resp.text
    ask_json = ask_resp.json()
    _validate_zod(schemas["AskWhyResponseSchema"], ask_json)
    _validate_zod(schemas["ChatMessageSchema"], ask_json["message"])
    _validate_zod(gap_endpoints["POST /api/v1/claims/{claim_id}/chat"]["responseSchema"], ask_json)

    chat_hist_resp = client.get(f"/api/v1/claims/{c['id']}/chat", headers=employee_headers)
    assert chat_hist_resp.status_code == 200
    _validate_zod(
        gap_endpoints["GET /api/v1/claims/{claim_id}/chat"]["responseSchema"],
        chat_hist_resp.json(),
    )

    # 9. B6 Ops & Insights contracts
    sim_req = {"enabled": False, "agent": "policy_rag", "mode": "transient"}
    _validate_zod(gap_endpoints["PUT /api/v1/ops/failure-simulation"]["requestSchema"], sim_req)
    sim_resp = client.put("/api/v1/ops/failure-simulation", headers=admin_headers, json=sim_req)
    assert sim_resp.status_code == 200
    _validate_zod(schemas["FailureSimulationConfigSchema"], sim_resp.json())
    _validate_zod(gap_endpoints["PUT /api/v1/ops/failure-simulation"]["responseSchema"], sim_resp.json())

    assert client.post("/api/v1/worker/drain", headers=admin_headers).status_code == 200
    jobs_resp = client.get("/api/v1/ops/jobs", headers=admin_headers)
    assert jobs_resp.status_code == 200
    _validate_zod(gap_endpoints["GET /api/v1/ops/jobs"]["responseSchema"], jobs_resp.json())
    for item in jobs_resp.json()["items"]:
        _validate_zod(schemas["JobSchema"], item)

    eval_req = {"datasetName": "docket_synthetic_v1_ci"}
    _validate_zod(gap_endpoints["POST /api/v1/insights/evaluations/run"]["requestSchema"], eval_req)
    eval_resp = client.post("/api/v1/insights/evaluations/run", headers=admin_headers, json=eval_req)
    assert eval_resp.status_code == 200
    _validate_zod(schemas["EvalResultSchema"], eval_resp.json())
    _validate_zod(gap_endpoints["POST /api/v1/insights/evaluations/run"]["responseSchema"], eval_resp.json())

    ins_resp = client.get("/api/v1/insights", headers=reviewer_headers)
    assert ins_resp.status_code == 200
    _validate_zod(schemas["InsightsSnapshotSchema"], ins_resp.json())
    _validate_zod(gap_endpoints["GET /api/v1/insights"]["responseSchema"], ins_resp.json())


def test_seed_demo_script_is_idempotent_and_intact(tmp_path: Path) -> None:
    from backend.app.core.config import Settings
    from scripts.seed_demo import seed_demo_data

    cfg = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'seed.db').as_posix()}",
        local_storage_dir=tmp_path / "s3",
        faiss_index_path=tmp_path / "faiss" / "policies.index",
    )
    first = seed_demo_data(cfg)
    assert first == {"fx_rates": 4, "users": 3, "policies": 1, "rules": 2, "claims": 2}

    second = seed_demo_data(cfg)
    assert second == {"fx_rates": 0, "users": 0, "policies": 0, "rules": 0, "claims": 0}
