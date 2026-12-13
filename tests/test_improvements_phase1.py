"""Phase 1 tests: pre-OCR duplicate short-circuit, 256-bit dHash, and altered-copy intelligence."""

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.agents.duplicate_agent import run_duplicate_agent
from backend.app.agents.tools import SearchFingerprintsIn, search_fingerprints
from backend.app.core.config import Settings
from backend.app.core.security import hash_password
from backend.app.db.base import Base
from backend.app.db.models import Claim, ClaimDocument, User
from backend.app.schemas.common import ClaimStatus, DocumentType, UserRole
from backend.app.utils.image_hash import compute_image_dhash, dhash_hamming_distance
from tests.conftest import login_headers


def _make_receipt_png_bytes(
    text_line: str = "INV-101 Total 1200", *, size: tuple[int, int] = (320, 420)
) -> bytes:
    img = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((16, 16, size[0] - 16, 72), fill="black")
    draw.rectangle((24, 110, size[0] - 24, 130), fill="#444444")
    draw.rectangle((24, 160, size[0] - 80, 178), fill="#666666")
    draw.text((28, 220), text_line, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_resized_jpeg_bytes(
    png_bytes: bytes, *, size: tuple[int, int] = (240, 315), stamp_digit: bool = False
) -> bytes:
    with Image.open(io.BytesIO(png_bytes)) as img:
        copy_img = img.copy()
        if stamp_digit:
            draw = ImageDraw.Draw(copy_img)
            draw.text((28, 220), "4400", fill="black")
        resized = copy_img.resize(size, Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        resized.convert("RGB").save(buf, format="JPEG", quality=82)
        return buf.getvalue()


def test_compute_image_dhash_similarity_and_pdf_render() -> None:
    orig = _make_receipt_png_bytes("INV-101 Total 1200", size=(320, 420))
    resized = _make_resized_jpeg_bytes(orig, size=(240, 315))

    # Draw a starkly different layout for a distinct receipt
    diff_img = Image.new("RGB", (320, 420), color="white")
    draw = ImageDraw.Draw(diff_img)
    for y in range(20, 400, 40):
        draw.line((20, y, 300, y), fill="black", width=8)
    buf = io.BytesIO()
    diff_img.save(buf, format="PNG")
    distinct = buf.getvalue()

    h_orig = compute_image_dhash(orig, "bill.png")
    h_resized = compute_image_dhash(resized, "bill.jpg")
    h_distinct = compute_image_dhash(distinct, "other.png")

    assert h_orig is not None and len(h_orig) == 64
    assert h_resized is not None and len(h_resized) == 64
    assert h_distinct is not None and len(h_distinct) == 64

    dist_same_layout = dhash_hamming_distance(h_orig, h_resized)
    dist_different = dhash_hamming_distance(h_orig, h_distinct)
    assert dist_same_layout is not None and dist_same_layout <= 12
    assert dist_different is not None and dist_different > 12

    # Valid single-page PDF produced by Pillow converts via pymupdf for dHash
    pdf_buf = io.BytesIO()
    Image.open(io.BytesIO(orig)).save(pdf_buf, format="PDF")
    h_pdf = compute_image_dhash(pdf_buf.getvalue(), "bill.pdf")
    assert h_pdf is not None and len(h_pdf) == 64


def test_duplicate_agent_detects_altered_copy_and_perceptual_image_match() -> None:
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    orig_bytes = _make_receipt_png_bytes("INV-770 Total 400")
    edited_bytes = _make_resized_jpeg_bytes(orig_bytes, size=(280, 368), stamp_digit=True)
    h_orig = compute_image_dhash(orig_bytes, "ticket1.png")
    h_edit = compute_image_dhash(edited_bytes, "ticket2.png")
    assert h_orig and h_edit

    with SessionLocal() as db:
        emp = User(
            id=uuid.uuid4(),
            email="dup.tester@example.com",
            full_name="Dup Tester",
            role=UserRole.EMPLOYEE,
            password_hash=hash_password("StrongPass123!"),
            is_active=True,
        )
        db.add(emp)
        db.flush()

        prior = Claim(
            id=uuid.uuid4(),
            claim_number="CLM-DUP-1",
            submitter_id=emp.id,
            status=ClaimStatus.COMPLIANT,
            vendor_name="Deccan Travels Pvt Ltd",
            invoice_number="INV-00770",
            invoice_date=date(2026, 12, 1),
            currency="INR",
            subtotal=Decimal("400.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("400.00"),
            category="travel",
        )
        db.add(prior)
        db.flush()
        db.add(
            ClaimDocument(
                claim_id=prior.id,
                filename="ticket1.png",
                content_type="image/png",
                size_bytes=len(orig_bytes),
                sha256_checksum=hashlib.sha256(orig_bytes).hexdigest(),
                image_dhash=h_orig,
                storage_key="claims/prior/ticket1.png",
                document_type=DocumentType.INVOICE,
            )
        )
        db.commit()

        # 1) Same vendor (with differing legal suffix) & same invoice # key, altered amount
        altered = Claim(
            id=uuid.uuid4(),
            claim_number="CLM-DUP-2",
            submitter_id=emp.id,
            status=ClaimStatus.PROCESSING,
            vendor_name="Deccan Travels",
            invoice_number="INV-770",
            invoice_date=date(2026, 12, 1),
            currency="INR",
            subtotal=Decimal("4400.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("4400.00"),
            category="travel",
        )
        db.add(altered)
        db.commit()

        altered_findings = run_duplicate_agent(
            db,
            claim_ctx={
                "claim_id": str(altered.id),
                "submitter_id": str(emp.id),
                "vendor_name": altered.vendor_name,
                "invoice_number": altered.invoice_number,
                "invoice_date": "2026-12-01",
                "total_amount": "4400.00",
                "currency": "INR",
                "document_dhashes": [h_edit],
            },
            settings=Settings(app_env="test"),
        )
        assert altered_findings[0]["rule_code"] == "SAME_INVOICE_ALTERED_COPY"
        assert altered_findings[0]["severity"] == "critical"
        assert len(altered_findings[0]["structured_output"]["differences"]) == 4

        # 2) Different vendor/invoice text, but visually near-identical bill photo with altered amount
        visual_dup = Claim(
            id=uuid.uuid4(),
            claim_number="CLM-DUP-3",
            submitter_id=emp.id,
            status=ClaimStatus.PROCESSING,
            vendor_name="Unknown Cab Co",
            invoice_number="ALT-991",
            invoice_date=date(2026, 12, 2),
            currency="INR",
            subtotal=Decimal("4400.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("4400.00"),
            category="travel",
        )
        db.add(visual_dup)
        db.commit()

        res = search_fingerprints(
            db,
            SearchFingerprintsIn(
                claim_id=visual_dup.id,
                submitter_id=emp.id,
                vendor_name=visual_dup.vendor_name,
                invoice_number=visual_dup.invoice_number,
                invoice_date=date(2026, 12, 2),
                total_amount=Decimal("4400.00"),
                currency="INR",
                document_dhashes=[h_edit],
            ),
        )
        assert any(m.match_type == "perceptual_hash" and m.image_distance is not None for m in res.matches)
        visual_findings = run_duplicate_agent(
            db,
            claim_ctx={
                "claim_id": str(visual_dup.id),
                "submitter_id": str(emp.id),
                "vendor_name": visual_dup.vendor_name,
                "invoice_number": visual_dup.invoice_number,
                "invoice_date": "2026-12-02",
                "total_amount": "4400.00",
                "currency": "INR",
                "document_dhashes": [h_edit],
            },
            settings=Settings(app_env="test"),
        )
        assert visual_findings[0]["rule_code"] == "ALTERED_IMAGE_DUPLICATE"
        assert visual_findings[0]["severity"] == "critical"


def test_precheck_skips_ocr_and_llm_for_known_duplicate_document(
    offline_app: FastAPI,
    fake_ocr,
    fake_llm,
) -> None:
    from backend.app.db.models import User as OrmUser
    from backend.app.schemas.auth import UserRegisterIn
    from backend.app.services.auth_service import AuthService

    with offline_app.state.session_factory() as db:
        emp1: OrmUser = AuthService.create_user(
            db,
            payload=UserRegisterIn(
                email="precheck1@example.com",
                full_name="Precheck One",
                password="StrongPass123!",
                role=UserRole.EMPLOYEE,
            ),
            allow_privileged_roles=True,
        )
        assert emp1.is_active

    with TestClient(offline_app) as client:
        hdrs = login_headers(client, "precheck1@example.com", "StrongPass123!")
        bill_bytes = _make_receipt_png_bytes("PRECHECK-001 Total 500")

        c1 = client.post(
            "/api/v1/claims",
            headers=hdrs,
            json={
                "vendor_name": "Metro Bistro",
                "invoice_number": "MB-01",
                "invoice_date": "2026-12-01",
                "currency": "USD",
                "subtotal": "50.00",
                "tax_amount": "0.00",
                "total_amount": "50.00",
                "category": "meals",
                "enqueue_processing": False,
            },
        ).json()
        assert (
            client.post(
                f"/api/v1/claims/{c1['id']}/documents",
                headers=hdrs,
                files={"file": ("bill1.png", bill_bytes, "image/png")},
            ).status_code
            == 201
        )
        p1 = client.post(f"/api/v1/claims/{c1['id']}/process", headers=hdrs)
        assert p1.status_code == 200
        assert len(fake_ocr.calls) == 1
        assert len(fake_llm.analyze_calls) == 1

        # Second claim uploads exact same bytes with changed form fields -> precheck short-circuits
        c2 = client.post(
            "/api/v1/claims",
            headers=hdrs,
            json={
                "vendor_name": "Totally Different Cafe",
                "invoice_number": "DIFF-99",
                "invoice_date": "2026-12-05",
                "currency": "USD",
                "subtotal": "50.00",
                "tax_amount": "0.00",
                "total_amount": "50.00",
                "category": "meals",
                "enqueue_processing": False,
            },
        ).json()
        doc2 = client.post(
            f"/api/v1/claims/{c2['id']}/documents",
            headers=hdrs,
            files={"file": ("bill2.png", bill_bytes, "image/png")},
        )
        assert doc2.status_code == 201
        assert len(doc2.json()["image_dhash"]) == 64

        p2 = client.post(f"/api/v1/claims/{c2['id']}/process", headers=hdrs)
        assert p2.status_code == 200
        p2_body = p2.json()
        assert p2_body["status"] == "escalated"
        assert p2_body["risk_level"] == "critical"
        assert {step["node"] for step in p2_body["trace"]} == {
            "retrieve_documents",
            "precheck_duplicate",
            "precheck_short_circuit",
        }
        # Neither OCR nor LLM ran for the duplicate claim!
        assert len(fake_ocr.calls) == 1
        assert len(fake_llm.analyze_calls) == 1
