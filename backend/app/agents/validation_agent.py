"""A. Deterministic Validation Agent (Section 7)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from backend.app.schemas.common import AgentType, FindingSeverity
from backend.app.services.rule_service import RuleService

_MATH_TOLERANCE = Decimal("0.02")
_STALE_DAYS = 90


def _to_decimal(val: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if val is None:
        return default
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return default


def _parse_iso_date(val: Any) -> date | None:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _make_finding(
    *,
    severity: FindingSeverity,
    rule_code: str,
    title: str,
    explanation: str,
    structured_output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "agent_type": AgentType.VALIDATION.value,
        "severity": severity.value,
        "rule_code": rule_code,
        "title": title,
        "explanation": explanation,
        "citations": [],
        "structured_output": structured_output or {},
    }


def run_validation_agent(
    db: Session,
    *,
    claim_ctx: dict[str, Any],
    documents_count: int,
) -> list[dict[str, Any]]:
    """Run deterministic field, math, date/currency, and structured rule checks (V1 -> V4)."""
    findings: list[dict[str, Any]] = []

    vendor_name = (claim_ctx.get("vendor_name") or "").strip()
    invoice_number = (claim_ctx.get("invoice_number") or "").strip()
    invoice_date = _parse_iso_date(claim_ctx.get("invoice_date"))
    currency = (claim_ctx.get("currency") or "").strip().upper()
    category = (claim_ctx.get("category") or "").strip().lower()
    subtotal = _to_decimal(claim_ctx.get("subtotal"))
    tax_amount = _to_decimal(claim_ctx.get("tax_amount"))
    total_amount = _to_decimal(claim_ctx.get("total_amount"))
    line_items = claim_ctx.get("line_items") or []

    # V1: Validate Required Fields
    missing = [
        name
        for name, present in (
            ("vendor_name", bool(vendor_name)),
            ("invoice_number", bool(invoice_number)),
            ("invoice_date", invoice_date is not None),
            ("currency", len(currency) == 3 and currency.isalpha()),
            ("category", bool(category)),
            ("total_amount", total_amount > Decimal("0.00")),
        )
        if not present
    ]
    if missing:
        findings.append(
            _make_finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="REQUIRED_FIELDS_MISSING",
                title="Required invoice fields incomplete",
                explanation=f"Missing or invalid required fields: {', '.join(missing)}.",
                structured_output={"missing_fields": missing},
            )
        )

    # V2: Recalculate Subtotals, Taxes, and Total
    if line_items:
        line_sum = sum((_to_decimal(item.get("amount")) for item in line_items), Decimal("0.00"))
        target_base = subtotal if subtotal > Decimal("0.00") else total_amount - tax_amount
        if abs(line_sum - target_base) > _MATH_TOLERANCE:
            findings.append(
                _make_finding(
                    severity=FindingSeverity.VIOLATION,
                    rule_code="LINE_ITEM_SUM_MISMATCH",
                    title="Line items do not match subtotal",
                    explanation=(
                        f"Sum of line items ({line_sum:.2f}) differs from expected "
                        f"base amount ({target_base:.2f})."
                    ),
                    structured_output={
                        "line_items_sum": f"{line_sum:.2f}",
                        "expected_base": f"{target_base:.2f}",
                    },
                )
            )

    if subtotal > Decimal("0.00") or tax_amount > Decimal("0.00"):
        computed_total = subtotal + tax_amount
        if abs(computed_total - total_amount) > _MATH_TOLERANCE:
            findings.append(
                _make_finding(
                    severity=FindingSeverity.VIOLATION,
                    rule_code="TOTAL_RECALCULATION_MISMATCH",
                    title="Subtotal + tax does not match claim total",
                    explanation=(
                        f"Subtotal ({subtotal:.2f}) + tax ({tax_amount:.2f}) = {computed_total:.2f}, "
                        f"which differs from claimed total {total_amount:.2f}."
                    ),
                    structured_output={
                        "computed_total": f"{computed_total:.2f}",
                        "claimed_total": f"{total_amount:.2f}",
                    },
                )
            )

    # V3: Check Dates, Currency, and Categories
    today = datetime.now(timezone.utc).date()
    if invoice_date is not None:
        if invoice_date > today:
            findings.append(
                _make_finding(
                    severity=FindingSeverity.VIOLATION,
                    rule_code="FUTURE_INVOICE_DATE",
                    title="Invoice date is in the future",
                    explanation=f"Invoice date {invoice_date.isoformat()} is after {today.isoformat()}.",
                    structured_output={"invoice_date": invoice_date.isoformat()},
                )
            )
        elif (today - invoice_date) > timedelta(days=_STALE_DAYS):
            findings.append(
                _make_finding(
                    severity=FindingSeverity.WARNING,
                    rule_code="STALE_INVOICE_DATE",
                    title="Invoice older than 90 days",
                    explanation=(
                        f"Invoice date {invoice_date.isoformat()} is more than {_STALE_DAYS} days old."
                    ),
                    structured_output={"invoice_date": invoice_date.isoformat()},
                )
            )

    # V4: Apply Structured Validation Rules
    as_of = invoice_date or today
    rules = RuleService.lookup_active_rules(
        db,
        category=category,
        as_of_date=as_of,
        verified_only=True,
    )
    for rule in rules:
        if rule.currency and rule.currency.upper() != currency:
            continue
        if rule.max_amount is not None and total_amount > rule.max_amount:
            findings.append(
                _make_finding(
                    severity=FindingSeverity.VIOLATION,
                    rule_code=rule.rule_code,
                    title=f"Amount exceeds {rule.name}",
                    explanation=(
                        f"Claim total {total_amount:.2f} {currency} exceeds verified cap "
                        f"{rule.max_amount:.2f} {rule.currency} (rule {rule.rule_code})."
                    ),
                    structured_output={
                        "rule_id": str(rule.id),
                        "max_amount": f"{rule.max_amount:.2f}",
                        "claimed_total": f"{total_amount:.2f}",
                        "approval_role_required": rule.approval_role_required.value,
                    },
                )
            )
        if (
            rule.requires_receipt_over is not None
            and total_amount > rule.requires_receipt_over
            and documents_count == 0
        ):
            findings.append(
                _make_finding(
                    severity=FindingSeverity.WARNING,
                    rule_code="MISSING_RECEIPT",
                    title=f"Supporting receipt required under {rule.rule_code}",
                    explanation=(
                        f"Claim total {total_amount:.2f} {currency} exceeds receipt threshold "
                        f"{rule.requires_receipt_over:.2f} {rule.currency}, but no documents are attached."
                    ),
                    structured_output={
                        "rule_id": str(rule.id),
                        "requires_receipt_over": f"{rule.requires_receipt_over:.2f}",
                        "documents_count": documents_count,
                    },
                )
            )

    if not findings:
        findings.append(
            _make_finding(
                severity=FindingSeverity.INFO,
                rule_code="VALIDATION_PASSED",
                title="Deterministic validation passed",
                explanation="Required fields, math recalculations, dates, and structured rules passed.",
                structured_output={"rules_checked": len(rules)},
            )
        )
    return findings
