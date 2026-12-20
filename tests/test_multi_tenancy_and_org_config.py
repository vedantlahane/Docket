"""Tests for multi-tenancy isolation, org config schema, predicate engine, and conditional rules."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from alembic import command
from backend.app.agents.validation_agent import run_validation_agent
from backend.app.config_engine.constants import DEFAULT_TENANT_ID
from backend.app.config_engine.predicates import (
    PredicateValidationError,
    evaluate_predicate,
    referenced_paths,
    validate_predicate,
)
from backend.app.db.models import User
from backend.app.db.session import create_db_engine
from tests.conftest import login_headers


# ---------------------------------------------------------------------------
# 1. Predicate Engine Unit Tests
# ---------------------------------------------------------------------------
def test_predicate_validation_and_safety() -> None:
    pred = {
        "op": "and",
        "args": [
            {"op": "in", "field": "employee.grade", "value": ["L5", "L6", "L7"]},
            {"op": "gte", "field": "claim.total_amount", "value": 50000},
            {"op": "exists", "field": "fields.charge_code"},
            {
                "op": "not",
                "arg": {"op": "eq", "field": "fields.booking_source", "value": "personal"},
            },
        ],
    }
    normalized = validate_predicate(pred)
    assert normalized is not None
    assert referenced_paths(normalized) == {
        "employee.grade",
        "claim.total_amount",
        "fields.charge_code",
        "fields.booking_source",
    }

    matching_ctx = {
        "employee": {"grade": "l6"},
        "claim": {"total_amount": "55000.00"},
        "fields": {"charge_code": "CC-1001", "booking_source": "e_travel"},
        "docs": {"types": ["invoice"]},
    }
    assert evaluate_predicate(normalized, matching_ctx) is True

    non_matching_ctx = {
        "employee": {"grade": "L10"},
        "claim": {"total_amount": "55000.00"},
        "fields": {"charge_code": "CC-1001", "booking_source": "e_travel"},
        "docs": {"types": []},
    }
    assert evaluate_predicate(normalized, non_matching_ctx) is False

    # Rejects unknown namespace
    with pytest.raises(PredicateValidationError):
        validate_predicate({"op": "eq", "field": "os.environ", "value": "x"})

    # Rejects unsupported operator
    with pytest.raises(PredicateValidationError):
        validate_predicate({"op": "eval", "field": "claim.total_amount", "value": "1+1"})

    # Rejects excessive nesting depth
    nested: dict = {"op": "eq", "field": "claim.currency", "value": "INR"}
    for _ in range(10):
        nested = {"op": "not", "arg": nested}
    with pytest.raises(PredicateValidationError):
        validate_predicate(nested)


def test_predicate_contains_any_and_date_comparison() -> None:
    pred = {
        "op": "and",
        "args": [
            {"op": "contains_any", "field": "docs.types", "value": ["proof_of_payment", "cc_slip"]},
            {"op": "gte", "field": "claim.expense_date", "value": "2026-01-01"},
        ],
    }
    assert (
        evaluate_predicate(
            pred,
            {"docs": {"types": ["invoice", "proof_of_payment"]}, "claim": {"expense_date": "2026-12-01"}},
        )
        is True
    )
    assert (
        evaluate_predicate(
            pred,
            {"docs": {"types": ["invoice"]}, "claim": {"expense_date": "2026-12-01"}},
        )
        is False
    )


# ---------------------------------------------------------------------------
# 2. Helper for onboarding two isolated tenants
# ---------------------------------------------------------------------------
def _onboard_tenant(
    client: TestClient,
    *,
    slug: str,
    name: str,
    admin_email: str,
    tax_regime: str = "india_gst",
) -> tuple[str, dict[str, str]]:
    resp = client.post(
        "/api/v1/auth/register-org",
        json={
            "org_slug": slug,
            "org_name": name,
            "default_currency": "INR",
            "country_code": "IN",
            "tax_regime": tax_regime,
            "seed_default_categories": True,
            "admin_email": admin_email,
            "admin_full_name": f"{name} Admin",
            "admin_password": "StrongPass123!",
        },
    )
    assert resp.status_code == 201, resp.text
    org_id = resp.json()["organization"]["id"]
    hdrs = login_headers(client, admin_email, "StrongPass123!")
    return org_id, hdrs


# ---------------------------------------------------------------------------
# 3. Full Cross-Tenant Isolation (Claims, Docs, Duplicates, Policies, RAG, Rules, Audit, Ops)
# ---------------------------------------------------------------------------
def test_cross_tenant_isolation_end_to_end(offline_client: TestClient) -> None:
    org_a_id, admin_a = _onboard_tenant(
        offline_client, slug="alpha", name="Alpha Corp", admin_email="admin@alpha.test"
    )
    org_b_id, admin_b = _onboard_tenant(
        offline_client, slug="beta", name="Beta Corp", admin_email="admin@beta.test"
    )
    assert org_a_id != org_b_id

    # Provision employee in each tenant
    emp_a_resp = offline_client.post(
        "/api/v1/auth/users",
        headers=admin_a,
        json={
            "email": "emp@alpha.test",
            "full_name": "Alpha Emp",
            "password": "StrongPass123!",
            "role": "employee",
        },
    )
    assert emp_a_resp.status_code == 201, emp_a_resp.text
    emp_a = login_headers(offline_client, "emp@alpha.test", "StrongPass123!")

    emp_b_resp = offline_client.post(
        "/api/v1/auth/users",
        headers=admin_b,
        json={
            "email": "emp@beta.test",
            "full_name": "Beta Emp",
            "password": "StrongPass123!",
            "role": "employee",
        },
    )
    assert emp_b_resp.status_code == 201, emp_b_resp.text
    emp_b_id = emp_b_resp.json()["id"]
    emp_b = login_headers(offline_client, "emp@beta.test", "StrongPass123!")

    # Admin A cannot mutate Tenant B user profile
    cross_prof = offline_client.patch(
        f"/api/v1/org/users/{emp_b_id}/profile",
        headers=admin_a,
        json={"grade": "L99"},
    )
    assert cross_prof.status_code == 404

    # Policy + Rule isolation (same policy title/version & rule_code allowed across tenants!)
    pol_bytes = b"Alpha hotel policy cap is INR 4500 per night."
    pol_a = offline_client.post(
        "/api/v1/policies",
        headers=admin_a,
        data={
            "title": "Travel Policy",
            "category": "lodging",
            "version": "1.0",
            "effective_date": "2026-01-01",
        },
        files={"file": ("alpha.txt", pol_bytes, "text/plain")},
    )
    assert pol_a.status_code == 201, pol_a.text
    pol_a_id = pol_a.json()["id"]

    pol_b = offline_client.post(
        "/api/v1/policies",
        headers=admin_b,
        data={
            "title": "Travel Policy",
            "category": "lodging",
            "version": "1.0",
            "effective_date": "2026-01-01",
        },
        files={"file": ("beta.txt", b"Beta hotel policy cap is INR 12000 per night.", "text/plain")},
    )
    assert pol_b.status_code == 201, pol_b.text
    pol_b_id = pol_b.json()["id"]

    assert offline_client.post(f"/api/v1/policies/{pol_a_id}/ingest", headers=admin_a).status_code == 200
    assert offline_client.post(f"/api/v1/policies/{pol_b_id}/ingest", headers=admin_b).status_code == 200

    # Cross-tenant policy access denied
    assert offline_client.get(f"/api/v1/policies/{pol_a_id}", headers=admin_b).status_code == 404
    search_b = offline_client.post(
        "/api/v1/policies/search",
        headers=admin_b,
        json={"query": "Alpha hotel policy 4500", "category": "lodging", "top_k": 5},
    )
    assert search_b.status_code == 200
    assert all("4500" not in h["content"] for h in search_b.json()["hits"])

    # Same rule_code allowed independently in both tenants
    for hdrs, cap in ((admin_a, "4500.00"), (admin_b, "12000.00")):
        r_resp = offline_client.post(
            "/api/v1/rules",
            headers=hdrs,
            json={
                "rule_code": "HOTEL_CAP",
                "name": "Hotel Cap",
                "category": "lodging",
                "max_amount": cap,
                "currency": "INR",
                "effective_date": "2026-01-01",
            },
        )
        assert r_resp.status_code == 201, r_resp.text

    # Identical claim + identical PDF bytes in BOTH tenants MUST NOT flag as duplicate!
    identical_pdf = b"%PDF-1.4\nVendor: Taj Hotel\nInvoice Number: SHARED-INV-99\nInvoice Date: 2026-12-01\nCurrency: INR\nSubtotal: 3000.00\nTax: 0.00\nTotal: 3000.00\nCategory: lodging\n"
    claim_payload = {
        "vendor_name": "Taj Hotel",
        "invoice_number": "SHARED-INV-99",
        "invoice_date": "2026-12-01",
        "currency": "INR",
        "subtotal": "3000.00",
        "tax_amount": "0.00",
        "total_amount": "3000.00",
        "category": "lodging",
        "enqueue_processing": False,
    }
    ca = offline_client.post("/api/v1/claims", headers=emp_a, json=claim_payload)
    assert ca.status_code == 201, ca.text
    claim_a_id = ca.json()["id"]
    up_a = offline_client.post(
        f"/api/v1/claims/{claim_a_id}/documents",
        headers=emp_a,
        files={"file": ("taj.pdf", identical_pdf, "application/pdf")},
    )
    assert up_a.status_code == 201, up_a.text
    doc_a_id = up_a.json()["id"]
    proc_a = offline_client.post(f"/api/v1/claims/{claim_a_id}/process", headers=emp_a)
    assert proc_a.status_code == 200, proc_a.text

    cb = offline_client.post("/api/v1/claims", headers=emp_b, json=claim_payload)
    assert cb.status_code == 201, cb.text
    claim_b_id = cb.json()["id"]
    up_b = offline_client.post(
        f"/api/v1/claims/{claim_b_id}/documents",
        headers=emp_b,
        files={"file": ("taj.pdf", identical_pdf, "application/pdf")},
    )
    assert up_b.status_code == 201, up_b.text
    proc_b = offline_client.post(f"/api/v1/claims/{claim_b_id}/process", headers=emp_b)
    assert proc_b.status_code == 200, proc_b.text

    # No duplicate findings across tenants! (Allow informational NO_DUPLICATE_FOUND)
    findings_b = offline_client.get(f"/api/v1/claims/{claim_b_id}/findings", headers=emp_b).json()
    assert not any(f.get("agent_type") == "duplicate" and f.get("severity") != "info" for f in findings_b)

    # Admin B cannot view Claim A, download Doc A, or review Claim A
    assert offline_client.get(f"/api/v1/claims/{claim_a_id}", headers=admin_b).status_code == 403
    assert offline_client.get(f"/api/v1/documents/{doc_a_id}", headers=admin_b).status_code == 403
    assert (
        offline_client.post(
            f"/api/v1/reviews/claims/{claim_a_id}/decision",
            headers=admin_b,
            json={"action": "approve", "notes": "Cross-tenant attempt"},
        ).status_code
        == 403
    )

    # Insights, Queue, and Audit logs are strictly tenant-scoped
    q_b = offline_client.get("/api/v1/reviews/queue", headers=admin_b).json()
    assert all(item["id"] != claim_a_id for item in q_b["items"])

    audit_a = offline_client.get("/api/v1/audit/events", headers=admin_a).json()
    audit_b = offline_client.get("/api/v1/audit/events", headers=admin_b).json()
    assert audit_a and audit_b
    assert {e["id"] for e in audit_a}.isdisjoint({e["id"] for e in audit_b})

    verify_a = offline_client.get("/api/v1/audit/verify", headers=admin_a).json()
    assert verify_a["intact"] is True


# ---------------------------------------------------------------------------
# 4. Enterprise Dynamic Config + Contract Resolver + Grade-Scoped per_unit Rules
# ---------------------------------------------------------------------------
def test_org_config_contract_resolution_and_conditional_validation(
    offline_app: FastAPI, offline_client: TestClient
) -> None:
    _org_id, admin_hdrs = _onboard_tenant(
        offline_client,
        slug="enterprise-co",
        name="Enterprise Co",
        admin_email="admin@enterprise.test",
    )

    # Create L7 and L11 employees
    u7 = offline_client.post(
        "/api/v1/auth/users",
        headers=admin_hdrs,
        json={
            "email": "l7@enterprise.test",
            "full_name": "Level 7",
            "password": "StrongPass123!",
            "role": "employee",
        },
    ).json()
    u11 = offline_client.post(
        "/api/v1/auth/users",
        headers=admin_hdrs,
        json={
            "email": "l11@enterprise.test",
            "full_name": "Level 11",
            "password": "StrongPass123!",
            "role": "employee",
        },
    ).json()
    assert (
        offline_client.patch(
            f"/api/v1/org/users/{u7['id']}/profile",
            headers=admin_hdrs,
            json={"grade": "L7", "country_code": "IN", "department": "Consulting"},
        ).status_code
        == 200
    )
    assert (
        offline_client.patch(
            f"/api/v1/org/users/{u11['id']}/profile",
            headers=admin_hdrs,
            json={"grade": "L11", "country_code": "IN", "department": "Leadership"},
        ).status_code
        == 200
    )

    # Custom category `hotel_stay` mapped to archetype `lodging`
    assert (
        offline_client.post(
            "/api/v1/org/categories",
            headers=admin_hdrs,
            json={
                "code": "hotel_stay",
                "label": "Accommodation - Hotel",
                "canonical_archetype": "lodging",
                "aliases_json": ["hotel", "accommodation"],
            },
        ).status_code
        == 201
    )

    # Master data cost centers
    assert (
        offline_client.post(
            "/api/v1/org/master-data/bulk",
            headers=admin_hdrs,
            json={
                "items": [
                    {"data_type": "cost_center", "code": "CC-1001", "label": "Client Delivery"},
                    {"data_type": "cost_center", "code": "CC-2002", "label": "Internal R&D"},
                ]
            },
        ).status_code
        == 200
    )

    # Global Charge Code lookup + hotel_stay fields + conditional declaration + >50k payment proof
    field_specs = [
        {
            "category_code": "*",
            "field_key": "charge_code",
            "kind": "field",
            "label": "Charge Code",
            "field_type": "lookup",
            "widget_hint": "lookup_search",
            "lookup_source": "cost_center",
            "is_required": True,
        },
        {
            "category_code": "hotel_stay",
            "field_key": "nights",
            "kind": "field",
            "label": "Number of Nights",
            "field_type": "number",
            "widget_hint": "number",
            "is_required": True,
            "validation_json": {"min": 1},
        },
        {
            "category_code": "hotel_stay",
            "field_key": "public_official_over_25",
            "kind": "declaration",
            "label": "Disclosed if provided to a Public Official above $25",
            "field_type": "boolean",
            "widget_hint": "checkbox",
            "is_required": False,
            "required_when": {"op": "gte", "field": "claim.total_amount", "value": 2500},
        },
        {
            "category_code": "hotel_stay",
            "field_key": "proof_of_payment",
            "kind": "attachment",
            "label": "Proof of Payment (Credit Card Statement / Slip)",
            "field_type": "file",
            "widget_hint": "file_dropzone",
            "is_required": False,
            "required_when": {"op": "gt", "field": "claim.total_amount", "value": 50000},
        },
    ]
    for spec in field_specs:
        assert offline_client.post("/api/v1/org/fields", headers=admin_hdrs, json=spec).status_code == 201

    # Grade-scoped per_night rules
    for code, name, cap, grades in (
        ("HOTEL_L5_9", "Hotel L5-L9 Cap", "6000.00", ["L5", "L6", "L7", "L8", "L9"]),
        ("HOTEL_L10_PLUS", "Hotel L10+ Cap", "12000.00", ["L10", "L11", "L12"]),
    ):
        r = offline_client.post(
            "/api/v1/rules",
            headers=admin_hdrs,
            json={
                "rule_code": code,
                "name": name,
                "category": "hotel_stay",
                "max_amount": cap,
                "currency": "INR",
                "per_unit": "per_night",
                "effective_date": "2026-01-01",
                "scope_predicate": {"op": "in", "field": "employee.grade", "value": grades},
            },
        )
        assert r.status_code == 201, r.text
        assert (
            offline_client.post(f"/api/v1/rules/{r.json()['id']}/verify", headers=admin_hdrs).status_code
            == 200
        )

    # Declarative approval policy for > 50k
    ap = offline_client.post(
        "/api/v1/org/approval-policies",
        headers=admin_hdrs,
        json={
            "code": "HIGH_VALUE_HOTEL",
            "name": "High Value Hotel Approval",
            "priority": 10,
            "when_predicate": {"op": "gt", "field": "claim.total_amount", "value": 50000},
            "steps_json": [
                {"step_order": 1, "approver_type": "relation", "target": "manager"},
                {"step_order": 2, "approver_type": "role", "target": "admin"},
            ],
        },
    )
    assert ap.status_code == 201, ap.text

    # Publish immutable v1 config snapshot
    pub = offline_client.post(
        "/api/v1/org/config-versions/publish",
        headers=admin_hdrs,
        json={"summary": "Initial Enterprise Co travel config"},
    )
    assert pub.status_code == 201, pub.text
    assert pub.json()["version"] == 1

    # Simulate contract for L7, INR 65,000 -> requires charge_code, nights, public_official_over_25, proof_of_payment, HOTEL_L5_9, and HIGH_VALUE_HOTEL!
    sim_high = offline_client.post(
        "/api/v1/org/resolve-contract",
        headers=admin_hdrs,
        json={
            "category": "hotel_stay",
            "currency": "INR",
            "total_amount": "65000.00",
            "simulated_employee": {"grade": "L7", "country_code": "IN"},
        },
    )
    assert sim_high.status_code == 200, sim_high.text
    body = sim_high.json()
    assert body["config_version"] == 1
    assert set(body["missing_required_keys"]) == {
        "charge_code",
        "nights",
        "public_official_over_25",
        "proof_of_payment",
    }
    assert [r["rule_code"] for r in body["applicable_rules"]] == ["HOTEL_L5_9"]
    assert [a["policy_code"] for a in body["approval_chain"]] == ["HIGH_VALUE_HOTEL"]
    # Master data lookup options are dereferenced live!
    charge_field = next(f for f in body["fields"] if f["field_key"] == "charge_code")
    assert {o["value"] for o in charge_field["options"]} == {"CC-1001", "CC-2002"}

    # Simulate for L11, INR 1,500 -> only HOTEL_L10_PLUS matches, no declaration or payment proof required!
    sim_low = offline_client.post(
        "/api/v1/org/resolve-contract",
        headers=admin_hdrs,
        json={
            "category": "hotel_stay",
            "currency": "INR",
            "total_amount": "1500.00",
            "simulated_employee": {"grade": "L11", "country_code": "IN"},
        },
    ).json()
    assert [r["rule_code"] for r in sim_low["applicable_rules"]] == ["HOTEL_L10_PLUS"]
    assert set(sim_low["missing_required_keys"]) == {"charge_code", "nights"}
    assert sim_low["approval_chain"] == []

    # Claim submitted by L7 stamps config_version=1 & approval_chain_snapshot!
    emp7_hdrs = login_headers(offline_client, "l7@enterprise.test", "StrongPass123!")
    c7 = offline_client.post(
        "/api/v1/claims",
        headers=emp7_hdrs,
        json={
            "vendor_name": "Taj Bangalore",
            "invoice_number": "TB-1",
            "invoice_date": date.today().isoformat(),
            "currency": "INR",
            "subtotal": "55000.00",
            "tax_amount": "0.00",
            "total_amount": "55000.00",
            "category": "hotel_stay",
            "cost_center_code": "CC-1001",
            "metadata_json": {"charge_code": "CC-1001", "nights": 2},
            "declarations_json": {"public_official_over_25": True},
            "enqueue_processing": False,
        },
    )
    assert c7.status_code == 201, c7.text
    assert c7.json()["config_version"] == 1
    assert c7.json()["approval_chain_snapshot"][0]["policy_code"] == "HIGH_VALUE_HOTEL"

    # Deterministic validation_agent respects grade-scoped per_night caps!
    with offline_app.state.session_factory() as db:
        u7_obj = db.get(User, UUID(u7["id"]))
        u11_obj = db.get(User, UUID(u11["id"]))
        assert u7_obj is not None and u11_obj is not None
        base_ctx = {
            "tenant_id": str(u7_obj.tenant_id),
            "vendor_name": "Taj Bangalore",
            "invoice_date": date.today().isoformat(),
            "currency": "INR",
            "subtotal": "20000.00",
            "tax_amount": "0.00",
            "total_amount": "20000.00",
            "category": "hotel_stay",
            "metadata_json": {"nights": 2},
            "declarations_json": {"public_official_over_25": True},
        }
        # L7: 2 nights * 6,000 = 12,000 cap -> 20,000 VIOLATION
        f_l7 = run_validation_agent(
            db, claim_ctx={**base_ctx, "submitter_id": str(u7_obj.id)}, documents_count=1
        )
        assert any(f["rule_code"] == "HOTEL_L5_9" for f in f_l7)

        # L11: 2 nights * 12,000 = 24,000 cap -> 20,000 PASSES
        f_l11 = run_validation_agent(
            db, claim_ctx={**base_ctx, "submitter_id": str(u11_obj.id)}, documents_count=1
        )
        assert not any(f["rule_code"] in {"HOTEL_L5_9", "HOTEL_L10_PLUS"} for f in f_l11)


# ---------------------------------------------------------------------------
# 5. Migration 0003 -> 0004 Backfill Test
# ---------------------------------------------------------------------------
def test_migration_0004_backfills_default_tenant(tmp_path: Path) -> None:
    db_file = tmp_path / "backfill_0004.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0003")
    engine = create_db_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, full_name, role, password_hash, is_active, failed_login_attempts, created_at) "
                "VALUES ('11111111111111111111111111111111', 'old@example.com', 'Legacy User', 'employee', 'hash', 1, 0, '2026-01-01 00:00:00')"
            )
        )
    engine.dispose()

    command.upgrade(cfg, "head")
    command.check(cfg)

    engine = create_db_engine(db_url)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT tenant_id FROM users WHERE email = 'old@example.com'")).fetchone()
        assert row is not None and str(row[0]).replace("-", "") == DEFAULT_TENANT_ID.hex
        cat_count = conn.execute(text("SELECT count(*) FROM expense_categories")).scalar()
        assert cat_count is not None and cat_count >= 10
    engine.dispose()
