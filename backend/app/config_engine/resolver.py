"""Derived runtime contract compiler unifying categories, fields, rules, master data, and approvals."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agents.fx import convert_currency
from backend.app.config_engine.constants import GLOBAL_CATEGORY_SCOPE
from backend.app.config_engine.predicates import evaluate_predicate
from backend.app.db.models import (
    ApprovalPolicy,
    ExpenseCategory,
    FieldDefinition,
    MasterDataItem,
    Organization,
    OrgConfigVersion,
    PolicyChunk,
    PolicyRule,
    User,
)
from backend.app.schemas.org_config import (
    ContractValidationErrorOut,
    ResolvedApplicableRuleOut,
    ResolvedApprovalPolicyMatchOut,
    ResolvedFieldOut,
    ResolvedSubmissionContractOut,
    SimulatedEmployeeContext,
)


def _to_decimal_safe(raw: Any) -> Decimal | None:
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    if isinstance(raw, Decimal):
        return raw
    try:
        return Decimal(str(raw).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _is_missing_value(val: Any, *, kind: str, field_type: str) -> bool:
    if kind == "declaration":
        return val is not True
    if field_type == "boolean":
        return val is None
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, tuple, set, dict)):
        return len(val) == 0
    return False


def build_rule_eval_context(
    *,
    employee: User | SimulatedEmployeeContext | None,
    category: str,
    currency: str,
    total_amount: Decimal,
    expense_date: date,
    vendor_gstin: str | None = None,
    has_receipt: bool = False,
    attached_doc_types: list[str] | None = None,
    fields: dict[str, Any] | None = None,
    declarations: dict[str, bool] | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    """Build the standardized 4-namespace evaluation dictionary for predicates."""
    ccy = (currency or "INR").strip().upper()
    fx_usd = convert_currency(total_amount, ccy, "USD", db=db)
    base_usd = fx_usd.target_amount if fx_usd is not None else total_amount

    if employee is None:
        emp_ctx: dict[str, Any] = {}
    elif isinstance(employee, SimulatedEmployeeContext):
        emp_ctx = {
            "department": employee.department,
            "grade": employee.grade,
            "location": employee.location,
            "country_code": employee.country_code,
            "cost_center_code": employee.cost_center_code,
            "role": employee.role.value,
        }
    else:
        emp_ctx = {
            "department": employee.department,
            "grade": employee.grade,
            "location": employee.location,
            "country_code": employee.country_code,
            "cost_center_code": employee.cost_center_code,
            "role": employee.role.value,
        }

    merged_fields: dict[str, Any] = dict(fields or {})
    if declarations:
        for dk, dv in declarations.items():
            merged_fields.setdefault(dk, dv)

    doc_types = [str(d).strip().lower() for d in (attached_doc_types or []) if d and str(d).strip()]
    return {
        "employee": emp_ctx,
        "claim": {
            "category": category.strip().lower(),
            "currency": ccy,
            "total_amount": str(total_amount),
            "total_amount_usd": str(base_usd),
            "expense_date": expense_date.isoformat(),
            "vendor_gstin": vendor_gstin,
            "has_receipt": bool(has_receipt or len(doc_types) > 0),
        },
        "fields": merged_fields,
        "docs": {
            "types": doc_types,
            "count": len(doc_types) if doc_types else (1 if has_receipt else 0),
        },
    }


def compute_per_unit_multiplier(per_unit: str | None, fields: dict[str, Any] | None) -> Decimal | None:
    """Resolve multiplier (`nights`, `days`, `attendees`, `distance_km`) for per-unit policy caps."""
    basis = (per_unit or "total").strip().lower()
    if basis in {"", "total"}:
        return Decimal("1")
    data = fields or {}
    candidate_keys: dict[str, tuple[str, ...]] = {
        "per_night": ("nights", "number_of_nights", "stay_nights"),
        "per_day": ("days", "number_of_days", "trip_days"),
        "per_person": ("attendee_count", "number_of_attendees", "attendees_count", "headcount"),
        "per_km": ("distance_km", "km_travelled", "kilometers", "km"),
    }
    keys = candidate_keys.get(basis)
    if not keys:
        return None
    for key in keys:
        if key in data:
            val = _to_decimal_safe(data.get(key))
            if val is not None and val > Decimal("0"):
                return val
    # Special fallback: count attendees array when explicit attendee_count is omitted
    if basis == "per_person":
        raw_list = data.get("attendees")
        if isinstance(raw_list, list) and len(raw_list) > 0:
            return Decimal(str(len(raw_list)))
    return None


def _validate_single_field_value(
    fdef: FieldDefinition,
    value: Any,
    *,
    is_required: bool,
    valid_lookup_codes: set[str] | None = None,
) -> ContractValidationErrorOut | None:
    if _is_missing_value(value, kind=fdef.kind, field_type=fdef.field_type):
        if is_required:
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="DECLARATION_REQUIRED" if fdef.kind == "declaration" else "REQUIRED_FIELD_MISSING",
                message=(
                    f"Declaration '{fdef.label}' must be acknowledged."
                    if fdef.kind == "declaration"
                    else f"'{fdef.label}' is required."
                ),
            )
        return None

    rules = fdef.validation_json or {}
    if fdef.field_type in {"number", "money"}:
        num = _to_decimal_safe(value)
        if num is None:
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="INVALID_NUMBER",
                message=f"'{fdef.label}' must be a valid number.",
            )
        if "min" in rules and num < Decimal(str(rules["min"])):
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="BELOW_MIN",
                message=f"'{fdef.label}' must be at least {rules['min']}.",
            )
        if "max" in rules and num > Decimal(str(rules["max"])):
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="ABOVE_MAX",
                message=f"'{fdef.label}' must be at most {rules['max']}.",
            )
    elif fdef.field_type in {"text", "textarea", "gstin"} and isinstance(value, str):
        text_val = value.strip()
        if "min_length" in rules and len(text_val) < int(rules["min_length"]):
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="TOO_SHORT",
                message=f"'{fdef.label}' must be at least {rules['min_length']} characters.",
            )
        if "max_length" in rules and len(text_val) > int(rules["max_length"]):
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="TOO_LONG",
                message=f"'{fdef.label}' must be at most {rules['max_length']} characters.",
            )
        pattern = rules.get("pattern")
        if isinstance(pattern, str) and pattern:
            try:
                if re.search(pattern, text_val) is None:
                    return ContractValidationErrorOut(
                        field_key=fdef.field_key,
                        code="PATTERN_MISMATCH",
                        message=f"'{fdef.label}' does not match the required format.",
                    )
            except re.error:
                pass
    elif fdef.field_type == "select" and fdef.options_json:
        allowed = {str(opt.get("value", "")).strip().lower() for opt in fdef.options_json}
        if str(value).strip().lower() not in allowed:
            return ContractValidationErrorOut(
                field_key=fdef.field_key,
                code="INVALID_OPTION",
                message=f"'{value}' is not a valid option for '{fdef.label}'.",
            )
    elif (
        fdef.field_type == "lookup"
        and valid_lookup_codes is not None
        and valid_lookup_codes
        and str(value).strip() not in valid_lookup_codes
    ):
        return ContractValidationErrorOut(
            field_key=fdef.field_key,
            code="INVALID_LOOKUP_VALUE",
            message=f"'{value}' is not a valid active value in '{fdef.lookup_source}'.",
        )
    return None


def _dereference_chunk_excerpts(
    db: Session,
    *,
    tenant_id: UUID,
    chunk_ids: set[UUID],
) -> dict[UUID, str]:
    if not chunk_ids:
        return {}
    rows = db.scalars(
        select(PolicyChunk).where(
            PolicyChunk.tenant_id == tenant_id,
            PolicyChunk.id.in_(list(chunk_ids)),
        )
    ).all()
    return {row.id: row.content.strip()[:260] for row in rows}


def resolve_submission_contract(
    db: Session,
    *,
    tenant_id: UUID,
    category: str,
    currency: str,
    total_amount: Decimal,
    expense_date: date,
    employee: User | SimulatedEmployeeContext | None = None,
    vendor_gstin: str | None = None,
    has_receipt: bool = False,
    attached_doc_types: list[str] | None = None,
    fields: dict[str, Any] | None = None,
    declarations: dict[str, bool] | None = None,
) -> ResolvedSubmissionContractOut:
    """Compile the single-source-of-truth runtime contract for a `(tenant, employee, category, claim)`."""
    cat_code = category.strip().lower()
    org = db.get(Organization, tenant_id)
    tax_regime = org.tax_regime if org is not None else "india_gst"

    latest_pub = db.scalar(
        select(OrgConfigVersion)
        .where(OrgConfigVersion.tenant_id == tenant_id, OrgConfigVersion.status == "published")
        .order_by(OrgConfigVersion.version.desc())
        .limit(1)
    )

    cat_row = db.scalar(
        select(ExpenseCategory).where(
            ExpenseCategory.tenant_id == tenant_id,
            ExpenseCategory.code == cat_code,
        )
    )
    cat_label = cat_row.label if cat_row is not None else cat_code.replace("_", " ").title()
    archetype = cat_row.canonical_archetype if cat_row is not None else "generic"

    field_values = dict(fields or {})
    decl_values = dict(declarations or {})
    doc_types = [str(d).strip().lower() for d in (attached_doc_types or []) if d and str(d).strip()]
    eval_ctx = build_rule_eval_context(
        employee=employee,
        category=cat_code,
        currency=currency,
        total_amount=total_amount,
        expense_date=expense_date,
        vendor_gstin=vendor_gstin,
        has_receipt=has_receipt,
        attached_doc_types=doc_types,
        fields=field_values,
        declarations=decl_values,
        db=db,
    )

    # Load active FieldDefinitions for global scope + this category
    raw_fields = list(
        db.scalars(
            select(FieldDefinition)
            .where(
                FieldDefinition.tenant_id == tenant_id,
                FieldDefinition.is_active.is_(True),
                FieldDefinition.category_code.in_([GLOBAL_CATEGORY_SCOPE, cat_code]),
            )
            .order_by(FieldDefinition.display_order.asc(), FieldDefinition.field_key.asc())
        ).all()
    )
    # Category-specific definition overrides global field_key if both exist
    merged_fdefs: dict[str, FieldDefinition] = {}
    for fd in raw_fields:
        existing = merged_fdefs.get(fd.field_key)
        if existing is None or fd.category_code == cat_code:
            merged_fdefs[fd.field_key] = fd

    # Load active verified rules for this category effective on `expense_date`
    raw_rules = list(
        db.scalars(
            select(PolicyRule)
            .where(
                PolicyRule.tenant_id == tenant_id,
                PolicyRule.category == cat_code,
                PolicyRule.is_active.is_(True),
                PolicyRule.is_verified.is_(True),
                PolicyRule.effective_date <= expense_date,
            )
            .order_by(PolicyRule.priority.asc(), PolicyRule.effective_date.desc(), PolicyRule.rule_code.asc())
        ).all()
    )
    matched_rules = [r for r in raw_rules if evaluate_predicate(r.scope_predicate, eval_ctx)]

    # Collect rule-triggered required keys so rules never need to duplicate field definitions
    rule_required_fields: set[str] = set()
    rule_required_declarations: set[str] = set()
    rule_required_docs: set[str] = set()
    for r in matched_rules:
        rule_required_fields.update(str(k).strip() for k in (r.required_fields_json or []) if k)
        rule_required_declarations.update(str(k).strip() for k in (r.required_declarations_json or []) if k)
        rule_required_docs.update(str(k).strip().lower() for k in (r.required_doc_types_json or []) if k)

    # Batch-load master data lookup options
    lookup_sources = {fd.lookup_source for fd in merged_fdefs.values() if fd.lookup_source}
    lookup_map: dict[str, list[dict[str, Any]]] = {}
    if lookup_sources:
        items = list(
            db.scalars(
                select(MasterDataItem)
                .where(
                    MasterDataItem.tenant_id == tenant_id,
                    MasterDataItem.data_type.in_(list(lookup_sources)),
                    MasterDataItem.is_active.is_(True),
                )
                .order_by(MasterDataItem.code.asc())
            ).all()
        )
        for item in items:
            lookup_map.setdefault(item.data_type, []).append(
                {
                    "value": item.code,
                    "label": item.label,
                    "attributes": item.attributes_json or {},
                }
            )

    # Batch-dereference policy excerpts directly from policy_chunks (zero prose duplication)
    chunk_ids: set[UUID] = set()
    for fd in merged_fdefs.values():
        if fd.source_chunk_id is not None:
            chunk_ids.add(fd.source_chunk_id)
    for r in matched_rules:
        if r.source_chunk_id is not None:
            chunk_ids.add(r.source_chunk_id)
    excerpts_by_chunk = _dereference_chunk_excerpts(db, tenant_id=tenant_id, chunk_ids=chunk_ids)

    resolved_fields: list[ResolvedFieldOut] = []
    resolved_declarations: list[ResolvedFieldOut] = []
    resolved_attachments: list[ResolvedFieldOut] = []
    missing_keys: list[str] = []
    validation_errors: list[ContractValidationErrorOut] = []

    ordered_fdefs = sorted(merged_fdefs.values(), key=lambda f: (f.display_order, f.field_key))
    for fd in ordered_fdefs:
        visible = evaluate_predicate(fd.visible_when, eval_ctx)
        forced_by_rule = (
            (fd.kind == "field" and fd.field_key in rule_required_fields)
            or (fd.kind == "declaration" and fd.field_key in rule_required_declarations)
            or (fd.kind == "attachment" and fd.field_key.lower() in rule_required_docs)
        )
        if not visible and not forced_by_rule:
            continue

        cond_required = bool(fd.required_when) and evaluate_predicate(fd.required_when, eval_ctx)
        is_req = bool(fd.is_required or cond_required or forced_by_rule)

        options = list(fd.options_json or [])
        valid_lookup_codes: set[str] | None = None
        if fd.lookup_source:
            lookup_opts = lookup_map.get(fd.lookup_source, [])
            options = lookup_opts
            valid_lookup_codes = {str(o["value"]) for o in lookup_opts}

        if fd.kind == "declaration":
            current_val: Any = decl_values.get(fd.field_key, field_values.get(fd.field_key))
        elif fd.kind == "attachment":
            current_val = fd.field_key.lower() in doc_types or (
                fd.field_key.lower() in {"receipt", "invoice"} and has_receipt
            )
        else:
            current_val = field_values.get(fd.field_key)

        missing = (
            (not bool(current_val))
            if fd.kind == "attachment"
            else _is_missing_value(current_val, kind=fd.kind, field_type=fd.field_type)
        )
        if is_req and missing:
            missing_keys.append(fd.field_key)

        if fd.kind == "attachment":
            if is_req and missing:
                validation_errors.append(
                    ContractValidationErrorOut(
                        field_key=fd.field_key,
                        code="ATTACHMENT_REQUIRED",
                        message=f"Required attachment '{fd.label}' is missing.",
                    )
                )
        else:
            err = _validate_single_field_value(
                fd,
                current_val,
                is_required=is_req,
                valid_lookup_codes=valid_lookup_codes,
            )
            if err is not None:
                validation_errors.append(err)

        excerpt = excerpts_by_chunk.get(fd.source_chunk_id) if fd.source_chunk_id else None
        resolved = ResolvedFieldOut(
            field_key=fd.field_key,
            category_code=fd.category_code,
            kind=fd.kind,
            label=fd.label,
            description=fd.description,
            field_type=fd.field_type,
            widget_hint=fd.widget_hint,
            options=options,
            lookup_source=fd.lookup_source,
            required=is_req,
            missing=missing,
            value=current_val,
            validation=dict(fd.validation_json or {}),
            extraction_hint=fd.extraction_hint,
            prompt_hint=fd.prompt_hint,
            source_chunk_id=str(fd.source_chunk_id) if fd.source_chunk_id else None,
            source_rule_code=fd.source_rule_code,
            source_excerpt=excerpt,
            display_order=fd.display_order,
        )
        if fd.kind == "declaration":
            resolved_declarations.append(resolved)
        elif fd.kind == "attachment":
            resolved_attachments.append(resolved)
        else:
            resolved_fields.append(resolved)

    # Also surface rule-required keys not backed by a FieldDefinition yet
    known_keys = set(merged_fdefs.keys())
    for extra_key in sorted(rule_required_fields - known_keys):
        if _is_missing_value(field_values.get(extra_key), kind="field", field_type="text"):
            missing_keys.append(extra_key)
            validation_errors.append(
                ContractValidationErrorOut(
                    field_key=extra_key,
                    code="REQUIRED_FIELD_MISSING",
                    message=f"Policy rule requires field '{extra_key}'.",
                )
            )
    for extra_decl in sorted(rule_required_declarations - known_keys):
        if decl_values.get(extra_decl) is not True:
            missing_keys.append(extra_decl)
            validation_errors.append(
                ContractValidationErrorOut(
                    field_key=extra_decl,
                    code="DECLARATION_REQUIRED",
                    message=f"Policy rule requires declaration '{extra_decl}'.",
                )
            )
    known_lower = {k.lower() for k in known_keys}
    for extra_doc in sorted(rule_required_docs - known_lower):
        if extra_doc not in doc_types:
            missing_keys.append(extra_doc)
            validation_errors.append(
                ContractValidationErrorOut(
                    field_key=extra_doc,
                    code="ATTACHMENT_REQUIRED",
                    message=f"Policy rule requires supporting document '{extra_doc}'.",
                )
            )

    claim_ccy = currency.strip().upper()
    applicable_rules_out: list[ResolvedApplicableRuleOut] = []
    for rule in matched_rules:
        rule_ccy = (rule.currency or claim_ccy).strip().upper()
        if rule_ccy == claim_ccy:
            conv_max = rule.max_amount
            conv_rec = rule.requires_receipt_over
        else:
            max_fx = (
                convert_currency(rule.max_amount, rule_ccy, claim_ccy, db=db)
                if rule.max_amount is not None
                else None
            )
            rec_fx = (
                convert_currency(rule.requires_receipt_over, rule_ccy, claim_ccy, db=db)
                if rule.requires_receipt_over is not None
                else None
            )
            conv_max = max_fx.target_amount if max_fx is not None else None
            conv_rec = rec_fx.target_amount if rec_fx is not None else None

        excerpt = excerpts_by_chunk.get(rule.source_chunk_id) if rule.source_chunk_id else rule.source_excerpt
        applicable_rules_out.append(
            ResolvedApplicableRuleOut(
                id=str(rule.id),
                rule_code=rule.rule_code,
                name=rule.name,
                category=rule.category,
                currency=rule_ccy,
                max_amount=rule.max_amount,
                converted_max_amount=conv_max,
                per_unit=rule.per_unit,
                priority=rule.priority,
                requires_receipt_over=rule.requires_receipt_over,
                converted_requires_receipt_over=conv_rec,
                approval_role_required=rule.approval_role_required.value,
                effective_date=rule.effective_date,
                required_fields=list(rule.required_fields_json or []),
                required_doc_types=list(rule.required_doc_types_json or []),
                required_declarations=list(rule.required_declarations_json or []),
                source_chunk_id=str(rule.source_chunk_id) if rule.source_chunk_id else None,
                source_excerpt=excerpt,
            )
        )

    approval_rows = list(
        db.scalars(
            select(ApprovalPolicy)
            .where(ApprovalPolicy.tenant_id == tenant_id, ApprovalPolicy.is_active.is_(True))
            .order_by(ApprovalPolicy.priority.asc(), ApprovalPolicy.code.asc())
        ).all()
    )
    matched_approvals = [
        ResolvedApprovalPolicyMatchOut(
            policy_code=ap.code,
            policy_name=ap.name,
            priority=ap.priority,
            steps=list(ap.steps_json or []),
        )
        for ap in approval_rows
        if evaluate_predicate(ap.when_predicate, eval_ctx)
    ]

    return ResolvedSubmissionContractOut(
        tenant_id=str(tenant_id),
        config_version_id=str(latest_pub.id) if latest_pub is not None else None,
        config_version=latest_pub.version if latest_pub is not None else None,
        category=cat_code,
        category_label=cat_label,
        canonical_archetype=archetype,
        tax_regime=tax_regime,
        as_of_date=expense_date,
        fields=resolved_fields,
        declarations=resolved_declarations,
        required_attachments=resolved_attachments,
        applicable_rules=applicable_rules_out,
        approval_chain=matched_approvals,
        missing_required_keys=sorted(set(missing_keys)),
        validation_errors=validation_errors,
        ready_to_submit=(len(missing_keys) == 0 and len(validation_errors) == 0),
    )
