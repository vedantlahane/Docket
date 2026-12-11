"""Unit and Hypothesis property tests for all 7 B3 tools, FX math, validation, and duplicate detection."""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.adapters.embeddings import LocalHashEmbeddingProvider
from backend.app.adapters.ocr import HybridOcrAdapter
from backend.app.adapters.storage import LocalObjectStorage
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.duplicate_agent import run_duplicate_agent
from backend.app.agents.fx import STATIC_FX_VERSION, convert_currency, get_fx_rate
from backend.app.agents.tools import (
    ComputeTotalsIn,
    FetchFromS3In,
    LineItemCalcIn,
    LookupRulesIn,
    OcrExtractIn,
    RetrievePolicyIn,
    SearchFingerprintsIn,
    VerifyCitationIn,
    compute_totals,
    fetch_from_s3,
    lookup_rules,
    ocr_extract,
    retrieve_policy,
    search_fingerprints,
    verify_citation,
)
from backend.app.agents.validation_agent import run_validation_agent
from backend.app.core.config import Settings
from backend.app.core.exceptions import DomainValidationError, TransientProcessingError
from backend.app.core.security import hash_password
from backend.app.db.base import Base
from backend.app.db.models import Claim, ClaimDocument, FxRate, Policy, PolicyRule, User
from backend.app.schemas.common import ClaimStatus, DocumentType, PolicyStatus, UserRole
from backend.app.schemas.policy import PolicyChunkIn
from backend.app.services.claim_service import compute_claim_fingerprint
from backend.app.services.policy_service import PolicyService


