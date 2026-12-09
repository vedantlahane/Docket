"""Tests for policy management, FAISS vector store persistence/search, and structured rules."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.adapters.vector_store import FaissPolicyVectorStore


def test_policy_upload_faiss_indexing_persistence_and_filtered_search(
    app: FastAPI,
    client: TestClient,
    admin_headers: dict[str, str],
    employee_headers: dict[str, str],
) -> None:
    # Employee cannot upload policy
    assert (
        client.post(
            "/api/v1/policies",
            headers=employee_headers,
            files={"file": ("travel.md", b"# Travel Policy\nHotel cap is 250 USD.", "text/markdown")},
            data={
                "title": "Corporate Travel Policy",
                "category": "lodging",
                "version": "v1.0",
                "effective_date": "2026-01-01",
            },
        ).status_code
        == 403
    )

    # Admin uploads v1.0 lodging policy and v1.0 meals policy
    p1 = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        files={"file": ("lodging_v1.md", b"Hotel nightly lodging limit is 250 USD.", "text/markdown")},
        data={
            "title": "Corporate Lodging Policy",
            "category": "lodging",
            "version": "v1.0",
            "effective_date": "2026-01-01",
        },
    )
    assert p1.status_code == 201, p1.text
    lodging_id = p1.json()["id"]

    p2 = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        files={"file": ("meals_v2.md", b"Daily meal allowance cap is 75 USD.", "text/markdown")},
        data={
            "title": "Meals Policy",
            "category": "meals",
            "version": "v2.0",
            "effective_date": "2026-06-01",
        },
    )
    assert p2.status_code == 201
    meals_id = p2.json()["id"]

    assert app.state.queue.queue_depth(app.state.settings.policy_ingestion_queue) == 2

    # Index chunks into FAISS
    idx_lodging = client.post(
        f"/api/v1/policies/{lodging_id}/chunks",
        headers=admin_headers,
        json={
            "chunks": [
                {
                    "section": "3.1 Hotel Nightly Caps",
                    "page_number": 4,
                    "content": "Standard hotel lodging reimbursement cap is 250 USD per night excluding taxes.",
                },
                {
                    "section": "3.2 Receipt Requirements",
                    "page_number": 5,
                    "content": "Itemized hotel folio receipts are mandatory for all lodging claims.",
                },
            ]
        },
    )
    assert idx_lodging.status_code == 201, idx_lodging.text
    assert len(idx_lodging.json()) == 2

    idx_meals = client.post(
        f"/api/v1/policies/{meals_id}/chunks",
        headers=admin_headers,
        json={
            "chunks": [
                {
                    "section": "2.1 Daily Meal Allowance",
                    "page_number": 2,
                    "content": "Business travel meal reimbursement limit is 75 USD per day.",
                }
            ]
        },
    )
    assert idx_meals.status_code == 201

    # Verify FAISS index persisted to disk and can be reloaded cleanly
    index_path = app.state.settings.faiss_index_path
    assert index_path.is_file()
    reloaded = FaissPolicyVectorStore(
        index_path=index_path,
        dimension=app.state.settings.embedding_dimension,
    )
    assert reloaded.count() == 3

    # Search filtered by category="lodging"
    search_lodging = client.post(
        "/api/v1/policies/search",
        headers=employee_headers,
        json={
            "query": "hotel nightly lodging reimbursement cap",
            "top_k": 5,
            "category": "lodging",
            "effective_on": "2026-05-01",
        },
    )
    assert search_lodging.status_code == 200
    hits = search_lodging.json()["hits"]
    assert len(hits) == 2
    assert all(hit["category"] == "lodging" for hit in hits)
    assert hits[0]["section"] == "3.1 Hotel Nightly Caps"

    # Effective-date filter excludes meals v2.0 (effective 2026-06-01) when queried on 2026-05-01
    early_meals = client.post(
        "/api/v1/policies/search",
        headers=employee_headers,
        json={
            "query": "daily meal allowance",
            "category": "meals",
            "effective_on": "2026-05-01",
        },
    )
    assert early_meals.status_code == 200
    assert early_meals.json()["hits"] == []

    # Re-indexing same policy replaces old FAISS vectors without growing total count
    reindex = client.post(
        f"/api/v1/policies/{lodging_id}/chunks",
        headers=admin_headers,
        json={
            "chunks": [
                {
                    "section": "3.1 Updated Hotel Cap",
                    "page_number": 4,
                    "content": "Updated hotel lodging cap is 275 USD per night.",
                }
            ]
        },
    )
    assert reindex.status_code == 201
    assert app.state.vector_store.count() == 2

    # Deactivating policy removes it from default active search
    deact = client.post(f"/api/v1/policies/{lodging_id}/deactivate", headers=admin_headers)
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    after_deact = client.post(
        "/api/v1/policies/search",
        headers=employee_headers,
        json={"query": "hotel lodging cap", "category": "lodging"},
    )
    assert after_deact.status_code == 200
    assert after_deact.json()["hits"] == []


def test_structured_policy_rules_crud_and_verification(
    client: TestClient,
    admin_headers: dict[str, str],
    employee_headers: dict[str, str],
) -> None:
    create_resp = client.post(
        "/api/v1/rules",
        headers=admin_headers,
        json={
            "rule_code": "LODGING_MAX_250",
            "name": "Standard Hotel Cap",
            "category": "lodging",
            "max_amount": "250.00",
            "currency": "USD",
            "requires_receipt_over": "25.00",
            "approval_role_required": "reviewer",
            "effective_date": "2026-01-01",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    rule_id = create_resp.json()["id"]
    assert create_resp.json()["is_verified"] is False

    # Verified-only lookup omits unverified rule
    unverified = client.get(
        "/api/v1/rules?category=lodging&verified_only=true",
        headers=employee_headers,
    )
    assert unverified.status_code == 200
    assert unverified.json() == []

    # Admin verifies rule and updates cap
    patch_resp = client.patch(
        f"/api/v1/rules/{rule_id}",
        headers=admin_headers,
        json={"max_amount": "275.00"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["max_amount"] == "275.00"

    verify_resp = client.post(f"/api/v1/rules/{rule_id}/verify", headers=admin_headers)
    assert verify_resp.status_code == 200
    assert verify_resp.json()["is_verified"] is True

    verified = client.get(
        "/api/v1/rules?category=lodging&as_of_date=2026-06-01&verified_only=true",
        headers=employee_headers,
    )
    assert verified.status_code == 200
    assert len(verified.json()) == 1
    assert verified.json()[0]["rule_code"] == "LODGING_MAX_250"
