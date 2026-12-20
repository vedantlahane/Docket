"""Real-dataset benchmark evaluation over sample_data PDFs and PNG receipts."""

from __future__ import annotations

import csv
import tempfile
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.app.adapters.embeddings import LocalHashEmbeddingProvider
from backend.app.adapters.ocr import HybridOcrAdapter
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.tools import RetrievePolicyIn, retrieve_policy
from backend.app.core.security import hash_password
from backend.app.db.base import Base
from backend.app.db.models import Policy, User
from backend.app.db.session import create_db_engine, create_session_factory
from backend.app.ingestion.chunker import chunk_policy_pages
from backend.app.ingestion.extractor import extract_policy_pages
from backend.app.ingestion.rule_extractor import extract_policy_rules
from backend.app.schemas.common import PolicyStatus, UserRole
from backend.app.services.policy_service import PolicyService
from backend.app.utils.image_hash import compute_image_dhash, dhash_hamming_distance


class RealReceiptEvalCase(BaseModel):
    """Benchmark observation for a single real sample receipt image."""

    filename: str
    test_label: str
    ocr_engine: str
    ocr_confidence: float
    dhash_hex_len: int
    extracted_fields: dict[str, Any] = Field(default_factory=dict)


class RealBenchmarkReport(BaseModel):
    """Evaluation metrics across real policy PDF and capstone receipt images."""

    dataset_name: str = "capstone-real"
    policy_pages: int = 0
    policy_chunks: int = 0
    extracted_rules_count: int = 0
    inr_rules_count: int = 0
    policy_hit_at_5: float = 0.0
    policy_mrr: float = 0.0
    receipt_count: int = 0
    dhash_valid_count: int = 0
    near_duplicate_pairs_detected: int = 0
    total_duration_sec: float = 0.0
    receipt_cases: list[RealReceiptEvalCase] = Field(default_factory=list)
    markdown_summary: str = ""