def _make_memory_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _seed_user(db, *, email: str, role: UserRole = UserRole.EMPLOYEE) -> User:
    u = User(
        id=uuid.uuid4(),
        email=email,
        full_name=email.split("@")[0],
        role=role,
        password_hash=hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(u)
    db.commit()
    return u


def test_tool_fetch_from_s3_and_timeout(tmp_path) -> None:
    storage = LocalObjectStorage(base_dir=tmp_path / "s3")
    storage.put_object(key="claims/test/doc.txt", data=b"hello invoice", content_type="text/plain")
    out = fetch_from_s3(storage, FetchFromS3In(storage_key="claims/test/doc.txt"))
    assert out.size_bytes == 13
    assert out.data == b"hello invoice"

    class _SlowStorage(LocalObjectStorage):
        def get_object(self, key: str) -> bytes:
            time.sleep(0.25)
            return super().get_object(key)

    slow = _SlowStorage(base_dir=tmp_path / "s3")
    with pytest.raises(TransientProcessingError, match="exceeded timeout"):
        fetch_from_s3(slow, FetchFromS3In(storage_key="claims/test/doc.txt", timeout_seconds=0.05))


def test_tool_ocr_extract_and_timeout() -> None:
    ocr = HybridOcrAdapter(mode="text_only")
    res = ocr_extract(
        ocr,
        OcrExtractIn(
            filename="receipt.txt",
            content_type="text/plain",
            data=b"Vendor: Bistro\nInvoice Date: 2026-12-01\nCurrency: INR\nTotal: 420.00\n",
        ),
    )
    assert res.confidence >= 0.9
    assert res.extracted_fields["vendor_name"] == "Bistro"
    assert res.extracted_fields["currency"] == "INR"

    class _SlowOcr(HybridOcrAdapter):
        def extract_document(self, *, filename: str, content_type: str, data: bytes):
            time.sleep(0.2)
            return super().extract_document(filename=filename, content_type=content_type, data=data)

    with pytest.raises(TransientProcessingError, match="exceeded timeout"):
        ocr_extract(
            _SlowOcr(mode="text_only"),
            OcrExtractIn(
                filename="slow.txt",
                content_type="text/plain",
                data=b"Total: 10.00",
                timeout_seconds=0.05,
            ),
        )


def test_static_fx_and_db_override_conversion() -> None:
    rate = get_fx_rate("USD", "INR")
    assert rate == Decimal("84.500000")
    conv = convert_currency(Decimal("100.00"), "USD", "INR")
    assert conv.target_amount == Decimal("8450.00")
    assert conv.version == STATIC_FX_VERSION

    SessionLocal = _make_memory_session()
    with SessionLocal() as db:
        db.add(
            FxRate(
                base_currency="USD",
                quote_currency="INR",
                rate=Decimal("85.500000"),
                version="2026-Q4",
                effective_date=date(2026, 10, 1),
            )
        )
        db.commit()
        db_conv = convert_currency(Decimal("10.00"), "USD", "INR", db=db)
        assert db_conv.rate == Decimal("85.500000")
        assert db_conv.target_amount == Decimal("855.00")

    with pytest.raises(DomainValidationError):
        convert_currency(Decimal("10.00"), "XYZ", "INR")


@given(
    items=st.lists(
        st.tuples(
            st.decimals(min_value="1", max_value="5", places=0),
            st.decimals(min_value="0.50", max_value="500.00", places=2),
        ),
        min_size=1,
        max_size=8,
    ),
    tax_rate=st.decimals(min_value="0.00", max_value="0.28", places=2),
)
@hyp_settings(max_examples=40, deadline=None)
def test_property_compute_totals_decimal_exactness(
    items: list[tuple[Decimal, Decimal]],
    tax_rate: Decimal,
) -> None:
    line_inputs: list[LineItemCalcIn] = []
    subtotal = Decimal("0.00")
    for qty, price in items:
        amt = (qty * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        line_inputs.append(LineItemCalcIn(quantity=qty, unit_price=price, amount=amt))
        subtotal += amt
    tax = (subtotal * tax_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = (subtotal + tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    res = compute_totals(
        ComputeTotalsIn(
            subtotal=subtotal,
            tax_amount=tax,
            total_amount=total,
            currency="USD",
            target_fx_currency="INR",
            line_items=line_inputs,
        )
    )
    assert res.line_items_match is True
    assert res.totals_match is True
    assert res.computed_total == total
    assert res.fx_converted_total == (total * Decimal("84.500000")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


@given(
    amount=st.decimals(min_value="0.01", max_value="25000.00", places=2),
    src=st.sampled_from(["INR", "USD", "EUR", "GBP", "SGD", "AED", "CAD", "AUD"]),
    dst=st.sampled_from(["INR", "USD", "EUR", "GBP"]),
)
@hyp_settings(max_examples=40, deadline=None)
def test_property_fx_conversion_invariants(amount: Decimal, src: str, dst: str) -> None:
    res = convert_currency(amount, src, dst)
    assert res.target_amount >= Decimal("0.00")
    assert res.rate > Decimal("0")
    if src == dst:
        assert res.rate == Decimal("1.000000")
        assert res.target_amount == amount


def test_tool_lookup_rules_fx_and_validation_agent_whitelists_and_dates() -> None:
    SessionLocal = _make_memory_session()
    with SessionLocal() as db:
        _seed_user(db, email="admin@example.com", role=UserRole.ADMIN)
        # Verified historical rule effective Jan 1, 2026 in USD ($75 max)
        db.add(
            PolicyRule(
                rule_code="MEALS_USD_75",
                name="Meals Cap",
                category="meals",
                max_amount=Decimal("75.00"),
                currency="USD",
                requires_receipt_over=Decimal("25.00"),
                approval_role_required=UserRole.REVIEWER,
                effective_date=date(2026, 1, 1),
                is_verified=True,
                is_active=True,
            )
        )
        # Unverified future rule must be excluded on 2026-12-01
        db.add(
            PolicyRule(
                rule_code="MEALS_FUTURE",
                name="Future Meals Cap",
                category="meals",
                max_amount=Decimal("100.00"),
                currency="USD",
                effective_date=date(2027, 1, 1),
                is_verified=True,
                is_active=True,
            )
        )
        db.commit()

        rules_inr = lookup_rules(
            db,
            LookupRulesIn(
                category="meals",
                as_of_date=date(2026, 12, 1),
                claim_currency="INR",
                verified_only=True,
            ),
        )
        assert len(rules_inr.rules) == 1
        assert rules_inr.rules[0].converted_max_amount == Decimal("6337.50")  # 75 * 84.5

        # Validation agent catches unsupported currency, invalid category, future/stale dates, line item math
        findings = run_validation_agent(
            db,
            claim_ctx={
                "vendor_name": "Bad Co",
                "invoice_date": (date.today() + timedelta(days=10)).isoformat(),
                "currency": "BTC",
                "category": "crypto_gambling",
                "subtotal": "100.00",
                "tax_amount": "10.00",
                "total_amount": "110.00",
                "line_items": [{"quantity": "2", "unit_price": "40.00", "amount": "100.00"}],
            },
            documents_count=1,
            settings=Settings(app_env="test"),
        )
        codes = {f["rule_code"] for f in findings}
        assert {
            "UNSUPPORTED_CURRENCY",
            "INVALID_CATEGORY",
            "LINE_ITEM_MATH_MISMATCH",
            "FUTURE_INVOICE_DATE",
        }.issubset(codes)

        # Validation agent flags stale invoice date and INR over-cap breach
        stale_findings = run_validation_agent(
            db,
            claim_ctx={
                "vendor_name": "Taj",
                "invoice_date": (date.today() - timedelta(days=150)).isoformat(),
                "currency": "INR",
                "category": "meals",
                "subtotal": "6500.00",
                "tax_amount": "500.00",
                "total_amount": "7000.00",
                "line_items": [],
            },
            documents_count=1,
            settings=Settings(app_env="test"),
        )
        stale_codes = {f["rule_code"] for f in stale_findings}
        assert {"STALE_INVOICE_DATE", "MEALS_USD_75"}.issubset(stale_codes)


def test_tool_search_fingerprints_and_duplicate_agent_cross_employee_doc_hash_fuzzy() -> None:
    SessionLocal = _make_memory_session()
    with SessionLocal() as db:
        emp_a = _seed_user(db, email="emp.a@example.com")
        emp_b = _seed_user(db, email="emp.b@example.com")

        doc_hash = hashlib.sha256(b"identical-pdf-bytes").hexdigest()
        fp_prior = compute_claim_fingerprint(
            vendor_name="Marriott Marquis",
            total_amount=Decimal("220.00"),
            invoice_date=date(2026, 12, 1),
            invoice_number="MM-100",
        )
        prior_claim = Claim(
            id=uuid.uuid4(),
            claim_number="CLM-PRIOR-1",
            submitter_id=emp_a.id,
            status=ClaimStatus.COMPLIANT,
            vendor_name="Marriott Marquis",
            invoice_number="MM-100",
            invoice_date=date(2026, 12, 1),
            currency="USD",
            subtotal=Decimal("200.00"),
            tax_amount=Decimal("20.00"),
            total_amount=Decimal("220.00"),
            category="lodging",
            fingerprint=fp_prior,
        )
        db.add(prior_claim)
        db.flush()
        db.add(
            ClaimDocument(
                claim_id=prior_claim.id,
                filename="folio.pdf",
                content_type="application/pdf",
                size_bytes=120,
                sha256_checksum=doc_hash,
                storage_key="claims/prior/folio.pdf",
                document_type=DocumentType.INVOICE,
            )
        )
        db.commit()

        # 1) Cross-employee identical doc hash match even with altered vendor/invoice fields
        cur_doc_claim = Claim(
            id=uuid.uuid4(),
            claim_number="CLM-CUR-HASH",
            submitter_id=emp_b.id,
            status=ClaimStatus.PROCESSING,
            vendor_name="Different Vendor Name",
            invoice_number="OTHER-999",
            invoice_date=date(2026, 12, 5),
            currency="USD",
            subtotal=Decimal("200.00"),
            tax_amount=Decimal("20.00"),
            total_amount=Decimal("220.00"),
            category="lodging",
        )
        db.add(cur_doc_claim)
        db.commit()

        hash_findings = run_duplicate_agent(
            db,
            claim_ctx={
                "claim_id": str(cur_doc_claim.id),
                "submitter_id": str(emp_b.id),
                "vendor_name": cur_doc_claim.vendor_name,
                "invoice_number": cur_doc_claim.invoice_number,
                "invoice_date": "2026-12-05",
                "total_amount": "220.00",
                "currency": "USD",
                "document_checksums": [doc_hash],
            },
            settings=Settings(app_env="test"),
        )
        assert hash_findings[0]["rule_code"] == "DOCUMENT_HASH_DUPLICATE"
        assert hash_findings[0]["severity"] == "critical"
        assert hash_findings[0]["structured_output"]["cross_employee"] is True
        assert len(hash_findings[0]["structured_output"]["differences"]) == 4

        # 2) Cross-employee fuzzy match with vendor typo & nearby date/amount
        cur_fuzzy = Claim(
            id=uuid.uuid4(),
            claim_number="CLM-CUR-FUZZY",
            submitter_id=emp_b.id,
            status=ClaimStatus.PROCESSING,
            vendor_name="Mariott Marquiis",
            invoice_number="MM-100X",
            invoice_date=date(2026, 12, 3),
            currency="USD",
            subtotal=Decimal("199.00"),
            tax_amount=Decimal("20.50"),
            total_amount=Decimal("219.50"),
            category="lodging",
        )
        db.add(cur_fuzzy)
        db.commit()

        fp_res = search_fingerprints(
            db,
            SearchFingerprintsIn(
                claim_id=cur_fuzzy.id,
                submitter_id=emp_b.id,
                vendor_name=cur_fuzzy.vendor_name,
                invoice_number=cur_fuzzy.invoice_number,
                invoice_date=date(2026, 12, 3),
                total_amount=Decimal("219.50"),
                currency="USD",
            ),
        )
        assert any(m.match_type == "fuzzy" and m.cross_employee for m in fp_res.matches)

        fuzzy_findings = run_duplicate_agent(
            db,
            claim_ctx={
                "claim_id": str(cur_fuzzy.id),
                "submitter_id": str(emp_b.id),
                "vendor_name": cur_fuzzy.vendor_name,
                "invoice_number": cur_fuzzy.invoice_number,
                "invoice_date": "2026-12-03",
                "total_amount": "219.50",
                "currency": "USD",
            },
            settings=Settings(app_env="test"),
        )
        assert fuzzy_findings[0]["rule_code"] == "CROSS_EMPLOYEE_FUZZY_DUPLICATE"
        assert fuzzy_findings[0]["severity"] == "violation"


def test_tools_retrieve_policy_and_verify_citation(tmp_path) -> None:
    SessionLocal = _make_memory_session()
    embedder = LocalHashEmbeddingProvider(dimension=384)
    index_path = tmp_path / "faiss" / "policies.index"
    store = FaissPolicyVectorStore(index_path=index_path, dimension=384)

    with SessionLocal() as db:
        admin = _seed_user(db, email="adm@example.com", role=UserRole.ADMIN)
        pol = Policy(
            id=uuid.uuid4(),
            title="Meals Policy",
            category="meals",
            version="v1.0",
            effective_date=date(2026, 6, 1),
            is_active=True,
            status=PolicyStatus.INDEXED,
            storage_key="policies/meals.md",
            filename="meals.md",
            sha256_checksum="a" * 64,
            uploaded_by=admin.id,
        )
        db.add(pol)
        db.commit()

        chunks = PolicyService.index_policy_chunks(
            db,
            policy_id=pol.id,
            actor=admin,
            chunks_in=[
                PolicyChunkIn(
                    section="2.1 Meal Cap",
                    page_number=2,
                    content="Daily business meal limit is 75 USD per day; alcohol is not reimbursable.",
                )
            ],
            embedder=embedder,
            vector_store=store,
        )
        db.commit()
        chunk_id = str(chunks[0].id)

        res = retrieve_policy(
            db,
            embedder=embedder,
            vector_store=store,
            payload=RetrievePolicyIn(
                query="daily business meal limit alcohol",
                category="meals",
                effective_on=date(2026, 12, 1),
                min_similarity_score=0.05,
            ),
        )
        assert len(res.hits) == 1

        ok = verify_citation(
            VerifyCitationIn(
                policy_id=str(pol.id),
                version="v1.0",
                chunk_id=chunk_id,
                cited_span="alcohol   is  not reimbursable.",
                claim_date=date(2026, 12, 1),
            ),
            retrieved_chunks=res.hits,
        )
        assert ok.valid is True
        assert ok.in_force_on_claim_date is True

        # Hallucinated span not verbatim in chunk fails verification
        hallucinated = verify_citation(
            VerifyCitationIn(
                policy_id=str(pol.id),
                version="v1.0",
                chunk_id=chunk_id,
                cited_span="champagne up to 500 USD is allowed",
                claim_date=date(2026, 12, 1),
            ),
            retrieved_chunks=res.hits,
        )
        assert hallucinated.valid is False
        assert "not found verbatim" in (hallucinated.reason or "").lower()

        # Citation from a policy whose effective_date is AFTER claim_date fails
        future_check = verify_citation(
            VerifyCitationIn(
                policy_id=str(pol.id),
                version="v1.0",
                chunk_id=chunk_id,
                cited_span="75 USD per day",
                claim_date=date(2026, 3, 15),
            ),
            retrieved_chunks=res.hits,
        )
        assert future_check.valid is False
        assert future_check.in_force_on_claim_date is False
