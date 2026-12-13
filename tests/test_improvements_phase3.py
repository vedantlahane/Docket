"""Phase 3 tests: Indian GST validation utilities, CGST/SGST/IGST checks, and audit explainability."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.agents.validation_agent import run_validation_agent
from backend.app.core.config import Settings
from backend.app.db.base import Base
from backend.app.schemas.common import UserRole
from backend.app.utils.gst import (
    STATE_CODES,
    clean_gstin,
    gstin_check_char,
    gstin_checksum_ok,
    gstin_format_ok,
    gstin_state,
    normalize_gst_breakup,
)
from tests.conftest import login_headers


def _make_valid_gstin(state: str = "29", pan: str = "ABCDE1234F", entity: str = "1") -> str:
    prefix = f"{state}{pan}{entity}Z"
    return prefix + gstin_check_char(prefix)


def _memory_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def test_gst_utilities_checksum_states_and_combined_tax_split() -> None:
    valid_ka = _make_valid_gstin("29")
    valid_mh = _make_valid_gstin("27", pan="XYZAB5678K")
    bad_chk = valid_ka[:-1] + ("A" if valid_ka[-1] != "A" else "B")

    assert gstin_format_ok(valid_ka) is True
    assert gstin_checksum_ok(valid_ka) is True
    assert gstin_state(valid_ka) == "29"
    assert STATE_CODES["29"] == "Karnataka"
    assert gstin_format_ok(bad_chk) is True
    assert gstin_checksum_ok(bad_chk) is False
    assert clean_gstin(" 29-abcde1234f1z1 ") == "29ABCDE1234F1Z1"

    intra = normalize_gst_breakup(
        {"other_tax": "180.00"}, vendor_gstin=valid_ka, buyer_gstin=_make_valid_gstin("29")
    )
    assert intra["cgst"] == Decimal("90.00")
    assert intra["sgst"] == Decimal("90.00")
    assert intra["igst"] == Decimal("0.00")

    inter = normalize_gst_breakup({"other_tax": "180.00"}, vendor_gstin=valid_ka, buyer_gstin=valid_mh)
    assert inter["igst"] == Decimal("180.00")
    assert inter["cgst"] == Decimal("0.00")


def test_validation_agent_gst_rules_and_non_inr_isolation() -> None:
    SessionLocal = _memory_db()
    valid_ka = _make_valid_gstin("29")
    valid_mh = _make_valid_gstin("27", pan="PQRSX9999M")
    bad_chk = valid_ka[:-1] + ("A" if valid_ka[-1] != "A" else "B")

    with SessionLocal() as db:
        # 1) Clean intra-state INR invoice passes with explainability context
        clean_findings = run_validation_agent(
            db,
            claim_ctx={
                "vendor_name": "Karnataka Hotel",
                "invoice_number": "KH-1",
                "invoice_date": date.today().isoformat(),
                "currency": "INR",
                "category": "lodging",
                "subtotal": "1000.00",
                "tax_amount": "120.00",
                "total_amount": "1120.00",
                "vendor_gstin": valid_ka,
                "buyer_gstin": _make_valid_gstin("29", pan="BBBBB2222C"),
                "gst_breakup": {"cgst": "60.00", "sgst": "60.00"},
            },
            documents_count=1,
            settings=Settings(app_env="test"),
        )
        assert len(clean_findings) == 1
        assert clean_findings[0]["rule_code"] == "VALIDATION_PASSED"
        assert clean_findings[0]["structured_output"]["gst_validation"]["vendor_state_name"] == "Karnataka"
        assert clean_findings[0]["structured_output"]["gst_validation"]["vendor_gstin_checksum_ok"] is True

        # 2) Inter-state claim charging CGST+SGST + conflicting IGST + bad checksum
        bad_findings = run_validation_agent(
            db,
            claim_ctx={
                "vendor_name": "Bad Tax Vendor",
                "invoice_number": "BT-1",
                "invoice_date": date.today().isoformat(),
                "currency": "INR",
                "category": "meals",
                "subtotal": "1000.00",
                "tax_amount": "180.00",
                "total_amount": "1180.00",
                "vendor_gstin": bad_chk,
                "buyer_gstin": valid_mh,
                "gst_breakup": {"cgst": "90.00", "sgst": "40.00", "igst": "50.00"},
            },
            documents_count=1,
            settings=Settings(app_env="test"),
        )
        bad_codes = {f["rule_code"] for f in bad_findings}
        assert {
            "GSTIN_CHECKSUM_MISMATCH",
            "CONFLICTING_GST_TAX_TYPES",
            "CGST_SGST_MISMATCH",
            "INTERSTATE_GST_MISMATCH",
        }.issubset(bad_codes)

        # 3) Missing GSTIN on INR invoice above threshold
        missing_gstin = run_validation_agent(
            db,
            claim_ctx={
                "vendor_name": "Unregistered Caterer",
                "invoice_number": "UC-1",
                "invoice_date": date.today().isoformat(),
                "currency": "INR",
                "category": "meals",
                "subtotal": "3000.00",
                "tax_amount": "0.00",
                "total_amount": "3000.00",
            },
            documents_count=1,
            settings=Settings(app_env="test"),
        )
        assert any(f["rule_code"] == "MISSING_VENDOR_GSTIN" for f in missing_gstin)

        # 4) USD claim omits GST checks
        usd_clean = run_validation_agent(
            db,
            claim_ctx={
                "vendor_name": "NYC Diner",
                "invoice_number": "NY-1",
                "invoice_date": date.today().isoformat(),
                "currency": "USD",
                "category": "meals",
                "subtotal": "50.00",
                "tax_amount": "5.00",
                "total_amount": "55.00",
            },
            documents_count=1,
            settings=Settings(app_env="test"),
        )
        assert usd_clean[0]["rule_code"] == "VALIDATION_PASSED"
        assert usd_clean[0]["structured_output"]["gst_validation"] is None


def test_claim_persists_matched_rule_id_and_gst_validation_end_to_end(offline_app: FastAPI) -> None:
    from backend.app.schemas.auth import UserRegisterIn
    from backend.app.services.auth_service import AuthService

    with offline_app.state.session_factory() as db:
        AuthService.create_user(
            db,
            payload=UserRegisterIn(
                email="gst.emp@example.com",
                full_name="GST Emp",
                password="StrongPass123!",
                role=UserRole.EMPLOYEE,
            ),
            allow_privileged_roles=True,
        )

    valid_gstin = _make_valid_gstin("27")
    with TestClient(offline_app) as client:
        hdrs = login_headers(client, "gst.emp@example.com", "StrongPass123!")
        claim = client.post(
            "/api/v1/claims",
            headers=hdrs,
            json={
                "vendor_name": "Mumbai Bistro",
                "invoice_number": "MB-200",
                "invoice_date": date.today().isoformat(),
                "currency": "INR",
                "subtotal": "500.00",
                "tax_amount": "90.00",
                "total_amount": "590.00",
                "category": "meals",
                "vendor_gstin": valid_gstin,
                "enqueue_processing": False,
            },
        ).json()
        assert (
            client.post(
                f"/api/v1/claims/{claim['id']}/documents",
                headers=hdrs,
                files={"file": ("bill.txt", b"Vendor: Mumbai Bistro\nTotal: 590.00\n", "text/plain")},
            ).status_code
            == 201
        )
        proc = client.post(f"/api/v1/claims/{claim['id']}/process", headers=hdrs)
        assert proc.status_code == 200
        assert proc.json()["status"] == "compliant"

        detail = client.get(f"/api/v1/claims/{claim['id']}", headers=hdrs).json()
        assert detail["vendor_gstin"] == valid_gstin
        assert detail["matched_rule_id"] == "R7_ALL_CHECKS_PASSED"
