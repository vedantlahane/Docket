"""Audit Synthesis, Pydantic Schema Validation, and Rule Consistency Router (Sections 9 & 10)."""

from __future__ import annotations

from typing import Any

from backend.app.adapters.llm import AuditSynthesisOutput, LLMProvider
from backend.app.schemas.common import AgentType, ClaimStatus, FindingSeverity, RiskLevel


def run_synthesis_agent(
    *,
    claim_ctx: dict[str, Any],
    findings: list[dict[str, Any]],
    llm: LLMProvider,
) -> tuple[AuditSynthesisOutput, list[dict[str, Any]]]:
    """Synthesize parallel findings, enforce rule consistency, and determine routing status."""
    synthesis = llm.synthesize_audit(claim_context=claim_ctx, agent_findings=findings)

    severities = {str(f.get("severity", "info")) for f in findings}
    rule_codes = {str(f.get("rule_code") or "") for f in findings}

    has_critical = FindingSeverity.CRITICAL.value in severities or "EXACT_DUPLICATE_CLAIM" in rule_codes
    has_violation = FindingSeverity.VIOLATION.value in severities
    has_warning = FindingSeverity.WARNING.value in severities or "MISSING_RECEIPT" in rule_codes

    final_status = synthesis.recommended_status
    final_risk = synthesis.risk_level
    has_conflict = synthesis.has_rule_conflict
    conflict_notes: list[str] = []

    # Evidence and Rule Consistency Check: deterministic hard violations cannot be downgraded
    if has_critical and final_status != ClaimStatus.ESCALATED:
        has_conflict = True
        conflict_notes.append(
            f"Overrode synthesis status '{final_status.value}' to 'escalated' due to critical/exact-duplicate finding."
        )
        final_status = ClaimStatus.ESCALATED
        final_risk = RiskLevel.CRITICAL
    elif has_violation and final_status in {ClaimStatus.COMPLIANT, ClaimStatus.NEEDS_INFORMATION}:
        has_conflict = True
        conflict_notes.append(
            f"Overrode synthesis status '{final_status.value}' to 'non_compliant' due to policy/math violation."
        )
        final_status = ClaimStatus.NON_COMPLIANT
        if final_risk == RiskLevel.LOW:
            final_risk = RiskLevel.MEDIUM
    elif has_warning and final_status == ClaimStatus.COMPLIANT:
        has_conflict = True
        conflict_notes.append(
            "Overrode synthesis status 'compliant' to 'needs_information' due to warning/missing-receipt finding."
        )
        final_status = ClaimStatus.NEEDS_INFORMATION
        if final_risk == RiskLevel.LOW:
            final_risk = RiskLevel.MEDIUM

    summary = synthesis.summary
    if conflict_notes:
        summary = f"{summary} ({' '.join(conflict_notes)})"

    validated = AuditSynthesisOutput(
        recommended_status=final_status,
        risk_level=final_risk,
        summary=summary,
        has_rule_conflict=has_conflict,
        citations=synthesis.citations,
        token_usage=synthesis.token_usage,
    )

    synthesis_severity = (
        FindingSeverity.CRITICAL
        if final_status == ClaimStatus.ESCALATED
        else (
            FindingSeverity.VIOLATION
            if final_status == ClaimStatus.NON_COMPLIANT
            else (
                FindingSeverity.WARNING
                if final_status == ClaimStatus.NEEDS_INFORMATION
                else FindingSeverity.INFO
            )
        )
    )
    synthesis_finding = {
        "agent_type": AgentType.SYNTHESIS.value,
        "severity": synthesis_severity.value,
        "rule_code": f"ROUTE_{final_status.value.upper()}",
        "title": f"Audit synthesis routed claim to {final_status.value}",
        "explanation": validated.summary,
        "citations": [c.model_dump(mode="json") for c in validated.citations],
        "structured_output": {
            "recommended_status": validated.recommended_status.value,
            "risk_level": validated.risk_level.value,
            "has_rule_conflict": validated.has_rule_conflict,
        },
    }
    return validated, [synthesis_finding]
