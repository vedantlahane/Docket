"""Audit Synthesis Agent with deterministic consistency guard preserving LLM telemetry."""

from __future__ import annotations

from typing import Any

from backend.app.adapters.llm import AuditSynthesisOutput, LLMProvider
from backend.app.schemas.common import AgentType, ClaimStatus, FindingSeverity, RiskLevel


def _apply_consistency_guard(
    *,
    synthesis: AuditSynthesisOutput,
    findings: list[dict[str, Any]],
) -> AuditSynthesisOutput:
    """Enforce deterministic safety invariants so LLM output can never downgrade risk or violations."""
    has_critical_or_exact_dup = any(
        f.get("severity") == FindingSeverity.CRITICAL.value or f.get("rule_code") == "EXACT_DUPLICATE_CLAIM"
        for f in findings
    )
    has_rule_conflict = any(f.get("rule_code") in {"RULE_CONFLICT", "POLICY_RULE_CONFLICT"} for f in findings)
    has_violation = any(f.get("severity") == FindingSeverity.VIOLATION.value for f in findings)
    has_warning = any(f.get("severity") == FindingSeverity.WARNING.value for f in findings)

    if has_critical_or_exact_dup and (
        synthesis.recommended_status != ClaimStatus.ESCALATED or synthesis.risk_level != RiskLevel.CRITICAL
    ):
        return synthesis.model_copy(
            update={
                "recommended_status": ClaimStatus.ESCALATED,
                "risk_level": RiskLevel.CRITICAL,
                "has_rule_conflict": True,
                "summary": (
                    f"{synthesis.summary} [Consistency guard: escalated due to critical finding or duplicate match.]"
                ),
            }
        )

    if has_rule_conflict and synthesis.recommended_status != ClaimStatus.ESCALATED:
        return synthesis.model_copy(
            update={
                "recommended_status": ClaimStatus.ESCALATED,
                "risk_level": (
                    synthesis.risk_level
                    if synthesis.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
                    else RiskLevel.HIGH
                ),
                "has_rule_conflict": True,
                "summary": (
                    f"{synthesis.summary} [Consistency guard: escalated due to rule/policy conflict.]"
                ),
            }
        )

    if has_violation and synthesis.recommended_status == ClaimStatus.COMPLIANT:
        new_risk = RiskLevel.HIGH if synthesis.risk_level == RiskLevel.CRITICAL else RiskLevel.MEDIUM
        return synthesis.model_copy(
            update={
                "recommended_status": ClaimStatus.NON_COMPLIANT,
                "risk_level": new_risk,
                "has_rule_conflict": True,
                "summary": (
                    f"{synthesis.summary} [Consistency guard: marked non-compliant due to open violation(s).]"
                ),
            }
        )

    if has_warning and synthesis.recommended_status == ClaimStatus.COMPLIANT:
        return synthesis.model_copy(
            update={
                "recommended_status": ClaimStatus.NEEDS_INFORMATION,
                "risk_level": RiskLevel.MEDIUM,
                "has_rule_conflict": True,
                "summary": (
                    f"{synthesis.summary} [Consistency guard: marked needs_information due to open warning(s).]"
                ),
            }
        )

    return synthesis


def run_synthesis_agent(
    *,
    claim_ctx: dict[str, Any],
    findings: list[dict[str, Any]],
    llm: LLMProvider,
) -> tuple[AuditSynthesisOutput, dict[str, Any]]:
    """Synthesize parallel findings into a typed verdict while guarding deterministic invariants."""
    raw_synthesis = llm.synthesize_audit(claim_context=claim_ctx, agent_findings=findings)
    guarded = _apply_consistency_guard(synthesis=raw_synthesis, findings=findings)

    finding_dict = {
        "agent_type": AgentType.SYNTHESIS.value,
        "severity": (
            FindingSeverity.CRITICAL.value
            if guarded.recommended_status == ClaimStatus.ESCALATED
            else (
                FindingSeverity.VIOLATION.value
                if guarded.recommended_status == ClaimStatus.NON_COMPLIANT
                else (
                    FindingSeverity.WARNING.value
                    if guarded.recommended_status == ClaimStatus.NEEDS_INFORMATION
                    else FindingSeverity.INFO.value
                )
            )
        ),
        "rule_code": f"ROUTE_{guarded.recommended_status.value.upper()}",
        "title": f"Synthesis recommendation: {guarded.recommended_status.value}",
        "explanation": guarded.summary,
        "citations": [c.model_dump(mode="json") for c in guarded.citations],
        "structured_output": {
            "recommended_status": guarded.recommended_status.value,
            "risk_level": guarded.risk_level.value,
            "has_rule_conflict": guarded.has_rule_conflict,
            "confidence": float(getattr(guarded, "confidence", 0.9)),
            "evidence_refs": list(getattr(guarded, "evidence_refs", [])),
            "limitations": list(getattr(guarded, "limitations", [])),
            "model_used": getattr(guarded, "model_used", "fallback"),
            "prompt_version": getattr(guarded, "prompt_version", "synthesis/v1"),
            "cost_inr": float(getattr(guarded, "cost_inr", 0.0)),
            "used_fallback": bool(getattr(guarded, "used_fallback", False)),
            "cache_hit": bool(getattr(guarded, "cache_hit", False)),
        },
    }
    return guarded, finding_dict
