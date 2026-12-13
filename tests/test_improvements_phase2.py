"""Phase 2 tests: 3-tier Hybrid OCR (PyMuPDF + Vision LLM fallback), watermarks, discount/round-off math."""

from __future__ import annotations

import io
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pydantic import ValidationError

from backend.app.adapters.llm import (
    AuditSynthesisOutput,
    DeterministicFallbackLLMProvider,
    PolicyAnalysisOutput,
    VisionOcrLineItem,
    VisionOcrOutput,
    VisionOcrTaxBreakup,
)
from backend.app.adapters.llm_resilience import ResilientLLMProvider
from backend.app.adapters.ocr import (
    HybridOcrAdapter,
    detect_watermark_status,
    parse_invoice_fields,
)
from backend.app.agents.tools import ComputeTotalsIn, LineItemCalcIn, compute_totals
from backend.app.core.config import Settings
from backend.app.core.exceptions import TransientProcessingError
from backend.app.schemas.common import UserRole
from tests.conftest import login_headers


def _make_blank_image_pdf_bytes() -> bytes:
    img = Image.new("RGB", (320, 420), color="white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((10, 10, 310, 60), fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PDF")
    return buf.getvalue()


class _FakeVisionLLM:
    def __init__(self, output: VisionOcrOutput | None = None, *, fail_first: int = 0) -> None:
        self.output = output
        self.fail_first = fail_first
        self.calls = 0

    def analyze_policy_compliance(self, **kwargs: Any) -> PolicyAnalysisOutput:
        del kwargs
        return PolicyAnalysisOutput()

    def synthesize_audit(self, **kwargs: Any) -> AuditSynthesisOutput:
        return DeterministicFallbackLLMProvider().synthesize_audit(**kwargs)

    def extract_receipt_vision(
        self,
        *,
        images_png: list[bytes],
        filename: str,
        repair_hint: str | None = None,
    ) -> VisionOcrOutput:
        del filename, repair_hint
        self.calls += 1
        assert len(images_png) >= 1
        if self.calls <= self.fail_first:
            raise TransientProcessingError("transient vision timeout")
        assert self.output is not None
        return self.output


def test_parse_indian_dates_gstin_and_watermarks() -> None:
    text = (
        "Vendor: Dakshin Spice Kitchen\n"
        "GSTIN: 29AAPFU0939F1ZV\n"
        "Invoice Date: 05/03/2026\n"
        "Currency: INR\n"
        "Total Amount: Rs. 1,450.00\n"
        "PROFORMA INVOICE - NOT FOR PAYMENT\n"
    )
    fields = parse_invoice_fields(text)
    assert fields["invoice_date"] == "2026-03-05"
    assert fields["vendor_gstin"] == "29AAPFU0939F1ZV"
    assert fields["total_amount"] == "1450.00"

    status, evidence = detect_watermark_status(text)
    assert status == "proforma"
    assert evidence is not None

    assert detect_watermark_status("SAMPLE - SPECIMEN")[0] == "sample"
    assert detect_watermark_status("VOID TRANSACTION")[0] == "void"
    assert detect_watermark_status("CANCELLED BILL")[0] == "cancelled"
    assert detect_watermark_status("PROFORMA INVOICE")[0] == "proforma"
    assert detect_watermark_status("CUSTOMER COPY - DUPLICATE")[0] == "duplicate_copy"
    assert detect_watermark_status("ORIGINAL TAX INVOICE")[0] == "original"


def test_hybrid_ocr_scanned_pdf_uses_pymupdf_and_vision_llm_with_resilience() -> None:
    pdf_bytes = _make_blank_image_pdf_bytes()
    vision_out = VisionOcrOutput(
        is_receipt=True,
        document_status="original",
        vendor_name="Bengaluru Cafe",
        vendor_gstin="29AAPFU0939F1ZV",
        invoice_number="BC-55",
        invoice_date="05/03/2026",
        currency="Rs.",
        subtotal=1000.0,
        discount=100.0,
        round_off=0.40,
        tax=VisionOcrTaxBreakup(cgst=90.0, sgst=90.0),
        total_amount=1180.40,
        expense_category="meals",
        line_items=[
            VisionOcrLineItem(description="Team lunch", quantity=1.0, unit_price=1100.0, amount=1100.0)
        ],
        confidence=0.91,
        raw_text="Bengaluru Cafe total Rs 1180.40",
        token_usage={"prompt_tokens": 220, "completion_tokens": 90, "total_tokens": 310},
    )
    primary = _FakeVisionLLM(output=vision_out, fail_first=1)
    resilient = ResilientLLMProvider(
        primary=primary,
        primary_model="gpt-4o-mini",
        settings=Settings(app_env="test", llm_provider="openai", worker_step_retries=1),
        backoff_initial_seconds=0.001,
        backoff_max_seconds=0.01,
    )
    adapter = HybridOcrAdapter(mode="hybrid", vision_provider=resilient)
    res = adapter.extract_document(filename="scanned.pdf", content_type="application/pdf", data=pdf_bytes)

    assert res.engine == "vision_llm"
    assert primary.calls == 2  # retried once cleanly
    assert res.extracted_fields["vendor_name"] == "Bengaluru Cafe"
    assert res.extracted_fields["vendor_gstin"] == "29AAPFU0939F1ZV"
    assert res.extracted_fields["invoice_date"] == "2026-03-05"
    assert res.extracted_fields["currency"] == "INR"
    assert res.extracted_fields["tax_amount"] == "180.00"
    assert res.discount == Decimal("100.00")
    assert res.round_off == Decimal("0.40")
    assert res.gst_breakup == {"cgst": "90.00", "sgst": "90.00"}
    assert len(res.line_items) == 1
    assert res.token_usage["total_tokens"] == 310
    assert res.cost_inr > 0.0

    # Schema repair + safe fallback when ValidationError persists
    class _BrokenVisionLLM:
        def analyze_policy_compliance(self, **kwargs: Any) -> PolicyAnalysisOutput:
            del kwargs
            return PolicyAnalysisOutput()

        def synthesize_audit(self, **kwargs: Any) -> AuditSynthesisOutput:
            return DeterministicFallbackLLMProvider().synthesize_audit(**kwargs)

        def extract_receipt_vision(self, **kwargs: Any) -> VisionOcrOutput:
            del kwargs
            raise ValidationError.from_exception_data("VisionOcrOutput", [])

    resilient_broken = ResilientLLMProvider(
        primary=_BrokenVisionLLM(),
        primary_model="gpt-4o-mini",
        settings=Settings(app_env="test", llm_provider="openai"),
    )
    fallback_vis = resilient_broken.extract_receipt_vision(images_png=[b"img"], filename="x.png")
    assert fallback_vis.used_fallback is True
    assert fallback_vis.model_used == "fallback"


