"""Tests for Part 3 Policy Knowledge Base Ingestion, DOCX/text extraction, FAISS indexing, and rule extraction."""

from __future__ import annotations

import io
from uuid import UUID

import pytest
from docx import Document as DocxDocument
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.exceptions import DomainValidationError
from backend.app.db.models import Policy
from backend.app.ingestion.chunker import chunk_policy_pages
from backend.app.ingestion.extractor import extract_policy_pages
from backend.app.schemas.common import PolicyStatus


def _build_sample_policy_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Corporate Travel & Expense Policy", level=1)
    doc.add_heading("1. Hotel Lodging Limits", level=2)
    doc.add_paragraph(
        "Standard hotel lodging allowance is 250.00 USD per night. "
        "Itemized receipts are required for expenses over $25."
    )
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Category"
    table.cell(0, 1).text = "Notes"
    table.cell(1, 0).text = "Lodging"
    table.cell(1, 1).text = "Standard room rate"

    doc.add_page_break()
    doc.add_heading("2. Business Meals & Airfare", level=2)
    doc.add_paragraph(
        "Daily meal reimbursement limit is 75 USD per day. "
        "International airfare maximum is $1,200.00 and requires executive approval."
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_extraction_and_section_aware_chunking() -> None:
    docx_bytes = _build_sample_policy_docx()
    pages = extract_policy_pages(filename="travel_policy.docx", data=docx_bytes)
    assert len(pages) == 2
    assert pages[0].page_number == 1
    assert pages[1].page_number == 2
    assert "Lodging | Standard room rate" in pages[0].text

    chunks = chunk_policy_pages(pages, max_chars=200, overlap_chars=30)
    assert len(chunks) >= 2
    assert any(c.section == "1. Hotel Lodging Limits" and c.page_number == 1 for c in chunks)
    assert any(c.section == "2. Business Meals & Airfare" and c.page_number == 2 for c in chunks)

    # Corrupt PDF raises DomainValidationError cleanly
    with pytest.raises(DomainValidationError):
        extract_policy_pages(filename="corrupt.pdf", data=b"not-a-pdf")


def test_end_to_end_docx_policy_ingestion_rule_review_and_claim_enforcement(
    app: FastAPI,
    client: TestClient,
    admin_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    employee_headers: dict[str, str],
) -> None:
    docx_bytes = _build_sample_policy_docx()

    # Admin uploads DOCX policy -> queued on policy_ingestion_queue
    upload = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        files={
            "file": (
                "corporate_travel.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={
            "title": "Global Travel Policy",
            "category": "lodging",
            "version": "v3.0",
            "effective_date": "2026-01-01",
        },
    )
    assert upload.status_code == 201, upload.text
    policy_id = upload.json()["id"]
    assert upload.json()["status"] == "uploaded"
    assert app.state.queue.queue_depth(app.state.settings.policy_ingestion_queue) == 1

    # Non-admins cannot drain policy queue or trigger ingest
    assert client.post("/api/v1/worker/drain-policies", headers=reviewer_headers).status_code == 403
    assert (
        client.post(f"/api/v1/policies/{policy_id}/ingest", headers=employee_headers).status_code
        == 403
    )

    # Admin drains policy ingestion queue -> extracts pages, chunks, FAISS vectors, and draft rules
    drain = client.post("/api/v1/worker/drain-policies", headers=admin_headers)
    assert drain.status_code == 200, drain.text
    drain_data = drain.json()
    assert drain_data["processed_count"] == 1
    ingested = drain_data["results"][0]
    assert ingested["status"] == "indexed"
    assert ingested["pages_extracted"] == 2
    assert ingested["chunks_indexed"] >= 2

    # Verify draft rules were extracted with is_verified=False
    draft_rules = client.get(
        f"/api/v1/rules?policy_id={policy_id}&is_verified=false",
        headers=admin_headers,
    ).json()
    by_cat = {r["category"]: r for r in draft_rules}
    assert "lodging" in by_cat
    assert by_cat["lodging"]["max_amount"] == "250.00"
    assert by_cat["lodging"]["requires_receipt_over"] == "25.00"
    assert by_cat["lodging"]["is_verified"] is False
    assert "meals" in by_cat and by_cat["meals"]["max_amount"] == "75.00"
    assert "airfare" in by_cat and by_cat["airfare"]["approval_role_required"] == "admin"

    # FAISS search retrieves section & page metadata from the ingested DOCX
    search = client.post(
        "/api/v1/policies/search",
        headers=employee_headers,
        json={"query": "hotel lodging allowance receipt", "category": "lodging"},
    )
    assert search.status_code == 200
    hits = search.json()["hits"]
    assert hits
    assert hits[0]["section"] == "1. Hotel Lodging Limits"
    assert hits[0]["page_number"] == 1

    # Admin verifies the extracted lodging rule (RULE_REVIEW -> RULE_SAVE)
    lodging_rule_id = by_cat["lodging"]["id"]
    verify = client.post(f"/api/v1/rules/{lodging_rule_id}/verify", headers=admin_headers)
    assert verify.status_code == 200
    assert verify.json()["is_verified"] is True

    # Re-ingesting the same policy preserves verified rules cleanly without rule_code conflicts
    reingest = client.post(f"/api/v1/policies/{policy_id}/ingest", headers=admin_headers)
    assert reingest.status_code == 200, reingest.text
    verified_rules = client.get(
        f"/api/v1/rules?policy_id={policy_id}&verified_only=true",
        headers=admin_headers,
    ).json()
    assert len(verified_rules) == 1
    assert verified_rules[0]["id"] == lodging_rule_id

    # Claim exceeding verified lodging cap ($320 > $250) is now flagged non_compliant using the extracted rule
    claim = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Sheraton",
            "invoice_number": "SH-44",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "300.00",
            "tax_amount": "20.00",
            "total_amount": "320.00",
            "category": "lodging",
            "enqueue_processing": False,
        },
    ).json()
    proc = client.post(f"/api/v1/claims/{claim['id']}/process", headers=employee_headers)
    assert proc.status_code == 200
    assert proc.json()["status"] == "non_compliant"


def test_failed_policy_ingestion_marks_failed_and_routes_to_dlq(
    app: FastAPI,
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    upload = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        files={"file": ("broken_policy.pdf", b"not-a-valid-pdf", "application/pdf")},
        data={
            "title": "Broken PDF Policy",
            "category": "meals",
            "version": "v1.0",
            "effective_date": "2026-01-01",
        },
    )
    assert upload.status_code == 201
    policy_id = upload.json()["id"]

    drain = client.post("/api/v1/worker/drain-policies", headers=admin_headers)
    assert drain.status_code == 200
    assert drain.json()["dlq_count"] == 1
    assert app.state.queue.queue_depth(app.state.settings.dead_letter_queue) == 1

    with app.state.session_factory() as db:
        policy = db.get(Policy, UUID(policy_id))
        assert policy is not None
        assert policy.status == PolicyStatus.FAILED
