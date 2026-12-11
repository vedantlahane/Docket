"""Comprehensive tests for B4 human-in-the-loop decisions, batch approve, clarifications, and inbox."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import func, select

from backend.app.db.models import AuditEvent, Clarification, Notification

_CONTRACTS_PATH = Path(__file__).resolve().parent.parent / "contracts" / "frontend-schemas.json"


def _contracts() -> dict[str, Any]:
    return dict(json.loads(_CONTRACTS_PATH.read_text(encoding="utf-8")))


def _create_processed_claim(
    client: TestClient,
    employee_headers: dict[str, str],
    *,
    vendor: str = "Hilton Midtown",
    inv_num: str = "HM-100",
    subtotal: str = "100.00",
    tax: str = "10.00",
    total: str = "110.00",
    currency: str = "USD",
    category: str = "lodging",
) -> str:
    resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": vendor,
            "invoice_number": inv_num,
            "invoice_date": "2026-12-01",
            "currency": currency,
            "subtotal": subtotal,
            "tax_amount": tax,
            "total_amount": total,
            "category": category,
            "enqueue_processing": False,
        },
    )
    assert resp.status_code == 201, resp.text
    claim_id = resp.json()["id"]
    proc = client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers)
    assert proc.status_code == 200, proc.text
    return str(claim_id)


def test_decision_idempotency_reason_rules_state_machine_and_escalation_rbac(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    # 1) Decision on SUBMITTED claim before workflow runs returns 409
    submitted = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Pending Cafe",
            "invoice_number": "PC-1",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "20.00",
            "tax_amount": "2.00",
            "total_amount": "22.00",
            "category": "meals",
            "enqueue_processing": False,
        },
    ).json()
    early = client.post(
        f"/api/v1/reviews/claims/{submitted['id']}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "notes": "Early approve"},
    )
    assert early.status_code == 409

    # 2) Unflagged COMPLIANT claim can be approved WITHOUT notes, and is idempotent on client_request_id
    compliant_id = _create_processed_claim(
        client, employee_headers, vendor="Clean Bistro", inv_num="CB-1", category="meals"
    )
    dec1 = client.post(
        f"/api/v1/reviews/claims/{compliant_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "client_request_id": "req-clean-approve-1"},
    )
    assert dec1.status_code == 200, dec1.text
    body1 = dec1.json()
    assert body1["new_status"] == "approved"
    assert body1["reviewer_name"] is not None

    # Exact replay with same client_request_id returns same decision cleanly (no 409, no duplicate notification)
    dec_replay = client.post(
        f"/api/v1/reviews/claims/{compliant_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "client_request_id": "req-clean-approve-1"},
    )
    assert dec_replay.status_code == 200
    assert dec_replay.json()["id"] == body1["id"]

    # Conflicting payload on same client_request_id returns 409
    dec_conflict = client.post(
        f"/api/v1/reviews/claims/{compliant_id}/decision",
        headers=reviewer_headers,
        json={"action": "reject", "notes": "Changed mind", "client_request_id": "req-clean-approve-1"},
    )
    assert dec_conflict.status_code == 409

    with app.state.session_factory() as db:
        notif_cnt = int(
            db.scalar(select(func.count(Notification.id)).where(Notification.claim_id == UUID(compliant_id)))
            or 0
        )
        assert notif_cnt == 1

    # 3) Flagged NON_COMPLIANT claim REQUIRES a non-empty reason (422 if missing)
    flagged_id = _create_processed_claim(
        client,
        employee_headers,
        vendor="Flagged Inn",
        inv_num="FI-1",
        subtotal="100.00",
        tax="10.00",
        total="140.00",  # math mismatch -> non_compliant
    )
    no_reason_approve = client.post(
        f"/api/v1/reviews/claims/{flagged_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve"},
    )
    assert no_reason_approve.status_code == 422

    no_reason_reject = client.post(
        f"/api/v1/reviews/claims/{flagged_id}/decision",
        headers=reviewer_headers,
        json={"action": "reject", "notes": "   "},
    )
    assert no_reason_reject.status_code == 422

    # Reviewer escalates flagged claim -> requires ADMIN to approve second-level escalation
    esc_resp = client.post(
        f"/api/v1/reviews/claims/{flagged_id}/decision",
        headers=reviewer_headers,
        json={"action": "escalate", "notes": "Math mismatch on executive receipt; escalate to Admin"},
    )
    assert esc_resp.status_code == 200
    assert esc_resp.json()["new_status"] == "escalated"

    rev_approve_esc = client.post(
        f"/api/v1/reviews/claims/{flagged_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "notes": "Trying self-override"},
    )
    assert rev_approve_esc.status_code == 403

    adm_approve_esc = client.post(
        f"/api/v1/reviews/claims/{flagged_id}/decision",
        headers=admin_headers,
        json={"action": "approve", "notes": "Admin exception granted after manual folio check"},
    )
    assert adm_approve_esc.status_code == 200
    assert adm_approve_esc.json()["new_status"] == "approved"

    # 4) NEEDS_MANUAL_CORRECTION claim cannot be approved directly (409)
    needs_corr = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={"currency": "USD", "total_amount": "0.00", "category": "meals", "enqueue_processing": False},
    ).json()
    assert (
        client.post(f"/api/v1/claims/{needs_corr['id']}/process", headers=employee_headers).status_code == 200
    )
    bad_corr_approve = client.post(
        f"/api/v1/reviews/claims/{needs_corr['id']}/decision",
        headers=admin_headers,
        json={"action": "approve", "notes": "Attempt before correction"},
    )
    assert bad_corr_approve.status_code == 409


def test_batch_approve_atomic_fast_lane_and_zod_contract(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    contracts = _contracts()
    schemas = contracts["schemas"]
    gap_ep = contracts["gapEndpoints"]["POST /api/v1/reviews/batch-approve"]

    c1 = _create_processed_claim(client, employee_headers, vendor="Batch Cafe 1", inv_num="BC-1")
    c2 = _create_processed_claim(
        client,
        employee_headers,
        vendor="Batch Cafe 2",
        inv_num="BC-2",
        subtotal="50.00",
        tax="5.00",
        total="55.00",
    )
    c_bad = _create_processed_claim(
        client,
        employee_headers,
        vendor="Bad Math Cafe",
        inv_num="BM-1",
        subtotal="100.00",
        tax="5.00",
        total="150.00",  # non_compliant
    )

    # RBAC check
    assert (
        client.post(
            "/api/v1/reviews/batch-approve",
            headers=employee_headers,
            json={"claimIds": [c1]},
        ).status_code
        == 403
    )

    # Mixed compliant + non-compliant batch MUST fail atomically (c1 remains compliant!)
    partial_fail = client.post(
        "/api/v1/reviews/batch-approve",
        headers=reviewer_headers,
        json={"claimIds": [c1, c_bad], "notes": "Should roll back"},
    )
    assert partial_fail.status_code == 409
    assert client.get(f"/api/v1/claims/{c1}", headers=reviewer_headers).json()["status"] == "compliant"

    # Valid compliant batch succeeds atomically & matches BACKEND_GAPS contract
    req_body = {"claimIds": [c1, c2], "notes": "Fast-lane compliant approval"}
    Draft202012Validator(gap_ep["requestSchema"]).validate(req_body)

    resp = client.post(
        "/api/v1/reviews/batch-approve",
        headers={**reviewer_headers, "Idempotency-Key": "batch-key-1"},
        json=req_body,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert set(data["approvedIds"]) == {c1, c2}
    assert data["currency"] == "USD"
    assert data["totalAmount"] == 165.0
    assert len(data["decisions"]) == 2
    assert all(d["reviewerName"] for d in data["decisions"])

    Draft202012Validator(schemas["BatchApproveOutSchema"]).validate(data)
    Draft202012Validator(gap_ep["responseSchema"]).validate(data)

    # Idempotency replay returns exact identical payload
    replay = client.post(
        "/api/v1/reviews/batch-approve",
        headers={**reviewer_headers, "Idempotency-Key": "batch-key-1"},
        json=req_body,
    )
    assert replay.status_code == 200
    assert replay.json() == data

    # Verify audit hash chain stays intact after batch approval
    verify = client.get("/api/v1/audit/verify", headers=reviewer_headers).json()
    assert verify["intact"] is True


def test_clarification_roundtrip_with_attachment_and_inbox_notifications(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    employee2_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    contracts = _contracts()
    schemas = contracts["schemas"]
    gap_ep = contracts["gapEndpoints"]["POST /api/v1/claims/{claim_id}/clarification-reply"]

    claim_id = _create_processed_claim(
        client,
        employee_headers,
        vendor="Client Dinner Place",
        inv_num="CDP-9",
        subtotal="60.00",
        tax="6.00",
        total="66.00",
        category="meals",
    )
    other_claim_id = _create_processed_claim(client, employee2_headers, vendor="Other", inv_num="OTH-1")
    other_doc = client.post(
        f"/api/v1/claims/{other_claim_id}/documents",
        headers=employee2_headers,
        files={"file": ("other.pdf", b"%PDF-1.4\nother", "application/pdf")},
    ).json()

    # Reply before CLARIFICATION_REQUESTED -> 409
    assert (
        client.post(
            f"/api/v1/claims/{claim_id}/clarification-reply",
            headers=employee_headers,
            json={"message": "Too early", "documentIds": []},
        ).status_code
        == 409
    )

    # Reviewer requests clarification
    req_clar = client.post(
        f"/api/v1/reviews/claims/{claim_id}/decision",
        headers=reviewer_headers,
        json={"action": "request_clarification", "notes": "Please list client attendees and agenda."},
    )
    assert req_clar.status_code == 200
    assert req_clar.json()["new_status"] == "clarification_requested"

    # Double clarification request returns 409
    assert (
        client.post(
            f"/api/v1/reviews/claims/{claim_id}/decision",
            headers=reviewer_headers,
            json={"action": "request_clarification", "notes": "Second question"},
        ).status_code
        == 409
    )

    # Submitter sees notification with claim_number & question
    emp_notifs = client.get("/api/v1/notifications?unread_only=true", headers=employee_headers).json()
    assert len(emp_notifs) == 1
    assert emp_notifs[0]["question"] == "Please list client attendees and agenda."
    assert emp_notifs[0]["claim_number"].startswith("CLM-")

    # Upload supporting receipt/agenda for this claim
    up_doc = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("attendees.pdf", b"%PDF-1.4\nAttendee list", "application/pdf")},
        data={"document_type": "supporting"},
    ).json()

    # Other employee blocked from replying
    assert (
        client.post(
            f"/api/v1/claims/{claim_id}/clarification-reply",
            headers=employee2_headers,
            json={"message": "Hijack attempt", "documentIds": []},
        ).status_code
        == 403
    )

    # Attaching another claim's document ID blocked
    assert (
        client.post(
            f"/api/v1/claims/{claim_id}/clarification-reply",
            headers=employee_headers,
            json={"message": "Using wrong doc", "documentIds": [other_doc["id"]]},
        ).status_code
        == 403
    )

    # Valid reply with supporting document ID -> returns ClaimDetailSchema & queues for review
    reply_payload = {
        "message": "Hosted 4 Acme Corp executives; agenda PDF attached.",
        "documentIds": [up_doc["id"]],
    }
    Draft202012Validator(gap_ep["requestSchema"]).validate(reply_payload)

    reply_resp = client.post(
        f"/api/v1/claims/{claim_id}/clarification-reply",
        headers=employee_headers,
        json=reply_payload,
    )
    assert reply_resp.status_code == 200, reply_resp.text
    detail = reply_resp.json()
    assert detail["status"] == "needs_information"
    assert detail["verdict"] == "Clarification received"
    assert len(detail["documents"]) == 1
    Draft202012Validator(schemas["ClaimDetailSchema"]).validate(detail)
    Draft202012Validator(gap_ep["responseSchema"]).validate(detail)

    # Submitter notification marked read; reviewer notified; Clarification marked answered; claim back in queue
    assert client.get("/api/v1/notifications?unread_only=true", headers=employee_headers).json() == []
    rev_notifs = client.get("/api/v1/notifications?unread_only=true", headers=reviewer_headers).json()
    assert len(rev_notifs) == 1
    assert rev_notifs[0]["event_type"] == "claim.clarification_replied"

    queue_items = client.get("/api/v1/reviews/queue", headers=reviewer_headers).json()["items"]
    assert any(item["id"] == claim_id and item["status"] == "needs_information" for item in queue_items)

    with app.state.session_factory() as db:
        clar = db.scalar(select(Clarification).where(Clarification.claim_id == UUID(claim_id)))
        assert clar is not None
        assert clar.status == "answered"
        assert clar.answer == reply_payload["message"]
        ev = db.scalar(
            select(AuditEvent).where(
                AuditEvent.claim_id == UUID(claim_id),
                AuditEvent.event_type == "claim.clarification_replied",
            )
        )
        assert ev is not None

    # Reviewer finishes review by approving after clarification
    final_dec = client.post(
        f"/api/v1/reviews/claims/{claim_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "notes": "Verified attendee agenda"},
    )
    assert final_dec.status_code == 200
    assert final_dec.json()["new_status"] == "approved"

    # Verify audit hash chain remains intact
    verify = client.get("/api/v1/audit/verify", headers=reviewer_headers).json()
    assert verify["intact"] is True