def test_compute_totals_supports_discount_round_off_and_tax_inclusive() -> None:
    out_disc = compute_totals(
        ComputeTotalsIn(
            subtotal=Decimal("900.00"),
            tax_amount=Decimal("162.00"),
            total_amount=Decimal("1062.00"),
            discount=Decimal("100.00"),
            currency="INR",
            line_items=[
                LineItemCalcIn(quantity=Decimal("2"), unit_price=Decimal("500.00"), amount=Decimal("1000.00"))
            ],
            math_tolerance=Decimal("1.00"),
        )
    )
    assert out_disc.line_items_match is True
    assert out_disc.totals_match is True

    out_round = compute_totals(
        ComputeTotalsIn(
            subtotal=Decimal("500.00"),
            tax_amount=Decimal("89.70"),
            round_off=Decimal("0.30"),
            total_amount=Decimal("590.00"),
            currency="INR",
            math_tolerance=Decimal("1.00"),
        )
    )
    assert out_round.totals_match is True

    out_incl = compute_totals(
        ComputeTotalsIn(
            subtotal=Decimal("500.00"),
            tax_amount=Decimal("76.27"),
            total_amount=Decimal("500.00"),
            allow_tax_inclusive=True,
            currency="INR",
            math_tolerance=Decimal("1.00"),
        )
    )
    assert out_incl.totals_match is True
    assert out_incl.tax_inclusive_detected is True


def test_watermark_document_escalates_claim_end_to_end(offline_app: FastAPI) -> None:
    from backend.app.schemas.auth import UserRegisterIn
    from backend.app.services.auth_service import AuthService

    with offline_app.state.session_factory() as db:
        AuthService.create_user(
            db,
            payload=UserRegisterIn(
                email="wm.employee@example.com",
                full_name="WM Employee",
                password="StrongPass123!",
                role=UserRole.EMPLOYEE,
            ),
            allow_privileged_roles=True,
        )
        AuthService.create_user(
            db,
            payload=UserRegisterIn(
                email="wm.reviewer@example.com",
                full_name="WM Reviewer",
                password="StrongPass123!",
                role=UserRole.REVIEWER,
            ),
            allow_privileged_roles=True,
        )

    # Wire real HybridOcrAdapter in offline text mode so watermark detection executes live
    offline_app.state.orchestrator.runtime.ocr = HybridOcrAdapter(mode="text_only")

    with TestClient(offline_app) as client:
        emp_hdrs = login_headers(client, "wm.employee@example.com", "StrongPass123!")
        rev_hdrs = login_headers(client, "wm.reviewer@example.com", "StrongPass123!")

        c = client.post(
            "/api/v1/claims",
            headers=emp_hdrs,
            json={
                "vendor_name": "Sample Hotel",
                "invoice_number": "SMP-10",
                "invoice_date": "2026-12-01",
                "currency": "INR",
                "subtotal": "1000.00",
                "tax_amount": "120.00",
                "total_amount": "1120.00",
                "category": "lodging",
                "enqueue_processing": False,
            },
        ).json()
        sample_txt = (
            b"Vendor: Sample Hotel\n"
            b"Invoice Number: SMP-10\n"
            b"Invoice Date: 2026-12-01\n"
            b"Total: 1120.00\n"
            b"SPECIMEN COPY - NOT VALID FOR PAYMENT\n"
        )
        assert (
            client.post(
                f"/api/v1/claims/{c['id']}/documents",
                headers=emp_hdrs,
                files={"file": ("sample.txt", sample_txt, "text/plain")},
            ).status_code
            == 201
        )
        proc = client.post(f"/api/v1/claims/{c['id']}/process", headers=emp_hdrs)
        assert proc.status_code == 200
        assert proc.json()["status"] == "escalated"
        assert proc.json()["risk_level"] == "critical"

        findings = client.get(f"/api/v1/claims/{c['id']}/findings", headers=rev_hdrs).json()
        assert any(f["rule_code"] == "INVALID_DOCUMENT_STATUS" for f in findings)
