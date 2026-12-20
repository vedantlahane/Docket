"""Deterministic Validation Agent: math verification, FX conversion, and rule lookup."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from dateutil import parser as date_parser
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agents.tools import (
    ComputeTotalsIn,
    LineItemCalcIn,
    LookupRulesIn,
    compute_totals,
    lookup_rules,
)
from backend.app.config_engine.resolver import (
    build_rule_eval_context,
    compute_per_unit_multiplier,
)
from backend.app.core.config import Settings, get_settings
from backend.app.db.models import ExpenseCategory, User
from backend.app.schemas.common import AgentType, FindingSeverity
from backend.app.utils.gst import (
    STATE_CODES,
    clean_gstin,
    gstin_checksum_ok,
    gstin_format_ok,
    normalize_gst_breakup,
)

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
    discount = _to_decimal(claim_ctx.get("discount"))
    round_off = _to_decimal(claim_ctx.get("round_off"))
    line_items = _build_line_item_inputs(claim_ctx.get("line_items"))
    today = date.today()
    as_of_date = inv_date or today
    math_tolerance = cfg.validation_amount_tolerance_inr if currency == "INR" else _MATH_TOLERANCE

    # V0: Document watermark / non-original status checks
    for doc_meta in claim_ctx.get("document_statuses") or []:
        doc_status = str(doc_meta.get("document_status") or "original").strip().lower()
        if doc_status != "original":
            evidence = doc_meta.get("evidence") or doc_status
            fname = doc_meta.get("filename") or "attached document"
            findings.append(
                _finding(
                    severity=FindingSeverity.CRITICAL,
                    rule_code="INVALID_DOCUMENT_STATUS",
                    source_field_key="vendor_name",
                    title=f"Document marked '{doc_status}': {fname}",
                    explanation=(
                        f"Uploaded document '{fname}' shows watermark or marking '{evidence}' "
                        f"({doc_status}) and is not an original payable invoice."
                    ),
                    structured_output={
                        "document_status": doc_status,
                        "evidence": evidence,
                        "filename": fname,
                    },
                )
            )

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

    # V1c: Category whitelist check (tenant-configured ExpenseCategory table takes precedence)
    raw_tenant_id = claim_ctx.get("tenant_id")
    tenant_id: UUID | None = UUID(str(raw_tenant_id)) if raw_tenant_id else None
    tenant_cats: set[str] = set()
    if tenant_id is not None:
        tenant_cats = {
            c.strip().lower()
            for c in db.scalars(
                select(ExpenseCategory.code).where(
                    ExpenseCategory.tenant_id == tenant_id,
                    ExpenseCategory.is_active.is_(True),
                )
            ).all()
        }
    allowed_categories = tenant_cats if tenant_cats else {c.strip().lower() for c in cfg.allowed_categories}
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
            > math_tolerance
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
            discount=discount,
            round_off=round_off,
            allow_tax_inclusive=(currency == "INR"),
            currency=fx_currency,
            target_fx_currency="INR",
            line_items=line_items,
            math_tolerance=math_tolerance,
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

    # V4: Verified active policy rules on claim date (`as_of_date`), scoped by tenant & predicates
    if category and currency in supported_currencies:
        metadata_fields = dict(claim_ctx.get("metadata_json") or {})
        declarations_map = {str(k): bool(v) for k, v in (claim_ctx.get("declarations_json") or {}).items()}
        attached_doc_types = [
            str(dm.get("document_type") or "").strip().lower()
            for dm in (claim_ctx.get("document_statuses") or [])
            if isinstance(dm, dict) and dm.get("document_type")
        ]
        custom_doc_keys = metadata_fields.get("attached_doc_keys")
        if isinstance(custom_doc_keys, list):
            for dk in custom_doc_keys:
                clean_dk = str(dk or "").strip().lower()
                if clean_dk and clean_dk not in attached_doc_types:
                    attached_doc_types.append(clean_dk)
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
            total_amount=total,
            expense_date=as_of_date,
            vendor_gstin=claim_ctx.get("vendor_gstin"),
            has_receipt=(documents_count > 0),
            attached_doc_types=attached_doc_types,
            fields=metadata_fields,
            declarations=declarations_map,
            db=db,
        )
        rules_out = lookup_rules(
            db,
            LookupRulesIn(
                tenant_id=tenant_id,
                category=category,
                as_of_date=as_of_date,
                claim_currency=currency,
                verified_only=True,
                eval_context=eval_ctx,
            ),
        )
        for rule in rules_out.rules:
            if rule.converted_max_amount is not None:
                multiplier = compute_per_unit_multiplier(rule.per_unit, metadata_fields)
                effective_cap = (
                    (rule.converted_max_amount * multiplier).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    if multiplier is not None
                    else rule.converted_max_amount
                )
                unit_suffix = (
                    f" ({rule.converted_max_amount:.2f} {currency} x {multiplier} {rule.per_unit})"
                    if rule.per_unit and rule.per_unit != "total" and multiplier is not None
                    else (f" ({rule.per_unit})" if rule.per_unit and rule.per_unit != "total" else "")
                )
                if total > effective_cap:
                    findings.append(
                        _finding(
                            severity=FindingSeverity.VIOLATION,
                            rule_code=rule.rule_code,
                            source_field_key="total_amount",
                            title=f"Amount exceeds policy rule '{rule.name}'",
                            explanation=(
                                f"Claim total {total:.2f} {currency} exceeds verified cap "
                                f"{effective_cap:.2f} {currency}{unit_suffix} "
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
                                "per_unit": rule.per_unit,
                                "effective_cap": str(effective_cap),
                                "converted_max_amount": str(rule.converted_max_amount),
                                "fx_rate_used": str(rule.fx_rate_used),
                                "approval_role_required": rule.approval_role_required.value,
                                "effective_date": rule.effective_date.isoformat(),
                            },
                        )
                    )

            for req_field in rule.required_fields_json or []:
                fval = metadata_fields.get(req_field)
                if fval is None or (isinstance(fval, str) and not fval.strip()):
                    findings.append(
                        _finding(
                            severity=FindingSeverity.WARNING,
                            rule_code="MISSING_POLICY_REQUIRED_FIELD",
                            source_field_key=req_field,
                            title=f"Missing required field '{req_field}' ({rule.rule_code})",
                            explanation=(
                                f"Verified policy rule '{rule.name}' ({rule.rule_code}) requires "
                                f"'{req_field}' to be provided."
                            ),
                            structured_output={"rule_code": rule.rule_code, "field_key": req_field},
                        )
                    )

            for req_decl in rule.required_declarations_json or []:
                if declarations_map.get(req_decl) is not True:
                    findings.append(
                        _finding(
                            severity=FindingSeverity.WARNING,
                            rule_code="MISSING_REQUIRED_DECLARATION",
                            source_field_key=req_decl,
                            title=f"Missing compliance declaration '{req_decl}' ({rule.rule_code})",
                            explanation=(
                                f"Verified policy rule '{rule.name}' ({rule.rule_code}) requires "
                                f"explicit acknowledgement of '{req_decl}'."
                            ),
                            structured_output={"rule_code": rule.rule_code, "declaration_key": req_decl},
                        )
                    )

            for req_doc in rule.required_doc_types_json or []:
                if req_doc.strip().lower() not in attached_doc_types:
                    findings.append(
                        _finding(
                            severity=FindingSeverity.WARNING,
                            rule_code="MISSING_REQUIRED_SUPPORTING_DOC",
                            source_field_key="total_amount",
                            title=f"Missing required document '{req_doc}' ({rule.rule_code})",
                            explanation=(
                                f"Verified policy rule '{rule.name}' ({rule.rule_code}) requires "
                                f"an attached '{req_doc}' document."
                            ),
                            structured_output={
                                "rule_code": rule.rule_code,
                                "required_doc_type": req_doc,
                                "attached_doc_types": attached_doc_types,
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

    gst_explain = _run_gst_checks(
        claim_ctx=claim_ctx,
        currency=currency,
        tax=tax,
        total=total,
        documents_count=documents_count,
        math_tolerance=math_tolerance,
        cfg=cfg,
        findings=findings,
    )

    if not findings:
        findings.append(
            _finding(
                severity=FindingSeverity.INFO,
                rule_code="VALIDATION_PASSED",
                title="Deterministic validation passed",
                explanation=(
                    f"Required fields, Decimal totals, date checks, GST checks, and verified rules passed "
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
                    "tax_inclusive_detected": totals_out.tax_inclusive_detected,
                    "discount": str(discount),
                    "round_off": str(round_off),
                    "gst_validation": gst_explain,
                },
            )
        )

    return findings


def _run_gst_checks(
    *,
    claim_ctx: dict[str, Any],
    currency: str,
    tax: Decimal,
    total: Decimal,
    documents_count: int,
    math_tolerance: Decimal,
    cfg: Settings,
    findings: list[dict[str, Any]],
) -> dict[str, Any] | None:
    vendor_gstin = clean_gstin(claim_ctx.get("vendor_gstin"))
    buyer_gstin = clean_gstin(claim_ctx.get("buyer_gstin"))
    raw_gst = claim_ctx.get("gst_breakup") if isinstance(claim_ctx.get("gst_breakup"), dict) else None
    should_check = currency == "INR" or bool(vendor_gstin or buyer_gstin or raw_gst)
    if not should_check:
        return None

    gst = normalize_gst_breakup(raw_gst, vendor_gstin=vendor_gstin, buyer_gstin=buyer_gstin)
    v_state = gst["vendor_state"]
    b_state = gst["buyer_state"]
    cgst: Decimal = gst["cgst"]
    sgst: Decimal = gst["sgst"]
    igst: Decimal = gst["igst"]
    gst_total: Decimal = gst["total"]
    checksum_valid: bool | None = None

    gst_context = {
        "vendor_gstin": vendor_gstin,
        "vendor_state_code": v_state,
        "vendor_state_name": STATE_CODES.get(v_state) if v_state else None,
        "buyer_gstin": buyer_gstin,
        "buyer_state_code": b_state,
        "cgst": str(cgst),
        "sgst": str(sgst),
        "igst": str(igst),
        "cess": str(gst["cess"]),
        "split_note": gst["note"],
    }

    if vendor_gstin:
        if not gstin_format_ok(vendor_gstin) or v_state is None:
            findings.append(
                _finding(
                    severity=FindingSeverity.VIOLATION,
                    rule_code="INVALID_GSTIN_FORMAT",
                    source_field_key="vendor_name",
                    title="Invalid vendor GSTIN format or state code",
                    explanation=(
                        f"Seller GSTIN '{vendor_gstin}' does not match Indian 15-character GSTIN "
                        "structure or valid state code."
                    ),
                    structured_output=gst_context,
                )
            )
            checksum_valid = False
        else:
            checksum_valid = gstin_checksum_ok(vendor_gstin)
            if not checksum_valid:
                findings.append(
                    _finding(
                        severity=FindingSeverity.WARNING,
                        rule_code="GSTIN_CHECKSUM_MISMATCH",
                        source_field_key="vendor_name",
                        title="Vendor GSTIN mod-36 checksum mismatch",
                        explanation=(
                            f"Seller GSTIN '{vendor_gstin}' ({STATE_CODES.get(v_state, v_state)}) "
                            "failed the mod-36 check digit verification; verify manually."
                        ),
                        structured_output=gst_context,
                    )
                )
    elif (
        currency == "INR"
        and documents_count > 0
        and (tax > Decimal("0.00") or total >= cfg.gstin_required_above_inr)
    ):
        findings.append(
            _finding(
                severity=FindingSeverity.WARNING,
                rule_code="MISSING_VENDOR_GSTIN",
                source_field_key="tax_amount",
                title="Vendor GSTIN missing on INR tax invoice",
                explanation=(
                    f"INR invoice ({total:.2f} INR, tax {tax:.2f} INR) is missing seller GSTIN "
                    f"(required when tax > 0 or total >= {cfg.gstin_required_above_inr:.2f} INR)."
                ),
                structured_output=gst_context,
            )
        )

    if buyer_gstin and (not gstin_format_ok(buyer_gstin) or b_state is None):
        findings.append(
            _finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="INVALID_BUYER_GSTIN",
                source_field_key="vendor_name",
                title="Invalid buyer GSTIN format or state code",
                explanation=f"Buyer GSTIN '{buyer_gstin}' failed format or state-code check.",
                structured_output=gst_context,
            )
        )

    if igst > Decimal("0.00") and (cgst > Decimal("0.00") or sgst > Decimal("0.00")):
        findings.append(
            _finding(
                severity=FindingSeverity.VIOLATION,
                rule_code="CONFLICTING_GST_TAX_TYPES",
                source_field_key="tax_amount",
                title="IGST combined with CGST/SGST on the same invoice",
                explanation=(
                    f"Invoice declares IGST ({igst:.2f}) alongside CGST ({cgst:.2f}) / SGST ({sgst:.2f}); "
                    "intra-state bills must use CGST+SGST and inter-state bills must use IGST."
                ),
                structured_output=gst_context,
            )
        )

    if (cgst > Decimal("0.00") or sgst > Decimal("0.00")) and abs(cgst - sgst) > Decimal("0.50"):
        findings.append(
            _finding(
                severity=FindingSeverity.WARNING,
                rule_code="CGST_SGST_MISMATCH",
                source_field_key="tax_amount",
                title="CGST and SGST amounts do not match",
                explanation=f"CGST ({cgst:.2f}) should equal SGST ({sgst:.2f}) for intra-state supply.",
                structured_output=gst_context,
            )
        )

    if v_state and b_state:
        if v_state != b_state and (cgst > Decimal("0.00") or sgst > Decimal("0.00")):
            findings.append(
                _finding(
                    severity=FindingSeverity.WARNING,
                    rule_code="INTERSTATE_GST_MISMATCH",
                    source_field_key="tax_amount",
                    title="Intra-state CGST/SGST charged on inter-state invoice",
                    explanation=(
                        f"Seller state {STATE_CODES.get(v_state, v_state)} differs from buyer state "
                        f"{STATE_CODES.get(b_state, b_state)}, expected IGST instead of CGST/SGST."
                    ),
                    structured_output=gst_context,
                )
            )
        elif v_state == b_state and igst > Decimal("0.00"):
            findings.append(
                _finding(
                    severity=FindingSeverity.WARNING,
                    rule_code="INTRASTATE_IGST_MISMATCH",
                    source_field_key="tax_amount",
                    title="Inter-state IGST charged on intra-state invoice",
                    explanation=(
                        f"Seller and buyer share state {STATE_CODES.get(v_state, v_state)}, "
                        "expected CGST+SGST instead of IGST."
                    ),
                    structured_output=gst_context,
                )
            )

    if gst_total > Decimal("0.00") and tax > Decimal("0.00") and abs(gst_total - tax) > math_tolerance:
        findings.append(
            _finding(
                severity=FindingSeverity.WARNING,
                rule_code="GST_BREAKUP_TOTAL_MISMATCH",
                source_field_key="tax_amount",
                title="GST tax breakup does not equal printed tax total",
                explanation=(
                    f"CGST+SGST+IGST+Cess sum ({gst_total:.2f}) differs from total tax ({tax:.2f})."
                ),
                structured_output=gst_context,
            )
        )

    gst_context["vendor_gstin_checksum_ok"] = checksum_valid
    return gst_context
