"""C. Policy Intelligence Agent - RAG backed by FAISS and LLM Provider Adapter (Sections 7 & 8)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import LLMProvider
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.schemas.common import AgentType
from backend.app.schemas.policy import PolicySearchHitOut, PolicySearchIn
from backend.app.services.policy_service import PolicyService
from backend.app.services.rule_service import RuleService


def _parse_iso_date(val: Any) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            pass
    return datetime.now(timezone.utc).date()


def _build_policy_query(claim_ctx: dict[str, Any]) -> str:
    parts = [
        f"category {claim_ctx.get('category', '')}",
        f"vendor {claim_ctx.get('vendor_name') or ''}",
        f"amount {claim_ctx.get('total_amount', '')} {claim_ctx.get('currency', 'USD')}",
        str(claim_ctx.get("description") or ""),
    ]
    for item in claim_ctx.get("line_items") or []:
        parts.append(str(item.get("description") or ""))
    return " ".join(p.strip() for p in parts if p and p.strip())


def run_policy_rag_agent(
    db: Session,
    *,
    claim_ctx: dict[str, Any],
    embedder: EmbeddingProvider,
    vector_store: FaissPolicyVectorStore,
    llm: LLMProvider,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Retrieve FAISS policy evidence, query structured rules, and run LLM policy analysis (P1 -> P6)."""
    query_text = _build_policy_query(claim_ctx)
    effective_on = _parse_iso_date(claim_ctx.get("invoice_date"))
    category = (claim_ctx.get("category") or "").strip().lower() or None

    # P2 & P3: Metadata-filtered FAISS similarity search
    primary_hits = PolicyService.search_policies(
        db,
        payload=PolicySearchIn(
            query=query_text,
            top_k=5,
            category=category,
            effective_on=effective_on,
        ),
        embedder=embedder,
        vector_store=vector_store,
    )

    # P4: Broaden fallback search across general policies if category-specific hits are sparse
    hits_by_chunk: dict[str, PolicySearchHitOut] = {str(h.chunk_id): h for h in primary_hits}
    if len(hits_by_chunk) < 2:
        broad_hits = PolicyService.search_policies(
            db,
            payload=PolicySearchIn(
                query=query_text,
                top_k=3,
                category=None,
                effective_on=effective_on,
            ),
            embedder=embedder,
            vector_store=vector_store,
        )
        for hit in broad_hits:
            hits_by_chunk.setdefault(str(hit.chunk_id), hit)

    ranked_hits = sorted(hits_by_chunk.values(), key=lambda h: h.score, reverse=True)[:5]

    # Section 8: Structured rules lookup passed alongside retrieved policy evidence
    active_rules = RuleService.lookup_active_rules(
        db,
        category=category,
        as_of_date=effective_on,
        verified_only=True,
    )
    rules_payload = [
        {
            "rule_code": r.rule_code,
            "name": r.name,
            "category": r.category,
            "max_amount": f"{r.max_amount:.2f}" if r.max_amount is not None else None,
            "currency": r.currency,
            "requires_receipt_over": (
                f"{r.requires_receipt_over:.2f}" if r.requires_receipt_over is not None else None
            ),
            "approval_role_required": r.approval_role_required.value,
        }
        for r in active_rules
    ]

    # P5 & P6: LLM Policy Analysis -> Structured Findings with Source Citations
    analysis = llm.analyze_policy_compliance(
        claim_context=claim_ctx,
        retrieved_chunks=ranked_hits,
        active_rules=rules_payload,
    )

    findings: list[dict[str, Any]] = []
    for item in analysis.findings:
        findings.append(
            {
                "agent_type": AgentType.POLICY_RAG.value,
                "severity": item.severity.value,
                "rule_code": item.rule_code,
                "title": item.title,
                "explanation": item.explanation,
                "citations": [c.model_dump(mode="json") for c in item.citations],
                "structured_output": {
                    "retrieved_chunk_count": len(ranked_hits),
                    "rules_context_count": len(rules_payload),
                },
            }
        )

    return findings, analysis.token_usage
