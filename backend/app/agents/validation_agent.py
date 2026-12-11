"""Deterministic Validation Agent: math verification, FX conversion, and rule lookup."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from dateutil import parser as date_parser
from sqlalchemy.orm import Session

from backend.app.agents.tools import (
    ComputeTotalsIn,
    LineItemCalcIn,
    LookupRulesIn,
    compute_totals,
    lookup_rules,
)
from backend.app.core.config import Settings, get_settings
from backend.app.schemas.common import AgentType, FindingSeverity

_MATH_TOLERANCE = Decimal("0.02")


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
        return Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return default


def _build_line_item_inputs(raw_items: Any) -> list[LineItemCalcIn]:
    result: list[LineItemCalcIn] = []
    if not isinstance(raw_items, list):
        return result
    for item in raw_items:
        if isinstance(item, dict):
            qty = _to_decimal(item.get("quantity"), Decimal("1"))
            unit_price = _to_decimal(item.get("unit_price"), Decimal("0.00"))
            amount = _to_decimal(item.get("amount"), Decimal("0.00"))
        else:
            qty = _to_decimal(getattr(item, "quantity", None), Decimal("1"))
            unit_price = _to_decimal(getattr(item, "unit_price", None), Decimal("0.00"))
            amount = _to_decimal(getattr(item, "amount", None), Decimal("0.00"))
        result.append(LineItemCalcIn(quantity=qty, unit_price=unit_price, amount=amount))
    return result


def _finding(
    *,
    severity: FindingSeverity,
    rule_code: str,
    title: str,
    explanation: str,
    source_field_key: str | None = None,
    structured_output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "agent_type": AgentType.VALIDATION.value,
        "severity": severity.value,
        "rule_code": rule_code,
        "source_field_key": source_field_key,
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
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Run deterministic arithmetic, date, whitelist, FX, and verified-rule checks."""
    cfg = settings or get_settings()
    findings: list[dict[str, Any]] = []

    vendor = str(claim_ctx.get("vendor_name") or "").strip()
    inv_date = _parse_date(claim_ctx.get("invoice_date"))
    currency = str(claim_ctx.get("currency") or "").strip().upper()
    category = str(claim_ctx.get("category") or "").strip().lower()
    subtotal = _to_decimal(claim_ctx.get("subtotal"))
    tax = _to_decimal(claim_ctx.get("tax_amount"))
    total = _to_decimal(claim_ctx.get("total_amount"))
    line_items = _build_line_item_inputs(claim_ctx.get("line_items"))
    today = date.today()
    as_of_date = inv_date or today

    # V1: Required fields check
    missing_fields: list[str] = []
    if not vendor:
        missing_fields.append("vendor_name")
    if inv_date is None:
        missing_fields.append("invoice_date")
    if not category:
        missing_fields.append("category")
    if not currency:
        missing_fields.append("currency")
    if total <= Decimal("0.00"):
        missing_fields.append("total_amount")

    if missing_fields:
        findings.append(
            _finding(
                severity=FindingSeverity.WARNING,
                rule_code="MISSING_REQUIRED_FIELDS",
                source_field_key=missing_fields[0],
                title="Missing required claim fields",
                explanation=(
                    "Claim is missing required fields for complete automated validation: "
                    + ", ".join(missing_fields)
                ),
                structured_output={"missing_fields": missing_fields},
            )
        )

    # V1b: Currency whitelist check
    supported_currencies = {c.strip().upper() for c in cfg.supported_currencies}
    eval_currency = currency or "USD"
    if not currency or currency not in supported_currencies:
        findings.append(
            _finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="UNSUPPORTED_CURRENCY",
                source_field_key="currency",
                title=f"Unsupported currency '{currency or 'UNKNOWN'}'",
                explanation=(
                    f"Currency '{currency or 'UNKNOWN'}' is outside the supported static FX table "
                    f"({', '.join(sorted(supported_currencies))})."
                ),
                structured_output={
                    "currency": currency,
                    "supported_currencies": sorted(supported_currencies),
                },
            )
        )

    # V1c: Category whitelist check
    allowed_categories = {c.strip().lower() for c in cfg.allowed_categories}
    if category and category not in allowed_categories:
        findings.append(
            _finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="INVALID_CATEGORY",
                source_field_key="category",
                title=f"Unsupported expense category '{category}'",
                explanation=(
                    f"Category '{category}' is not in the approved expense taxonomy: "
                    + ", ".join(sorted(allowed_categories))
                ),
                structured_output={
                    "category": category,
                    "allowed_categories": sorted(allowed_categories),
                },
            )
        )

    # V2: Line-item & total arithmetic via compute_totals (pure Decimal + static FX)
    for idx, item in enumerate(line_items):
        expected_item_amt = (item.quantity * item.unit_price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if (
            abs(expected_item_amt - item.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            > _MATH_TOLERANCE
        ):
            findings.append(
                _finding(
                    severity=FindingSeverity.VIOLATION,
                    rule_code="LINE_ITEM_MATH_MISMATCH",
                    source_field_key="subtotal",
                    title=f"Line item #{idx + 1} quantity x unit_price mismatch",
                    explanation=(
                        f"Line item #{idx + 1} quantity ({item.quantity}) x unit_price ({item.unit_price:.2f}) "
                        f"= {expected_item_amt:.2f}, differing from line amount {item.amount:.2f}."
                    ),
                    structured_output={
                        "line_index": idx,
                        "expected_amount": str(expected_item_amt),
                        "actual_amount": str(item.amount),
                    },
                )
            )

    fx_currency = eval_currency if eval_currency in supported_currencies else "USD"
    totals_out = compute_totals(
        ComputeTotalsIn(
            subtotal=subtotal,
            tax_amount=tax,
            total_amount=total,
            currency=fx_currency,
            target_fx_currency="INR",
            line_items=line_items,
            math_tolerance=_MATH_TOLERANCE,
        ),
        db=db,
    )

    if not totals_out.line_items_match:
        findings.append(
            _finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="LINE_ITEM_SUM_MISMATCH",
                source_field_key="subtotal",
                title="Line items do not match claim subtotal",
                explanation=(
                    f"Sum of line items ({totals_out.line_items_sum:.2f} {fx_currency}) differs from "
                    f"expected pre-tax subtotal ({totals_out.expected_base:.2f} {fx_currency})."
                ),
                structured_output={
                    "line_items_sum": str(totals_out.line_items_sum),
                    "expected_base": str(totals_out.expected_base),
                    "currency": fx_currency,
                },
            )
        )

    if not totals_out.totals_match:
        findings.append(
            _finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="TOTAL_RECALCULATION_MISMATCH",
                source_field_key="total_amount",
                title="Subtotal + tax does not equal claim total",
                explanation=(
                    f"Subtotal ({subtotal:.2f}) + tax ({tax:.2f}) = {totals_out.computed_total:.2f} "
                    f"{fx_currency}, which differs from claimed total {total:.2f} {fx_currency}."
                ),
                structured_output={
                    "subtotal": str(subtotal),
                    "tax_amount": str(tax),
                    "computed_total": str(totals_out.computed_total),
                    "claimed_total": str(total),
                    "currency": fx_currency,
                },
            )
        )

    # V3: Date sanity checks
    if inv_date is not None:
        if inv_date > today:
            findings.append(
                _finding(
                    severity=FindingSeverity.WARNING,
                    rule_code="FUTURE_INVOICE_DATE",
                    source_field_key="invoice_date",
                    title="Invoice date is in the future",
                    explanation=(
                        f"Invoice date {inv_date.isoformat()} is later than today ({today.isoformat()})."
                    ),
                    structured_output={
                        "invoice_date": inv_date.isoformat(),
                        "today": today.isoformat(),
                    },
                )
            )
        age_days = (today - inv_date).days
        if age_days > cfg.stale_invoice_days:
            findings.append(
                _finding(
                    severity=FindingSeverity.WARNING,
                    rule_code="STALE_INVOICE_DATE",
                    source_field_key="invoice_date",
                    title="Invoice exceeds stale-submission age window",
                    explanation=(
                        f"Invoice date {inv_date.isoformat()} is {age_days} days old, exceeding the "
                        f"{cfg.stale_invoice_days}-day reimbursement submission window."
                    ),
                    structured_output={
                        "invoice_date": inv_date.isoformat(),
                        "age_days": age_days,
                        "stale_invoice_days": cfg.stale_invoice_days,
                    },
                )
            )

    # V4: Verified active policy rules on claim date (`as_of_date`)
    if category and currency in supported_currencies:
        rules_out = lookup_rules(
            db,
            LookupRulesIn(
                category=category,
                as_of_date=as_of_date,
                claim_currency=currency,
                verified_only=True,
            ),
        )
        for rule in rules_out.rules:
            if rule.converted_max_amount is not None and total > rule.converted_max_amount:
                findings.append(
                    _finding(
                        severity=FindingSeverity.VIOLATION,
                        rule_code=rule.rule_code,
                        source_field_key="total_amount",
                        title=f"Amount exceeds policy rule '{rule.name}'",
                        explanation=(
                            f"Claim total {total:.2f} {currency} exceeds verified cap "
                            f"{rule.converted_max_amount:.2f} {currency} "
                            f"(rule {rule.rule_code}: {rule.max_amount:.2f} {rule.currency}, "
                            f"effective {rule.effective_date.isoformat()}, FX rate {rule.fx_rate_used})."
                        ),
                        structured_output={
                            "rule_id": str(rule.id),
                            "rule_code": rule.rule_code,
                            "claim_total": str(total),
                            "claim_currency": currency,
                            "rule_max_amount": str(rule.max_amount),
                            "rule_currency": rule.currency,
                            "converted_max_amount": str(rule.converted_max_amount),
                            "fx_rate_used": str(rule.fx_rate_used),
                            "approval_role_required": rule.approval_role_required.value,
                            "effective_date": rule.effective_date.isoformat(),
                        },
                    )
                )

            if (
                rule.converted_requires_receipt_over is not None
                and total > rule.converted_requires_receipt_over
                and documents_count == 0
            ):
                findings.append(
                    _finding(
                        severity=FindingSeverity.WARNING,
                        rule_code="MISSING_RECEIPT",
                        source_field_key="total_amount",
                        title="Supporting receipt required",
                        explanation=(
                            f"Claim total {total:.2f} {currency} exceeds receipt threshold "
                            f"{rule.converted_requires_receipt_over:.2f} {currency} "
                            f"(rule {rule.rule_code}), but no supporting document is attached."
                        ),
                        structured_output={
                            "rule_code": rule.rule_code,
                            "claim_total": str(total),
                            "claim_currency": currency,
                            "requires_receipt_over": str(rule.converted_requires_receipt_over),
                            "documents_count": documents_count,
                        },
                    )
                )

    if not findings:
        findings.append(
            _finding(
                severity=FindingSeverity.INFO,
                rule_code="VALIDATION_PASSED",
                title="Deterministic validation passed",
                explanation=(
                    f"Required fields, Decimal totals, date checks, and verified rules passed "
                    f"(FX reference {totals_out.fx_version}: {totals_out.fx_converted_total:.2f} "
                    f"{totals_out.fx_target_currency})."
                ),
                structured_output={
                    "fx_version": totals_out.fx_version,
                    "fx_rate": str(totals_out.fx_rate),
                    "fx_converted_total": str(totals_out.fx_converted_total),
                    "fx_target_currency": totals_out.fx_target_currency,
                    "totals_match": totals_out.totals_match,
                    "line_items_match": totals_out.line_items_match,
                },
            )
        )

    return findings
