"""Policy Intelligence Agent (versioned RAG + citation verification + rule conflict guard)."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from dateutil import parser as date_parser
from sqlalchemy.orm import Session

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import LLMProvider, PolicyCitation
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.tools import (
    LookupRulesIn,
    LookupRulesOut,
    RetrievePolicyIn,
    VerifyCitationIn,
    lookup_rules,
    retrieve_policy,
    verify_citation,
)
from backend.app.config_engine.resolver import build_rule_eval_context
from backend.app.core.config import Settings, get_settings
from backend.app.db.models import User
from backend.app.schemas.common import AgentType, FindingSeverity
from backend.app.schemas.policy import PolicySearchHitOut

_CAP_NUM_RE = re.compile(
    r"(?:limit|cap|maximum|allowance|max)\s+(?:is|of|:|=)?\s*(?:[A-Z]{3}|\$|₹|€|£)?\s*(\d+(?:,\d{3})*(?:\.\d+)?)",
    re.IGNORECASE,
)


def _parse_date(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text)
        except ValueError:
            try:
                return date_parser.parse(text).date()
            except (ValueError, TypeError):
                return None
    return None


def _to_decimal(raw: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if raw is None or raw == "":
        return default
    try:
        return Decimal(str(raw).replace(",", ""))
    except (InvalidOperation, ValueError):
        return default


def _build_policy_query(claim_ctx: dict[str, Any]) -> str:
    parts: list[str] = []
    if claim_ctx.get("category"):
        parts.append(f"category {claim_ctx['category']}")
    if claim_ctx.get("vendor_name"):
        parts.append(f"vendor {claim_ctx['vendor_name']}")
    if claim_ctx.get("description"):
        parts.append(str(claim_ctx["description"]))
    for item in claim_ctx.get("line_items") or []:
        if isinstance(item, dict) and item.get("description"):
            parts.append(str(item["description"]))
    query = " ".join(parts).strip()
    return query if len(query) >= 2 else "corporate expense reimbursement policy limits"


def _merge_hits(*groups: list[PolicySearchHitOut]) -> list[PolicySearchHitOut]:
    by_chunk: dict[str, PolicySearchHitOut] = {}
    for group in groups:
        for hit in group:
            key = str(hit.chunk_id)
            existing = by_chunk.get(key)
            if existing is None or hit.score > existing.score:
                by_chunk[key] = hit
    return sorted(by_chunk.values(), key=lambda h: h.score, reverse=True)


def _extract_numeric_caps(text: str) -> list[Decimal]:
    vals: list[Decimal] = []
    for match in _CAP_NUM_RE.finditer(text):
        try:
            vals.append(Decimal(match.group(1).replace(",", "")))
        except InvalidOperation:
            continue
    return vals


def run_policy_rag_agent(
    db: Session,
    *,
    claim_ctx: dict[str, Any],
    embedder: EmbeddingProvider,
    vector_store: FaissPolicyVectorStore,
    llm: LLMProvider,
    settings: Settings | None = None,
    telemetry_out: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Run versioned claim-date policy retrieval, citation verification, and rule-conflict detection."""
    cfg = settings or get_settings()
    claim_date = _parse_date(claim_ctx.get("invoice_date")) or date.today()
    category = str(claim_ctx.get("category") or "").strip().lower()
    currency = str(claim_ctx.get("currency") or "USD").strip().upper()
    claim_total = _to_decimal(claim_ctx.get("total_amount"))
    raw_tenant_id = claim_ctx.get("tenant_id")
    tenant_id = UUID(str(raw_tenant_id)) if raw_tenant_id else None
    query_text = _build_policy_query(claim_ctx)

    cat_res = retrieve_policy(
        db,
        embedder=embedder,
        vector_store=vector_store,
        payload=RetrievePolicyIn(
            query=query_text,
            tenant_id=tenant_id,
            category=category or None,
            effective_on=claim_date,
            top_k=5,
            overfetch_multiplier=cfg.faiss_overfetch_multiplier,
            min_similarity_score=cfg.rag_min_similarity_score,
        ),
    )
    broad_res = retrieve_policy(
        db,
        embedder=embedder,
        vector_store=vector_store,
        payload=RetrievePolicyIn(
            query=query_text,
            tenant_id=tenant_id,
            category=None,
            effective_on=claim_date,
            top_k=3,
            overfetch_multiplier=cfg.faiss_overfetch_multiplier,
            min_similarity_score=cfg.rag_min_similarity_score,
        ),
    )
    merged_hits = _merge_hits(cat_res.hits, broad_res.hits)
    total_indexed = max(cat_res.total_indexed_vectors, broad_res.total_indexed_vectors)
    filtered_below = cat_res.filtered_below_threshold + broad_res.filtered_below_threshold

    employee_obj: User | None = None
    if claim_ctx.get("submitter_id"):
        try:
            employee_obj = db.get(User, UUID(str(claim_ctx["submitter_id"])))
        except ValueError:
            employee_obj = None
    eval_ctx = build_rule_eval_context(
        employee=employee_obj,
        category=category,
        currency=currency,
        total_amount=claim_total,
        expense_date=claim_date,
        vendor_gstin=claim_ctx.get("vendor_gstin"),
        has_receipt=bool(claim_ctx.get("document_statuses")),
        fields=dict(claim_ctx.get("metadata_json") or {}),
        declarations={str(k): bool(v) for k, v in (claim_ctx.get("declarations_json") or {}).items()},
        db=db,
    )

    rules_out = (
        lookup_rules(
            db,
            LookupRulesIn(
                tenant_id=tenant_id,
                category=category,
                as_of_date=claim_date,
                claim_currency=currency,
                verified_only=True,
                eval_context=eval_ctx,
            ),
        )
        if category
        else LookupRulesOut(rules=[])
    )
    active_rules_ctx = [
        {
            "rule_code": r.rule_code,
            "name": r.name,
            "category": r.category,
            "currency": currency,
            "rule_currency": r.currency,
            "max_amount": str(r.converted_max_amount) if r.converted_max_amount is not None else None,
            "requires_receipt_over": (
                str(r.converted_requires_receipt_over)
                if r.converted_requires_receipt_over is not None
                else None
            ),
            "effective_date": r.effective_date.isoformat(),
        }
        for r in rules_out.rules
    ]

    # When indexed policies exist yet none clear min_similarity_score on claim_date,
    # treat "no relevant policy found" as NEEDS_INFORMATION instead of letting LLM hallucinate.
    if total_indexed > 0 and not merged_hits:
        if telemetry_out is not None:
            telemetry_out.update(
                {
                    "model_used": "deterministic",
                    "prompt_version": "policy_rag/v1",
                    "cost_inr": 0.0,
                    "used_fallback": False,
                    "retries": 0,
                    "cache_hit": False,
                }
            )
        return (
            [
                {
                    "agent_type": AgentType.POLICY_RAG.value,
                    "severity": FindingSeverity.WARNING.value,
                    "rule_code": "NO_RELEVANT_POLICY_FOUND",
                    "source_field_key": "category",
                    "title": "No relevant policy section found for claim",
                    "explanation": (
                        f"Searched {total_indexed} indexed policy chunks effective on "
                        f"{claim_date.isoformat()}, but no section cleared similarity threshold "
                        f"{cfg.rag_min_similarity_score:.2f}; human review requested."
                    ),
                    "citations": [],
                    "structured_output": {
                        "total_indexed_vectors": total_indexed,
                        "filtered_below_threshold": filtered_below,
                        "min_similarity_score": cfg.rag_min_similarity_score,
                        "claim_date": claim_date.isoformat(),
                    },
                }
            ],
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )

    llm_out = llm.analyze_policy_compliance(
        claim_context=claim_ctx,
        retrieved_chunks=merged_hits,
        active_rules=active_rules_ctx,
    )

    if telemetry_out is not None:
        telemetry_out.update(
            {
                "model_used": getattr(llm_out, "model_used", "fallback"),
                "prompt_version": getattr(llm_out, "prompt_version", "policy_rag/v1"),
                "cost_inr": float(getattr(llm_out, "cost_inr", 0.0)),
                "used_fallback": bool(getattr(llm_out, "used_fallback", False)),
                "retries": int(getattr(llm_out, "retries", 0)),
                "cache_hit": bool(getattr(llm_out, "cache_hit", False)),
            }
        )

    hit_by_chunk = {str(h.chunk_id): h for h in merged_hits}
    findings: list[dict[str, Any]] = []

    for llm_f in llm_out.findings:
        verified_cits: list[dict[str, Any]] = []
        dropped_reasons: list[str] = []

        for cit in llm_f.citations:
            vr = verify_citation(
                VerifyCitationIn(
                    policy_id=str(cit.policy_id),
                    version=cit.version,
                    chunk_id=str(cit.chunk_id),
                    cited_span=cit.cited_span,
                    excerpt=cit.excerpt,
                    claim_date=claim_date,
                ),
                retrieved_chunks=merged_hits,
            )
            if vr.valid:
                matched_chunk = hit_by_chunk.get(str(cit.chunk_id))
                eff_date = cit.effective_date
                excerpt = cit.excerpt or (cit.cited_span or "")
                if matched_chunk is not None:
                    eff_date = eff_date or matched_chunk.effective_date.isoformat()
                    if not excerpt:
                        excerpt = matched_chunk.content[:220]
                enriched_cit = PolicyCitation(
                    policy_id=str(cit.policy_id),
                    policy_title=cit.policy_title,
                    version=cit.version,
                    section=cit.section,
                    page_number=cit.page_number,
                    chunk_id=str(cit.chunk_id),
                    cited_span=cit.cited_span or excerpt or None,
                    excerpt=excerpt,
                    effective_date=eff_date,
                    in_force_on_claim_date=vr.in_force_on_claim_date,
                )
                verified_cits.append(enriched_cit.model_dump(mode="json"))
            elif vr.reason:
                dropped_reasons.append(vr.reason)

        if llm_f.citations and not verified_cits:
            findings.append(
                {
                    "agent_type": AgentType.POLICY_RAG.value,
                    "severity": FindingSeverity.WARNING.value,
                    "rule_code": "UNVERIFIED_CITATION",
                    "source_field_key": "description",
                    "title": f"Unverified policy citation dropped: {llm_f.title}",
                    "explanation": (
                        "An LLM policy finding was downgraded because none of its cited spans could be "
                        "verified against retrieved policy chunks in force on the claim date: "
                        + "; ".join(dropped_reasons)
                    ),
                    "citations": [],
                    "structured_output": {
                        "original_rule_code": llm_f.rule_code,
                        "original_severity": llm_f.severity.value,
                        "dropped_reasons": dropped_reasons,
                    },
                }
            )
            continue

        findings.append(
            {
                "agent_type": AgentType.POLICY_RAG.value,
                "severity": llm_f.severity.value,
                "rule_code": llm_f.rule_code,
                "source_field_key": "description" if llm_f.rule_code == "PROHIBITED_ALCOHOL" else None,
                "title": llm_f.title,
                "explanation": llm_f.explanation,
                "citations": verified_cits,
                "structured_output": {
                    "confidence": float(getattr(llm_f, "confidence", llm_out.confidence)),
                    "evidence_refs": list(getattr(llm_f, "evidence_refs", [])),
                    "limitations": list(getattr(llm_f, "limitations", [])),
                    "dropped_unverified_citations": dropped_reasons,
                    "claim_date": claim_date.isoformat(),
                },
            }
        )

    # Rule-vs-LLM conflict detection: verified structured rules always supersede LLM narrative caps.
    for rule in rules_out.rules:
        if rule.converted_max_amount is None:
            continue
        rule_cap = rule.converted_max_amount
        for finding in list(findings):
            r_code = finding.get("rule_code")
            sev = finding.get("severity")
            text_caps = _extract_numeric_caps(f"{finding.get('title', '')} {finding.get('explanation', '')}")
            cap_disagreement = any(abs(c - rule_cap) > Decimal("1.00") for c in text_caps)
            under_rule_contradiction = claim_total <= rule_cap and (
                r_code == "POLICY_TEXT_CAP_EXCEEDED"
                or (
                    sev in {FindingSeverity.VIOLATION.value, FindingSeverity.CRITICAL.value}
                    and bool(text_caps)
                )
            )

            if cap_disagreement or under_rule_contradiction:
                findings.append(
                    {
                        "agent_type": AgentType.POLICY_RAG.value,
                        "severity": FindingSeverity.WARNING.value,
                        "rule_code": "POLICY_RULE_CONFLICT",
                        "source_field_key": "total_amount",
                        "title": f"Structured rule '{rule.rule_code}' overrides conflicting LLM policy finding",
                        "explanation": (
                            f"Verified rule {rule.rule_code} sets max_amount={rule_cap:.2f} {currency} "
                            f"(effective {rule.effective_date.isoformat()}), conflicting with LLM interpretation "
                            f"('{finding.get('title')}'). Deterministic rule takes precedence; escalated for confirmation."
                        ),
                        "citations": finding.get("citations") or [],
                        "structured_output": {
                            "rule_code": rule.rule_code,
                            "rule_cap": str(rule_cap),
                            "claim_total": str(claim_total),
                            "currency": currency,
                            "llm_finding_title": finding.get("title"),
                            "llm_extracted_caps": [str(c) for c in text_caps],
                        },
                    }
                )
                break

    toks = llm_out.token_usage or {}
    return findings, {
        "prompt_tokens": int(toks.get("prompt_tokens", 0)),
        "completion_tokens": int(toks.get("completion_tokens", 0)),
        "total_tokens": int(toks.get("total_tokens", 0)),
    }
