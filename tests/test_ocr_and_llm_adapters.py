"""Unit tests for OCR extraction adapters, fallback LLM provider, and synthesis consistency guard."""

from __future__ import annotations

from typing import Any

from backend.app.adapters.llm import (
    AuditSynthesisOutput,
    DeterministicFallbackLLMProvider,
    PolicyAnalysisOutput,
)
from backend.app.adapters.ocr import HybridOcrAdapter, parse_invoice_fields
from backend.app.agents.synthesis_agent import run_synthesis_agent
from backend.app.schemas.common import AgentType, ClaimStatus, FindingSeverity, RiskLevel
from backend.app.schemas.policy import PolicySearchHitOut


def test_parse_invoice_fields_and_text_ocr() -> None:
    text = (
        "Vendor: Hilton Garden Inn\n"
        "Invoice Number: HGI-8821\n"
        "Invoice Date: 2026-12-01\n"
        "Currency: USD\n"
        "Subtotal: $180.00\n"
        "Tax Amount: $18.00\n"
        "Grand Total: $198.00\n"
        "Category: Lodging\n"
    )
    adapter = HybridOcrAdapter(mode="auto")
    res = adapter.extract_document(
        filename="receipt.txt",
        content_type="text/plain",
        data=text.encode("utf-8"),
    )
    assert res.confidence >= 0.9
    assert res.engine == "plain_text"
    assert res.extracted_fields == {
        "vendor_name": "Hilton Garden Inn",
        "invoice_number": "HGI-8821",
        "invoice_date": "2026-12-01",
        "currency": "USD",
        "subtotal": "180.00",
        "tax_amount": "18.00",
        "total_amount": "198.00",
        "category": "lodging",
    }


def test_ocr_handles_corrupt_pdf_and_unavailable_image_ocr() -> None:
    adapter = HybridOcrAdapter(mode="text_only")
    img_res = adapter.extract_document(
        filename="scan.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\nfake",
    )
    assert img_res.confidence < 0.5
    assert img_res.warnings

    pdf_res = adapter.extract_document(
        filename="broken.pdf",
        content_type="application/pdf",
        data=b"not-a-valid-pdf",
    )
    assert pdf_res.confidence < 0.5
    assert pdf_res.engine == "pypdf_error"
    assert parse_invoice_fields("   ") == {}


def test_fallback_llm_detects_prohibited_keywords_and_text_caps() -> None:
    llm = DeterministicFallbackLLMProvider()
    hit = PolicySearchHitOut(
        chunk_id="00000000-0000-0000-0000-000000000001",
        policy_id="00000000-0000-0000-0000-000000000002",
        policy_title="Meals Policy",
        version="v1.0",
        category="meals",
        effective_date="2026-01-01",
        section="2.1 Daily Meal Cap",
        page_number=2,
        score=0.91,
        content="Daily business meal limit is 75 USD per day; alcohol is not reimbursable.",
    )
    out = llm.analyze_policy_compliance(
        claim_context={
            "total_amount": "110.00",
            "description": "Team dinner with alcohol beverages",
            "line_items": [],
        },
        retrieved_chunks=[hit],
        active_rules=[],
    )
    codes = {f.rule_code for f in out.findings}
    assert "PROHIBITED_ALCOHOL" in codes
    assert "POLICY_TEXT_CAP_EXCEEDED" in codes
    assert all(f.citations for f in out.findings)


class _OptimisticStubLLM:
    """Stub LLM that tries to mark every claim compliant to test synthesis rule-consistency guard."""

    def analyze_policy_compliance(self, **kwargs: Any) -> PolicyAnalysisOutput:
        del kwargs
        return PolicyAnalysisOutput(findings=[])

    def synthesize_audit(self, **kwargs: Any) -> AuditSynthesisOutput:
        del kwargs
        return AuditSynthesisOutput(
            recommended_status=ClaimStatus.COMPLIANT,
            risk_level=RiskLevel.LOW,
            summary="Looks compliant.",
            has_rule_conflict=False,
        )


def test_synthesis_consistency_guard_overrides_optimistic_llm() -> None:
    stub = _OptimisticStubLLM()

    # Deterministic violation overrides COMPLIANT -> NON_COMPLIANT
    syn_viol, _ = run_synthesis_agent(
        claim_ctx={"claim_id": "1"},
        findings=[
            {
                "agent_type": AgentType.VALIDATION.value,
                "severity": FindingSeverity.VIOLATION.value,
                "rule_code": "TOTAL_RECALCULATION_MISMATCH",
                "title": "Math error",
                "explanation": "Subtotal + tax mismatch",
                "citations": [],
            }
        ],
        llm=stub,
    )
    assert syn_viol.recommended_status == ClaimStatus.NON_COMPLIANT
    assert syn_viol.has_rule_conflict is True

    # Exact duplicate CRITICAL finding overrides COMPLIANT -> ESCALATED
    syn_dup, _ = run_synthesis_agent(
        claim_ctx={"claim_id": "1"},
        findings=[
            {
                "agent_type": AgentType.DUPLICATE.value,
                "severity": FindingSeverity.CRITICAL.value,
                "rule_code": "EXACT_DUPLICATE_CLAIM",
                "title": "Exact duplicate",
                "explanation": "Duplicate invoice",
                "citations": [],
            }
        ],
        llm=stub,
    )
    assert syn_dup.recommended_status == ClaimStatus.ESCALATED
    assert syn_dup.risk_level == RiskLevel.CRITICAL
    assert syn_dup.has_rule_conflict is True
