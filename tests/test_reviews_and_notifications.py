"""Tests for human-in-the-loop review queue, decisions, manual corrections, and notifications."""

from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.db.models import Claim
from backend.app.schemas.common import ActorType, ClaimStatus, RiskLevel
from backend.app.services.claim_service import ClaimService


def _create_claim(client: TestClient, headers: dict[str, str]) -> str:
    resp = client.post(
        "/api/v1/claims",
        headers=headers,
        json={
            "vendor_name": "Delta Air",
            "invoice_number": "DA-500",
            "invoice_date": "2026-12-02",
            "currency": "USD",
            "subtotal": "500.00",
            "tax_amount": "50.00",
            "total_amount": "550.00",
            "category": "airfare",
            "enqueue_processing": False,
        },
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_manual_correction_and_requeue(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    claim_id = _create_claim(client, employee_headers)

    # Simulate Extraction Quality Gate routing the claim to NEEDS_MANUAL_CORRECTION
    with app.state.session_factory() as db:
        claim = db.get(Claim, UUID(claim_id))
        assert claim is not None
        ClaimService.update_status(
            db,
            claim=claim,
            new_status=ClaimStatus.NEEDS_MANUAL_CORRECTION,
            actor_type=ActorType.WORKER,
            reason="Missing legible invoice date",
        )

    # Employee cannot view Finance Review Queue
    assert client.get("/api/v1/reviews/queue", headers=employee_headers).status_code == 403

    # Reviewer sees it in queue
    queue_resp = client.get("/api/v1/reviews/queue", headers=reviewer_headers)
    assert queue_resp.status_code == 200
    assert queue_resp.json()["total"] == 1

    # Employee submits manual correction and requeues processing
    corr = client.post(
        f"/api/v1/reviews/claims/{claim_id}/manual-correction",
        headers=employee_headers,
        json={
            "invoice_number": "DA-500-FIXED",
            "total_amount": "540.00",
            "notes": "Corrected invoice number and total",
            "requeue_processing": True,
        },
    )
    assert corr.status_code == 200, corr.text
    assert corr.json()["action"] == "manual_correction"
    assert corr.json()["new_status"] == "submitted"
    assert app.state.queue.queue_depth(app.state.settings.claim_processing_queue) == 1


def test_reviewer_decision_updates_status_emits_notification_and_blocks_terminal_redecide(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    employee2_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    claim_id = _create_claim(client, employee_headers)

    with app.state.session_factory() as db:
        claim = db.get(Claim, UUID(claim_id))
        assert claim is not None
        ClaimService.update_status(
            db,
            claim=claim,
            new_status=ClaimStatus.NON_COMPLIANT,
            risk_level=RiskLevel.MEDIUM,
            actor_type=ActorType.AGENT,
            reason="Exceeds standard airfare guidance",
        )

    # Employee cannot approve own claim
    assert (
        client.post(
            f"/api/v1/reviews/claims/{claim_id}/decision",
            headers=employee_headers,
            json={"action": "approve", "notes": "Self-approve attempt"},
        ).status_code
        == 403
    )

    # Reviewer approves with justification
    approve_resp = client.post(
        f"/api/v1/reviews/claims/{claim_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "notes": "Approved with VP travel exception"},
    )
    assert approve_resp.status_code == 200, approve_resp.text
    assert approve_resp.json()["new_status"] == "approved"

    # Second decision on terminal APPROVED claim is rejected with 409
    redecide = client.post(
        f"/api/v1/reviews/claims/{claim_id}/decision",
        headers=reviewer_headers,
        json={"action": "reject", "notes": "Too late"},
    )
    assert redecide.status_code == 409

    # Submitter received notification and can mark it read; other employee cannot
    notifs = client.get("/api/v1/notifications?unread_only=true", headers=employee_headers)
    assert notifs.status_code == 200
    items = notifs.json()
    assert len(items) == 1
    notif_id = items[0]["id"]
    assert "approved" in items[0]["message"]

    assert (
        client.post(f"/api/v1/notifications/{notif_id}/read", headers=employee2_headers).status_code
        == 403
    )
    mark_read = client.post(f"/api/v1/notifications/{notif_id}/read", headers=employee_headers)
    assert mark_read.status_code == 200
    assert mark_read.json()["is_read"] is True
