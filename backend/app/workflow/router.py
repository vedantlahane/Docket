"""Deterministic, table-driven claim audit router (Section 5 & Section 16)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from backend.app.agents.fx import convert_currency
from backend.app.schemas.common import ClaimStatus, FindingSeverity, RiskLevel
from backend.app.workflow.models import RecommendedAction, RouteDecision, RoutingContext


@dataclass(frozen=True)
class RoutingRule:
    """Declarative routing rule evaluated strictly in priority order."""

    rule_id: str
    predicate: Callable[[RoutingContext], bool]
    status: ClaimStatus
    risk_resolver: Callable[[RoutingContext], RiskLevel]
    recommended_action: RecommendedAction
    reason_builder: Callable[[RoutingContext], str]
    degraded: bool = False


def _has_critical_or_exact_duplicate(ctx: RoutingContext) -> bool:
    for f in ctx.findings:
        if f.get("severity") == FindingSeverity.CRITICAL.value:
            return True
        if f.get("rule_code") == "EXACT_DUPLICATE_CLAIM":
            return True
    return False


def _has_rule_conflict(ctx: RoutingContext) -> bool:
    return ctx.has_rule_conflict


def _has_agent_failure(ctx: RoutingContext) -> bool:
    return len(ctx.agent_failures) > 0


def _requires_approval_matrix_escalation(ctx: RoutingContext) -> bool:
    fx_conv = convert_currency(ctx.total_amount, ctx.currency, "USD")
    comparable_usd = fx_conv.target_amount if fx_conv is not None else ctx.total_amount
    if comparable_usd >= ctx.escalation_amount_threshold:
        return True
    for f in ctx.findings:
        structured = f.get("structured_output") or {}
        if structured.get("approval_role_required") == "admin" and f.get("severity") in {
            FindingSeverity.VIOLATION.value,
            FindingSeverity.CRITICAL.value,
        }:
            return True
    return False


def _has_violation(ctx: RoutingContext) -> bool:
    return any(f.get("severity") == FindingSeverity.VIOLATION.value for f in ctx.findings)


def _has_warning_or_low_confidence(ctx: RoutingContext) -> bool:
    if ctx.confidence_score < ctx.min_ocr_confidence:
        return True
    for f in ctx.findings:
        if f.get("severity") == FindingSeverity.WARNING.value or f.get("rule_code") == "MISSING_RECEIPT":
            return True
    return False


def _violation_risk(ctx: RoutingContext) -> RiskLevel:
    violation_count = sum(1 for f in ctx.findings if f.get("severity") == FindingSeverity.VIOLATION.value)
    if violation_count >= 2 or len(ctx.findings) > 2:
        return RiskLevel.HIGH
    return RiskLevel.MEDIUM


ROUTING_TABLE: tuple[RoutingRule, ...] = (
    RoutingRule(
        rule_id="R1_CRITICAL_OR_EXACT_DUPLICATE",
        predicate=_has_critical_or_exact_duplicate,
        status=ClaimStatus.ESCALATED,
        risk_resolver=lambda _ctx: RiskLevel.CRITICAL,
        recommended_action="escalate",
        reason_builder=lambda _ctx: (
            "Critical finding or exact duplicate claim detected; escalated for review."
        ),
    ),
    RoutingRule(
        rule_id="R2_RULE_CONFLICT",
        predicate=_has_rule_conflict,
        status=ClaimStatus.ESCALATED,
        risk_resolver=lambda _ctx: RiskLevel.HIGH,
        recommended_action="escalate",
        reason_builder=lambda _ctx: (
            "Conflicting rule or policy guidance detected; escalated for human review."
        ),
    ),
    RoutingRule(
        rule_id="R3_AGENT_FAILURE_DEGRADED",
        predicate=_has_agent_failure,
        status=ClaimStatus.ESCALATED,
        risk_resolver=lambda _ctx: RiskLevel.HIGH,
        recommended_action="escalate",
        reason_builder=lambda ctx: (
            "Workflow completed in degraded mode after agent failure "
            f"({', '.join(f.agent.value for f in ctx.agent_failures)}); human review required."
        ),
        degraded=True,
    ),
    RoutingRule(
        rule_id="R4_HIGH_AMOUNT_APPROVAL_MATRIX",
        predicate=_requires_approval_matrix_escalation,
        status=ClaimStatus.ESCALATED,
        risk_resolver=lambda _ctx: RiskLevel.HIGH,
        recommended_action="escalate",
        reason_builder=lambda ctx: (
            f"Claim amount {ctx.total_amount:.2f} {ctx.currency} exceeds approval-matrix escalation "
            f"threshold ({ctx.escalation_amount_threshold:.2f}) or requires admin sign-off."
        ),
    ),
    RoutingRule(
        rule_id="R5_POLICY_OR_MATH_VIOLATION",
        predicate=_has_violation,
        status=ClaimStatus.NON_COMPLIANT,
        risk_resolver=_violation_risk,
        recommended_action="reject",
        reason_builder=lambda _ctx: "One or more deterministic math or policy violations require review.",
    ),
    RoutingRule(
        rule_id="R6_LOW_CONFIDENCE_OR_WARNING",
        predicate=_has_warning_or_low_confidence,
        status=ClaimStatus.NEEDS_INFORMATION,
        risk_resolver=lambda _ctx: RiskLevel.MEDIUM,
        recommended_action="request_clarification",
        reason_builder=lambda _ctx: (
            "Low extraction confidence, missing receipt, or warning finding requires clarification."
        ),
    ),
    RoutingRule(
        rule_id="R7_ALL_CHECKS_PASSED",
        predicate=lambda _ctx: True,
        status=ClaimStatus.COMPLIANT,
        risk_resolver=lambda _ctx: RiskLevel.LOW,
        recommended_action="approve",
        reason_builder=lambda _ctx: (
            "All deterministic checks, duplicate screening, and policy checks passed."
        ),
    ),
)


def evaluate_routing_table(ctx: RoutingContext) -> RouteDecision:
    """Evaluate `ROUTING_TABLE` deterministically without letting LLM output downgrade risk."""
    for rule in ROUTING_TABLE:
        if rule.predicate(ctx):
            return RouteDecision(
                status=rule.status,
                risk_level=rule.risk_resolver(ctx),
                recommended_action=rule.recommended_action,
                matched_rule_id=rule.rule_id,
                reason=rule.reason_builder(ctx),
                degraded=rule.degraded,
            )
    # Unreachable due to R7 catch-all rule, kept for type-checker totality.
    return RouteDecision(
        status=ClaimStatus.NEEDS_INFORMATION,
        risk_level=RiskLevel.MEDIUM,
        recommended_action="request_clarification",
        matched_rule_id="FALLBACK_DEFAULT",
        reason="Default clarification fallback.",
    )