def run_capstone_real_benchmark(
    *,
    sample_dir: Path | None = None,
    ocr_mode: str = "auto",
) -> RealBenchmarkReport:
    """Benchmark Docket policy extraction, hybrid RAG, OCR, and dHash on `sample_data/`."""
    t0 = time.perf_counter()
    root_sample = sample_dir or (Path(__file__).resolve().parents[1] / "sample_data")

    policy_pages_cnt = 0
    policy_chunks_cnt = 0
    extracted_rules_cnt = 0
    inr_rules_cnt = 0
    hit_at_5 = 0.0
    mrr = 0.0

    policy_pdf = root_sample / "Expense_Reimbursement_Policy.pdf"
    if policy_pdf.is_file():
        pdf_bytes = policy_pdf.read_bytes()
        pages = extract_policy_pages(filename=policy_pdf.name, data=pdf_bytes)
        policy_pages_cnt = len(pages)
        chunks = chunk_policy_pages(pages, max_chars=900, overlap_chars=120)
        policy_chunks_cnt = len(chunks)
        rules = extract_policy_rules(
            policy_id=uuid.uuid4(),
            policy_title="Zenith Expense Policy",
            default_category="general",
            chunks=chunks,
        )
        extracted_rules_cnt = len(rules)
        inr_rules_cnt = sum(1 for r in rules if r.currency == "INR")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            engine = create_db_engine(f"sqlite:///{(tmp_path / 'real_eval.db').as_posix()}")
            Base.metadata.create_all(engine)
            SessionLocal = create_session_factory(engine)
            embedder = LocalHashEmbeddingProvider(dimension=384)
            store = FaissPolicyVectorStore(index_path=tmp_path / "policies.index", dimension=384)

            with SessionLocal() as db:
                from backend.app.config_engine.defaults import ensure_default_organization

                ensure_default_organization(db)
                admin = User(
                    id=uuid.uuid4(),
                    email="eval.admin@example.com",
                    full_name="Eval Admin",
                    role=UserRole.ADMIN,
                    password_hash=hash_password("EvalPass123!"),
                    is_active=True,
                )
                db.add(admin)
                db.flush()
                pol = Policy(
                    id=uuid.uuid4(),
                    title="Zenith Expense Policy",
                    category="general",
                    version="1.0",
                    effective_date=date(2026, 11, 1),
                    is_active=True,
                    status=PolicyStatus.UPLOADED,
                    storage_key="policies/eval_zenith.pdf",
                    filename=policy_pdf.name,
                    sha256_checksum="0" * 64,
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

                rag_probes: tuple[tuple[str, str], ...] = (
                    ("alcohol wine beer dinner 7.6", "alcohol"),
                    ("hotel nightly room limit", "hotel"),
                    ("telecom mobile broadband monthly cap", "telecom"),
                    ("cab airport limit 6.5", "airport"),
                )
                hits_ok = 0
                rr_sum = 0.0
                for q_text, expected_kw in rag_probes:
                    res = retrieve_policy(
                        db,
                        embedder=embedder,
                        vector_store=store,
                        payload=RetrievePolicyIn(
                            query=q_text,
                            top_k=5,
                            min_similarity_score=0.0,
                        ),
                    )
                    rank_found: int | None = None
                    for idx, hit in enumerate(res.hits[:5], start=1):
                        if expected_kw in hit.content.lower() or expected_kw in hit.section.lower():
                            rank_found = idx
                            break
                    if rank_found is not None:
                        hits_ok += 1
                        rr_sum += 1.0 / rank_found
                hit_at_5 = round(hits_ok / len(rag_probes), 4)
                mrr = round(rr_sum / len(rag_probes), 4)
            engine.dispose()

    receipt_cases: list[RealReceiptEvalCase] = []
    resolved_ocr_mode: Literal["auto", "hybrid", "tesseract", "text_only"] = "auto"
    if ocr_mode == "hybrid":
        resolved_ocr_mode = "hybrid"
    elif ocr_mode == "tesseract":
        resolved_ocr_mode = "tesseract"
    elif ocr_mode == "text_only":
        resolved_ocr_mode = "text_only"
    ocr = HybridOcrAdapter(mode=resolved_ocr_mode)
    ds_dir = root_sample / "receipt_ocr_capstone_dataset"
    answer_csv = ds_dir / "answer_key.csv"
    if answer_csv.is_file():
        with answer_csv.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                fname = (row.get("filename") or "").strip()
                img_path = ds_dir / fname
                if not img_path.is_file():
                    continue
                img_bytes = img_path.read_bytes()
                dh = compute_image_dhash(img_bytes, fname)
                ocr_res = ocr.extract_document(filename=fname, content_type="image/png", data=img_bytes)
                receipt_cases.append(
                    RealReceiptEvalCase(
                        filename=fname,
                        test_label=(row.get("test_label") or "").strip(),
                        ocr_engine=ocr_res.engine,
                        ocr_confidence=round(float(ocr_res.confidence), 4),
                        dhash_hex_len=len(dh) if dh else 0,
                        extracted_fields=dict(ocr_res.extracted_fields),
                    )
                )

    near_dups = 0
    receipts_dir = root_sample / "receipts"
    if receipts_dir.is_dir():
        hashes: list[tuple[str, str]] = []
        for p in sorted(receipts_dir.glob("*.png")):
            dh = compute_image_dhash(p.read_bytes(), p.name)
            if dh:
                hashes.append((p.name, dh))
        for i in range(len(hashes)):
            for j in range(i + 1, len(hashes)):
                dist = dhash_hamming_distance(hashes[i][1], hashes[j][1])
                if dist is not None and dist <= 12:
                    near_dups += 1

    elapsed = round(time.perf_counter() - t0, 4)
    dhash_valid = sum(1 for c in receipt_cases if c.dhash_hex_len == 64)
    md = (
        "\n".join(
            [
                "# Docket Real-Dataset Benchmark (`capstone-real`)",
                f"- **Policy PDF Pages**: `{policy_pages_cnt}` | **Chunks**: `{policy_chunks_cnt}` | **Rules Extracted**: `{extracted_rules_cnt}` (`{inr_rules_cnt}` INR)",
                f"- **Policy RAG**: `hit@5 = {hit_at_5:.3f}`, `MRR = {mrr:.3f}`",
                f"- **Real Receipts Checked**: `{len(receipt_cases)}` | **Valid 256-bit dHashes**: `{dhash_valid}` | **Near-Dup Pairs (`sample_data/receipts`)**: `{near_dups}`",
                f"- **Total Runtime**: `{elapsed:.3f}s`",
            ]
        )
        + "\n"
    )

    return RealBenchmarkReport(
        policy_pages=policy_pages_cnt,
        policy_chunks=policy_chunks_cnt,
        extracted_rules_count=extracted_rules_cnt,
        inr_rules_count=inr_rules_cnt,
        policy_hit_at_5=hit_at_5,
        policy_mrr=mrr,
        receipt_count=len(receipt_cases),
        dhash_valid_count=dhash_valid,
        near_duplicate_pairs_detected=near_dups,
        total_duration_sec=elapsed,
        receipt_cases=receipt_cases,
        markdown_summary=md,
    )
