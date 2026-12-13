"""Phase 4 tests: INR rule extraction, clause chunking, hybrid RAG retrieval, and real-dataset eval."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.adapters.embeddings import LocalHashEmbeddingProvider
from backend.app.adapters.llm import DeterministicFallbackLLMProvider
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.tools import RetrievePolicyIn, retrieve_policy
from backend.app.core.security import hash_password
from backend.app.db.base import Base
from backend.app.db.models import Policy, User
from backend.app.ingestion.chunker import chunk_policy_pages
from backend.app.ingestion.extractor import ExtractedPage
from backend.app.ingestion.rule_extractor import extract_policy_rules
from backend.app.schemas.common import PolicyStatus, UserRole
from backend.app.schemas.policy import PolicySearchHitOut
from backend.app.services.policy_service import PolicyService
from eval.real_dataset import run_capstone_real_benchmark


def test_rule_extractor_parses_inr_rupee_limits_and_new_categories() -> None:
    pages = [
        ExtractedPage(
            page_number=1,
            text=(
                "1. Telecom and Broadband\n"
                "Monthly telecom broadband and mobile reimbursement limit is Rs. 1,500 per month.\n"
                "2. Client Entertainment\n"
                "Client meal allowance is ₹3,000 per head and requires CFO approval over ₹25,000.\n"
                "3. Hotel Tariff\n"
                "Lodging | Tier 1 | cap | ₹4,500\n"
            ),
        )
    ]
    chunks = chunk_policy_pages(pages, max_chars=900, overlap_chars=80)
    rules = extract_policy_rules(
        policy_id=uuid.uuid4(),
        policy_title="India Travel Guide",
        default_category="general",
        chunks=chunks,
    )
    by_cat = {r.category: r for r in rules}
    assert by_cat["telecom"].currency == "INR"
    assert by_cat["telecom"].max_amount == Decimal("1500")
    assert by_cat["client_entertainment"].currency == "INR"
    assert by_cat["client_entertainment"].max_amount == Decimal("3000")
    assert by_cat["client_entertainment"].approval_role_required == UserRole.ADMIN
    assert by_cat["lodging"].currency == "INR"
    assert by_cat["lodging"].max_amount == Decimal("4500")


def test_clause_chunking_and_hybrid_rag_clause_boost(tmp_path: Path) -> None:
    pages = [
        ExtractedPage(
            page_number=1,
            text=(
                "7. Meals & Alcohol\n"
                "7.2\n"
                "Daily meal allowance is Rs. 1,500 for Tier 1 cities.\n"
                "7.6 Alcohol and tobacco items are strictly prohibited and never reimbursed.\n"
            ),
        )
    ]
    chunks = chunk_policy_pages(pages, max_chars=500, overlap_chars=50)
    clauses = {c.metadata_json.get("clause") for c in chunks}
    assert {"7.2", "7.6"}.issubset(clauses)

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    embedder = LocalHashEmbeddingProvider(dimension=384)
    store = FaissPolicyVectorStore(index_path=tmp_path / "hybrid.index", dimension=384)

    with SessionLocal() as db:
        admin = User(
            id=uuid.uuid4(),
            email="rag.admin@example.com",
            full_name="RAG Admin",
            role=UserRole.ADMIN,
            password_hash=hash_password("StrongPass123!"),
            is_active=True,
        )
        db.add(admin)
        db.flush()
        pol = Policy(
            id=uuid.uuid4(),
            title="India Expense Policy",
            category="meals",
            version="v1.0",
            effective_date=date(2026, 1, 1),
            is_active=True,
            status=PolicyStatus.UPLOADED,
            storage_key="policies/india.pdf",
            filename="india.pdf",
            sha256_checksum="b" * 64,
            uploaded_by=admin.id,
        )
        db.add(pol)
        db.commit()

        PolicyService.index_policy_chunks(
            db,
            policy_id=pol.id,
            actor=admin,
            chunks_in=chunks,
            embedder=embedder,
            vector_store=store,
        )
        res = retrieve_policy(
            db,
            embedder=embedder,
            vector_store=store,
            payload=RetrievePolicyIn(query="7.6 alcohol prohibited", category="meals", top_k=2),
        )
        assert len(res.hits) >= 1
        assert "7.6" in res.hits[0].content

        # Fallback LLM handles INR limit checks in retrieved chunks too
        fb = DeterministicFallbackLLMProvider().analyze_policy_compliance(
            claim_context={"category": "meals", "currency": "INR", "total_amount": "2200.00"},
            retrieved_chunks=[
                PolicySearchHitOut(
                    chunk_id=res.hits[0].chunk_id,
                    policy_id=pol.id,
                    policy_title="India Expense Policy",
                    version="v1.0",
                    category="meals",
                    effective_date=date(2026, 1, 1),
                    section="7. Meals",
                    page_number=1,
                    score=0.9,
                    content="Daily meal limit is Rs. 1,500 per day.",
                )
            ],
            active_rules=[],
        )
        assert any(f.rule_code == "POLICY_TEXT_CAP_EXCEEDED" for f in fb.findings)


def test_real_capstone_dataset_benchmark_runs_cleanly() -> None:
    report = run_capstone_real_benchmark(ocr_mode="text_only")
    assert report.policy_pages >= 1
    assert report.policy_chunks >= 10
    assert report.extracted_rules_count >= 1
    assert report.inr_rules_count >= 1
    assert report.policy_hit_at_5 >= 0.75
    assert report.receipt_count == 8
    assert report.dhash_valid_count == 8
