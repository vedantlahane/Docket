"""Tests for claim creation, idempotency keys, RBAC scoping, and document storage."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _sample_claim_payload() -> dict[str, object]:
    return {
        "vendor_name": "Acme Travel Hotel",
        "invoice_number": "INV-2026-0091",
        "invoice_date": "2026-12-01",
        "currency": "USD",
        "subtotal": "200.00",
        "tax_amount": "20.00",
        "total_amount": "220.00",
        "category": "lodging",
        "description": "Two nights stay for client workshop",
        "line_items": [
            {
                "description": "Standard Room x2",
                "quantity": "2",
                "unit_price": "100.00",
                "amount": "200.00",
                "category": "lodging",
            }
        ],
    }


def test_claim_submission_idempotency_and_queue(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    employee2_headers: dict[str, str],
) -> None:
    payload = _sample_claim_payload()
    first = client.post(
        "/api/v1/claims",
        headers={**employee_headers, "Idempotency-Key": "idem-123"},
        json=payload,
    )
    assert first.status_code == 201, first.text
    claim_data = first.json()
    assert claim_data["status"] == "submitted"
    assert claim_data["fingerprint"] is not None
    assert len(claim_data["line_items"]) == 1

    queue_name = app.state.settings.claim_processing_queue
    assert app.state.queue.queue_depth(queue_name) == 1

    # Replaying identical idempotency key returns 200 and does NOT enqueue duplicate job
    replay = client.post(
        "/api/v1/claims",
        headers={**employee_headers, "Idempotency-Key": "idem-123"},
        json=payload,
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == claim_data["id"]
    assert app.state.queue.queue_depth(queue_name) == 1

    # Different submitter using same idempotency key gets a distinct claim
    other = client.post(
        "/api/v1/claims",
        headers={**employee2_headers, "Idempotency-Key": "idem-123"},
        json=payload,
    )
    assert other.status_code == 201
    assert other.json()["id"] != claim_data["id"]
    assert app.state.queue.queue_depth(queue_name) == 2


def test_claim_rbac_and_document_upload_download(
    client: TestClient,
    employee_headers: dict[str, str],
    employee2_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    created = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json=_sample_claim_payload(),
    )
    assert created.status_code == 201
    claim_id = created.json()["id"]

    # Employee 2 cannot inspect Employee 1's claim
    assert client.get(f"/api/v1/claims/{claim_id}", headers=employee2_headers).status_code == 403

    # Reviewer can inspect all claims
    rev_list = client.get("/api/v1/claims", headers=reviewer_headers)
    assert rev_list.status_code == 200
    assert rev_list.json()["total"] == 1

    # Upload valid PDF invoice
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    upload_resp = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("hotel_invoice.pdf", pdf_bytes, "application/pdf")},
        data={"document_type": "invoice"},
    )
    assert upload_resp.status_code == 201, upload_resp.text
    doc = upload_resp.json()
    assert doc["filename"] == "hotel_invoice.pdf"
    assert doc["size_bytes"] == len(pdf_bytes)

    # Employee 2 blocked from downloading; Reviewer allowed
    assert client.get(f"/api/v1/documents/{doc['id']}", headers=employee2_headers).status_code == 403
    dl = client.get(f"/api/v1/documents/{doc['id']}", headers=reviewer_headers)
    assert dl.status_code == 200
    assert dl.content == pdf_bytes

    # Invalid file extension and oversized upload rejected with 422
    bad_ext = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 422

    too_big = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("huge.pdf", b"x" * 70_000, "application/pdf")},
    )
    assert too_big.status_code == 422


def test_claim_idempotency_conflict_and_cursor_pagination(
    client: TestClient,
    employee_headers: dict[str, str],
) -> None:
    payload = _sample_claim_payload()
    first = client.post(
        "/api/v1/claims",
        headers={**employee_headers, "Idempotency-Key": "conflict-key-1"},
        json=payload,
    )
    assert first.status_code == 201

    different_payload = dict(payload)
    different_payload["total_amount"] = "999.00"
    conflict = client.post(
        "/api/v1/claims",
        headers={**employee_headers, "Idempotency-Key": "conflict-key-1"},
        json=different_payload,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "conflict"

    # Submit 2 more claims and verify keyset cursor pagination traverses all 3 without overlap
    for idx in range(2):
        next_payload = dict(payload)
        next_payload["invoice_number"] = f"INV-PAGE-{idx}"
        resp = client.post("/api/v1/claims", headers=employee_headers, json=next_payload)
        assert resp.status_code == 201

    page1 = client.get("/api/v1/claims?limit=2", headers=employee_headers)
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 3
    assert len(body1["items"]) == 2
    assert body1["next_cursor"]

    page2 = client.get(f"/api/v1/claims?limit=2&cursor={body1['next_cursor']}", headers=employee_headers)
    assert page2.status_code == 200
    body2 = page2.json()
    assert len(body2["items"]) == 1
    assert body2["next_cursor"] is None

    seen_ids = {item["id"] for item in body1["items"]} | {item["id"] for item in body2["items"]}
    assert len(seen_ids) == 3

    bad_cursor = client.get("/api/v1/claims?cursor=not-a-valid-cursor", headers=employee_headers)
    assert bad_cursor.status_code == 422


def test_claim_document_delete_before_final_decision(
    client: TestClient,
    employee_headers: dict[str, str],
    employee2_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Metro Cab",
            "invoice_number": "CAB-77",
            "invoice_date": "2026-12-01",
            "currency": "INR",
            "subtotal": "500.00",
            "tax_amount": "0.00",
            "total_amount": "500.00",
            "category": "ground_transport",
            "enqueue_processing": False,
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    up = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={"file": ("wrong.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        data={"document_type": "invoice"},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]

    # Non-owner cannot delete
    forbidden = client.delete(f"/api/v1/claims/{claim_id}/documents/{doc_id}", headers=employee2_headers)
    assert forbidden.status_code == 403

    # Owner can delete while claim is still submitted
    deleted = client.delete(f"/api/v1/claims/{claim_id}/documents/{doc_id}", headers=employee_headers)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    detail = client.get(f"/api/v1/claims/{claim_id}", headers=employee_headers).json()
    assert detail["documents"] == []

    # After processing and approving, deleting a new document is blocked (409)
    up2 = client.post(
        f"/api/v1/claims/{claim_id}/documents",
        headers=employee_headers,
        files={
            "file": (
                "right.txt",
                b"Vendor: Metro Cab\nInvoice: CAB-77\nDate: 2026-12-01\nTotal: 500.00 INR\nCategory: ground_transport\n",
                "text/plain",
            )
        },
        data={"document_type": "invoice"},
    )
    assert up2.status_code == 201
    doc2_id = up2.json()["id"]

    proc = client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers)
    assert proc.status_code == 200
    dec = client.post(
        f"/api/v1/reviews/claims/{claim_id}/decision",
        headers=reviewer_headers,
        json={"action": "approve", "notes": "Valid cab receipt"},
    )
    assert dec.status_code == 200

    blocked = client.delete(f"/api/v1/claims/{claim_id}/documents/{doc2_id}", headers=employee_headers)
    assert blocked.status_code == 409
