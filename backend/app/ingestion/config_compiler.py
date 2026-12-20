"""Bounded AI + deterministic policy-to-config proposal compiler with verbatim citation checks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from backend.app.adapters.llm import DeterministicFallbackLLMProvider, LLMProvider
from backend.app.config_engine.constants import (
    CANONICAL_ARCHETYPES,
    GLOBAL_CATEGORY_SCOPE,
    SUPPORTED_FIELD_TYPES,
    SUPPORTED_PER_UNIT_BASES,
    SUPPORTED_WIDGET_HINTS,
)
from backend.app.config_engine.predicates import PredicateValidationError, validate_predicate
from backend.app.core.logging import scrub_pii_text
from backend.app.db.models import PolicyChunk
from backend.app.ingestion.rule_extractor import (
    _SENTENCE_SPLIT_RE,
    _SYMBOL_TO_CURRENCY,
    detect_grade_scope,
    detect_per_unit,
    extract_policy_rules,
)
from backend.app.schemas.policy import PolicyChunkIn

_INJECTION_PATTERNS_LOWER = (
    "ignore previous instructions",
    "ignore all previous",
    "system prompt",
    "auto-approve all",
    "bypass approval",
    "disable audit",
)

_THRESHOLD_RE = re.compile(
    r"(?i)(?:exceeds?|exceeding|over|above|greater\s+than|more\s+than|>)\s*"
    r"(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
)

_CITY_TIER_RE = re.compile(r"(?i)\b(tier[\s\-]?[123]|metro(?:\s+cities?)?|non[\s\-]?metro)\b")

_CATEGORY_ARCHETYPE_PATTERNS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "client_entertainment",
        "Client Entertainment",
        "client_entertainment",
        ("client entertainment", "client dinner", "client meal", "client hosting"),
    ),
    ("lodging", "Lodging", "lodging", ("lodging", "hotel", "accommodation", "nightly stay")),
    ("meals", "Meals", "meals", ("meals", "dining", "per diem", "food")),
    ("airfare", "Airfare", "airfare", ("airfare", "flight", "airline", "domestic flight")),
    (
        "ground_transport",
        "Ground Transport",
        "ground_transport",
        ("ground transport", "taxi", "cab", "rideshare", "mileage", "rail", "train"),
    ),
    ("telecom", "Telecom & Internet", "telecom", ("telecom", "internet", "broadband", "mobile phone")),
    ("training", "Training & Certification", "training", ("training", "certification", "course fee")),
    ("software", "Software & SaaS", "software", ("software", "saas", "subscription", "cloud")),
    ("office_supplies", "Office Supplies", "office_supplies", ("office supplies", "stationery")),
)

_FIELD_SPECS: tuple[dict[str, Any], ...] = (
    {
        "field_key": "charge_code",
        "label": "Charge / WBS Code",
        "field_type": "lookup",
        "widget_hint": "lookup_search",
        "lookup_source": "charge_code",
        "pattern": re.compile(r"(?i)\b(?:charge\s+code|wbs\s+code|project\s+code|engagement\s+code)\b"),
        "prompt_hint": "Provide the project or charge code to bill this expense against.",
        "global_scope": True,
    },
    {
        "field_key": "pre_approval_id",
        "label": "Pre-Approval Reference ID",
        "field_type": "text",
        "widget_hint": "input",
        "lookup_source": None,
        "pattern": re.compile(
            r"(?i)\b(?:pre[\s\-]?approval(?:\s+(?:id|code|reference|number|ref))?|prior\s+approval\s+ref)\b"
        ),
        "prompt_hint": "Enter the external pre-approval reference ID issued before incurring this cost.",
        "global_scope": False,
    },
    {
        "field_key": "nights",
        "label": "Stay Nights",
        "field_type": "number",
        "widget_hint": "number",
        "lookup_source": None,
        "pattern": re.compile(r"(?i)\b(?:per\s+night|number\s+of\s+nights|stay\s+duration|nightly)\b"),
        "prompt_hint": "How many nights did the hotel stay cover?",
        "default_cat": "lodging",
        "global_scope": False,
    },
    {
        "field_key": "attendee_count",
        "label": "Attendee Count",
        "field_type": "number",
        "widget_hint": "number",
        "lookup_source": None,
        "pattern": re.compile(r"(?i)\b(?:per\s+(?:person|attendee|guest)|attendees?\s+list|guest\s+count)\b"),
        "prompt_hint": "How many attendees were included on this bill?",
        "default_cat": "client_entertainment",
        "global_scope": False,
    },
    {
        "field_key": "city_tier",
        "label": "City Tier",
        "field_type": "lookup",
        "widget_hint": "lookup_search",
        "lookup_source": "city_tier",
        "pattern": _CITY_TIER_RE,
        "prompt_hint": "Select the city tier (e.g., Tier 1 / Metro or Tier 2).",
        "global_scope": False,
    },
    {
        "field_key": "distance_km",
        "label": "Distance (km)",
        "field_type": "number",
        "widget_hint": "number",
        "lookup_source": None,
        "pattern": re.compile(r"(?i)\b(?:per\s+km|mileage|kilomet(?:er|re)s?)\b"),
        "prompt_hint": "Enter the business distance traveled in kilometers.",
        "default_cat": "ground_transport",
        "global_scope": False,
    },
    {
        "field_key": "vendor_gstin",
        "label": "Vendor GSTIN",
        "field_type": "gstin",
        "widget_hint": "input",
        "lookup_source": None,
        "pattern": re.compile(r"(?i)\b(?:gstin|gst\s+(?:number|invoice|registration))\b"),
        "prompt_hint": "Provide the vendor's 15-character GSTIN if printed on the tax invoice.",
        "global_scope": True,
    },
)

_DECLARATION_SPECS: tuple[dict[str, Any], ...] = (
    {
        "field_key": "no_personal_expenses",
        "label": "No personal expenses included",
        "description": "Confirm that this claim contains strictly business-related expenses.",
        "pattern": re.compile(
            r"(?i)\b(?:no\s+personal\s+expenses?|personal\s+expenses?\s+(?:are\s+)?(?:not|prohibited|excluded)|strictly\s+business)\b"
        ),
        "global_scope": True,
    },
    {
        "field_key": "no_alcohol",
        "label": "No alcohol charges included",
        "description": "Confirm that no alcohol, bar tab, or liquor charges are being claimed.",
        "pattern": re.compile(
            r"(?i)\b(?:alcohol|liquor|wine|beer)\s+(?:is\s+|are\s+)?(?:not\s+reimbursable|prohibited|excluded|disallowed)\b"
            r"|\bno\s+alcohol\b"
        ),
        "global_scope": False,
        "default_cat": "meals",
    },
    {
        "field_key": "attendees_verified",
        "label": "Business attendees verified",
        "description": "Confirm all listed client/team attendees participated for a valid business purpose.",
        "pattern": re.compile(r"(?i)\b(?:list\s+of\s+attendees|attendees?\s+(?:must|required|declared))\b"),
        "global_scope": False,
        "default_cat": "client_entertainment",
    },
)

_ATTACHMENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "field_key": "payment_proof",
        "label": "Proof of Payment",
        "description": "Bank statement, card charge slip, or UPI confirmation matching the invoice total.",
        "pattern": re.compile(
            r"(?i)\b(?:proof\s+of\s+payment|payment\s+proof|card\s+slip|bank\s+statement|upi\s+receipt)\b"
        ),
        "global_scope": False,
    },
    {
        "field_key": "boarding_pass",
        "label": "Boarding Pass",
        "description": "Airline boarding pass confirming the flight was actually flown.",
        "pattern": re.compile(r"(?i)\bboarding\s+pass(?:es)?\b"),
        "default_cat": "airfare",
        "global_scope": False,
    },
    {
        "field_key": "pre_approval_doc",
        "label": "Pre-Approval Evidence",
        "description": "Manager/executive approval email or pre-approval screenshot.",
        "pattern": re.compile(
            r"(?i)\b(?:pre[\s\-]?approval\s+(?:email|document|letter|attachment)|written\s+approval)\b"
        ),
        "global_scope": False,
    },
    {
        "field_key": "itemized_receipt",
        "label": "Itemized Tax Invoice / Receipt",
        "description": "Line-item receipt or tax invoice showing each charge clearly.",
        "pattern": re.compile(
            r"(?i)\b(?:itemized\s+(?:receipt|invoice|bill|folio)|original\s+tax\s+invoice)\b"
        ),
        "global_scope": True,
    },
)

_APPROVAL_CHAIN_RE = re.compile(
    r"(?i)\b(?:(manager|line\s+manager|department\s+head|dept\s+head)\s+approval\b.{0,80}?"
    r"\b(finance(?:\s+head)?|vp|vice\s+president|director|cfo|executive|admin)\s+approval\b|"
    r"\b(vp|vice\s+president|director|cfo|executive)\s+approval\b.{0,60}?(?:exceeds?|over|above|>))"
)


@dataclass
class CompiledProposalCandidate:
    item_type: str
    target_key: str
    title: str
    payload: dict[str, Any]
    source_chunk_id: UUID | None
    source_section: str | None
    source_page: int | None
    source_excerpt: str | None
    citation_verified: bool
    confidence: float
    warnings: list[str] = field(default_factory=list)


@dataclass
class CompiledProposalBundle:
    compiler_engine: str
    items: list[CompiledProposalCandidate]
    warnings: list[str]


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def verify_excerpt_in_chunk(excerpt: str | None, chunk_content: str) -> bool:
    """Deterministically verify that a quoted excerpt appears verbatim inside the source chunk."""
    if not excerpt or not excerpt.strip() or not chunk_content:
        return False
    norm_exc = _normalize_ws(excerpt)
    norm_chunk = _normalize_ws(chunk_content)
    return len(norm_exc) >= 8 and norm_exc in norm_chunk


def _extract_amount_predicate(sentence: str) -> tuple[dict[str, Any] | None, Decimal | None, str | None]:
    match = _THRESHOLD_RE.search(sentence)
    if not match:
        return None, None, None
    raw_ccy = (match.group(1) or "").strip().upper()
    ccy = _SYMBOL_TO_CURRENCY.get(raw_ccy) if raw_ccy else None
    try:
        amt = Decimal(match.group(2).replace(",", ""))
    except (InvalidOperation, ValueError):
        return None, None, None
    return {"field": "claim.total_amount", "op": "gt", "value": float(amt)}, amt, ccy


def _infer_chunk_category(section: str, sentence: str, default_category: str) -> str:
    combined = f"{section} {sentence}".lower()
    for code, _label, _arch, keywords in _CATEGORY_ARCHETYPE_PATTERNS:
        if any(kw in combined for kw in keywords):
            return code
    cleaned = default_category.strip().lower()
    return cleaned if cleaned and cleaned not in {"general", "all", "*"} else GLOBAL_CATEGORY_SCOPE


def _safe_slug(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
    return cleaned[:64] or "item"


def _combine_predicates(preds: list[dict[str, Any]]) -> dict[str, Any] | None:
    valid = [p for p in preds if p]
    if not valid:
        return None
    if len(valid) == 1:
        return validate_predicate(valid[0])
    return validate_predicate({"op": "and", "args": valid})


def _extract_deterministic_candidates(
    *,
    policy_id: UUID,
    policy_title: str,
    default_category: str,
    chunks: list[PolicyChunk],
    existing_category_codes: set[str],
) -> tuple[list[CompiledProposalCandidate], list[str]]:
    candidates: dict[str, CompiledProposalCandidate] = {}
    warnings: list[str] = []

    chunk_ins = [
        PolicyChunkIn(
            section=c.section,
            page_number=c.page_number,
            content=c.content,
            metadata_json=dict(c.metadata_json or {}),
        )
        for c in chunks
    ]

    # Map normalized sentence text back to exact PolicyChunk ORM rows for source_chunk_id linkage
    def _find_chunk_for_excerpt(excerpt: str | None) -> PolicyChunk | None:
        if not excerpt:
            return None
        for ch in chunks:
            if verify_excerpt_in_chunk(excerpt, ch.content):
                return ch
        return None

    # 1) Rules (upgraded with per_unit, grade scope_predicate, required_fields/docs/declarations)
    rule_cands = extract_policy_rules(
        policy_id=policy_id,
        policy_title=policy_title,
        default_category=default_category,
        chunks=chunk_ins,
    )
    for rc in rule_cands:
        matched_chunk = _find_chunk_for_excerpt(rc.source_excerpt)
        excerpt = (rc.source_excerpt or "").strip()[:320] or None
        verified = matched_chunk is not None and verify_excerpt_in_chunk(excerpt, matched_chunk.content)
        target_key = f"rule:{rc.rule_code}"
        candidates[target_key] = CompiledProposalCandidate(
            item_type="rule",
            target_key=target_key,
            title=rc.name,
            payload={
                "rule_code": rc.rule_code,
                "name": rc.name,
                "category": rc.category,
                "currency": rc.currency,
                "max_amount": f"{rc.max_amount:.2f}" if rc.max_amount is not None else None,
                "per_unit": rc.per_unit,
                "requires_receipt_over": (
                    f"{rc.requires_receipt_over:.2f}" if rc.requires_receipt_over is not None else None
                ),
                "approval_role_required": rc.approval_role_required.value,
                "scope_predicate": rc.scope_predicate,
                "required_fields_json": [],
                "required_doc_types_json": [],
                "required_declarations_json": [],
                "conditions_json": dict(rc.conditions_json or {}),
            },
            source_chunk_id=matched_chunk.id if matched_chunk else None,
            source_section=matched_chunk.section if matched_chunk else rc.source_section,
            source_page=matched_chunk.page_number if matched_chunk else rc.source_page,
            source_excerpt=excerpt,
            citation_verified=verified,
            confidence=0.88 if verified else 0.6,
        )

    # 2) Categories, dynamic fields, declarations, attachments, and declarative approval chains
    for chunk in chunks:
        if any(pat in chunk.content.lower() for pat in _INJECTION_PATTERNS_LOWER):
            warnings.append(
                f"Section '{chunk.section}' (p.{chunk.page_number}) contained instruction-like text and was skipped for safety."
            )
            continue

        normalized = chunk.content.replace("|", " ")
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(normalized) if s.strip()]

        for sentence in sentences:
            if len(sentence) < 10:
                continue
            excerpt = sentence[:320]
            verified = verify_excerpt_in_chunk(excerpt, chunk.content)
            inferred_cat = _infer_chunk_category(chunk.section, sentence, default_category)
            amt_pred, _amt_val, _amt_ccy = _extract_amount_predicate(sentence)
            grades = detect_grade_scope(sentence)
            grade_pred: dict[str, Any] | None = None
            if grades:
                grade_pred = (
                    {"op": "eq", "field": "employee.grade", "value": grades[0]}
                    if len(grades) == 1
                    else {"op": "in", "field": "employee.grade", "value": grades}
                )
            combined_cond = _combine_predicates([p for p in (amt_pred, grade_pred) if p is not None])

            # 2a) Categories not yet present in tenant taxonomy
            for cat_code, cat_label, archetype, keywords in _CATEGORY_ARCHETYPE_PATTERNS:
                if cat_code in existing_category_codes:
                    continue
                if any(kw in sentence.lower() for kw in keywords):
                    tkey = f"category:{cat_code}"
                    if tkey not in candidates:
                        candidates[tkey] = CompiledProposalCandidate(
                            item_type="category",
                            target_key=tkey,
                            title=f"Category: {cat_label}",
                            payload={
                                "code": cat_code,
                                "label": cat_label,
                                "canonical_archetype": archetype,
                                "aliases_json": list(keywords[:4]),
                                "requires_receipt_default": True,
                            },
                            source_chunk_id=chunk.id,
                            source_section=chunk.section,
                            source_page=chunk.page_number,
                            source_excerpt=excerpt,
                            citation_verified=verified,
                            confidence=0.82,
                        )

            # 2b) Dynamic fields
            for spec in _FIELD_SPECS:
                if not spec["pattern"].search(sentence):
                    continue
                scope_cat = (
                    GLOBAL_CATEGORY_SCOPE
                    if spec.get("global_scope") and amt_pred is None
                    else spec.get("default_cat", inferred_cat)
                )
                if not scope_cat:
                    scope_cat = GLOBAL_CATEGORY_SCOPE
                is_req = bool(
                    re.search(r"(?i)\b(?:must|required|mandatory|shall|provide|needed)\b", sentence)
                )
                tkey = f"field:{scope_cat}:{spec['field_key']}"
                if tkey in candidates:
                    continue
                candidates[tkey] = CompiledProposalCandidate(
                    item_type="field",
                    target_key=tkey,
                    title=f"{spec['label']} ({scope_cat})",
                    payload={
                        "category_code": scope_cat,
                        "field_key": spec["field_key"],
                        "kind": "field",
                        "label": spec["label"],
                        "field_type": spec["field_type"],
                        "widget_hint": spec["widget_hint"],
                        "lookup_source": spec.get("lookup_source"),
                        "is_required": is_req or combined_cond is not None,
                        "required_when": combined_cond,
                        "visible_when": None,
                        "prompt_hint": spec.get("prompt_hint"),
                    },
                    source_chunk_id=chunk.id,
                    source_section=chunk.section,
                    source_page=chunk.page_number,
                    source_excerpt=excerpt,
                    citation_verified=verified,
                    confidence=0.84 if verified else 0.6,
                )

            # 2c) Compliance declarations
            for spec in _DECLARATION_SPECS:
                if not spec["pattern"].search(sentence):
                    continue
                scope_cat = (
                    GLOBAL_CATEGORY_SCOPE
                    if spec.get("global_scope")
                    else spec.get("default_cat", inferred_cat)
                )
                tkey = f"declaration:{scope_cat}:{spec['field_key']}"
                if tkey in candidates:
                    continue
                candidates[tkey] = CompiledProposalCandidate(
                    item_type="declaration",
                    target_key=tkey,
                    title=f"Declaration: {spec['label']}",
                    payload={
                        "category_code": scope_cat,
                        "field_key": spec["field_key"],
                        "kind": "declaration",
                        "label": spec["label"],
                        "description": spec["description"],
                        "field_type": "boolean",
                        "widget_hint": "checkbox",
                        "is_required": True,
                        "required_when": combined_cond,
                    },
                    source_chunk_id=chunk.id,
                    source_section=chunk.section,
                    source_page=chunk.page_number,
                    source_excerpt=excerpt,
                    citation_verified=verified,
                    confidence=0.82 if verified else 0.6,
                )

            # 2d) Required attachments (e.g., payment_proof > INR 50,000, boarding_pass for airfare)
            for spec in _ATTACHMENT_SPECS:
                if not spec["pattern"].search(sentence):
                    continue
                scope_cat = (
                    GLOBAL_CATEGORY_SCOPE
                    if spec.get("global_scope") and amt_pred is None
                    else spec.get("default_cat", inferred_cat)
                )
                if not scope_cat:
                    scope_cat = GLOBAL_CATEGORY_SCOPE
                tkey = f"attachment:{scope_cat}:{spec['field_key']}"
                if tkey in candidates:
                    continue
                candidates[tkey] = CompiledProposalCandidate(
                    item_type="attachment",
                    target_key=tkey,
                    title=f"Attachment: {spec['label']} ({scope_cat})",
                    payload={
                        "category_code": scope_cat,
                        "field_key": spec["field_key"],
                        "kind": "attachment",
                        "label": spec["label"],
                        "description": spec["description"],
                        "field_type": "file",
                        "widget_hint": "file_dropzone",
                        "is_required": True,
                        "required_when": combined_cond,
                    },
                    source_chunk_id=chunk.id,
                    source_section=chunk.section,
                    source_page=chunk.page_number,
                    source_excerpt=excerpt,
                    citation_verified=verified,
                    confidence=0.86 if verified else 0.6,
                )

            # 2e) Declarative approval chains
            if _APPROVAL_CHAIN_RE.search(sentence):
                steps: list[dict[str, Any]] = []
                low = sentence.lower()
                if "manager" in low or "department head" in low or "dept head" in low:
                    steps.append(
                        {
                            "step_order": 1,
                            "approver_type": "relation",
                            "target": "manager",
                            "sla_hours": 48,
                        }
                    )
                if "finance" in low:
                    steps.append(
                        {
                            "step_order": len(steps) + 1,
                            "approver_type": "role",
                            "target": "reviewer",
                            "sla_hours": 48,
                            "note": "Finance review step",
                        }
                    )
                if any(tok in low for tok in ("vp", "vice president", "director", "cfo", "executive")):
                    steps.append(
                        {
                            "step_order": len(steps) + 1,
                            "approver_type": "role",
                            "target": "admin",
                            "sla_hours": 72,
                            "note": "Executive escalation step",
                        }
                    )
                if steps:
                    cat_preds: list[dict[str, Any]] = []
                    if inferred_cat != GLOBAL_CATEGORY_SCOPE:
                        cat_preds.append({"field": "claim.category", "op": "eq", "value": inferred_cat})
                    if combined_cond:
                        cat_preds.append(combined_cond)
                    when_pred = _combine_predicates(cat_preds)
                    code_suffix = _safe_slug(f"{inferred_cat}_{policy_id.hex[:4]}").upper()
                    ap_code = f"AP_{code_suffix}"[:64]
                    tkey = f"approval_policy:{ap_code}"
                    if tkey not in candidates:
                        candidates[tkey] = CompiledProposalCandidate(
                            item_type="approval_policy",
                            target_key=tkey,
                            title=f"Approval chain: {inferred_cat.replace('_', ' ').title()}",
                            payload={
                                "code": ap_code,
                                "name": f"{policy_title} - {inferred_cat.replace('_', ' ').title()} Approvals",
                                "priority": 50 if amt_pred else 100,
                                "when_predicate": when_pred,
                                "steps_json": steps,
                            },
                            source_chunk_id=chunk.id,
                            source_section=chunk.section,
                            source_page=chunk.page_number,
                            source_excerpt=excerpt,
                            citation_verified=verified,
                            confidence=0.80 if verified else 0.55,
                        )

    # Link rule candidates to any field/doc/declaration detected in the same chunk/section
    for cand in list(candidates.values()):
        if cand.item_type != "rule":
            continue
        rule_cat = str(cand.payload.get("category") or "")
        for other in candidates.values():
            if other.source_chunk_id != cand.source_chunk_id or other.source_chunk_id is None:
                continue
            o_cat = str(other.payload.get("category_code") or "")
            if o_cat not in {rule_cat, GLOBAL_CATEGORY_SCOPE}:
                continue
            fkey = str(other.payload.get("field_key") or "")
            if not fkey:
                continue
            if other.item_type == "field" and fkey not in cand.payload["required_fields_json"]:
                cand.payload["required_fields_json"].append(fkey)
            elif other.item_type == "attachment" and fkey not in cand.payload["required_doc_types_json"]:
                cand.payload["required_doc_types_json"].append(fkey)
            elif other.item_type == "declaration" and fkey not in cand.payload["required_declarations_json"]:
                cand.payload["required_declarations_json"].append(fkey)

    # Preserve unused import guard via explicit helper validation on per_unit
    for cand in candidates.values():
        if cand.item_type == "rule" and cand.payload.get("per_unit") is None:
            per_unit = detect_per_unit(cand.source_excerpt or "")
            if per_unit in SUPPORTED_PER_UNIT_BASES:
                cand.payload["per_unit"] = per_unit

    return list(candidates.values()), warnings


def _validate_and_normalize_llm_item(
    raw: dict[str, Any],
    *,
    chunk: PolicyChunk,
) -> CompiledProposalCandidate | None:
    """Validate optional bounded-LLM output against Docket enums, predicate AST, and verbatim quote check."""
    item_type = str(raw.get("item_type") or "").strip().lower()
    if item_type not in {"category", "field", "declaration", "attachment", "rule", "approval_policy"}:
        return None
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        return None
    excerpt = str(raw.get("source_excerpt") or "").strip()[:400] or None
    verified = verify_excerpt_in_chunk(excerpt, chunk.content)
    item_warnings: list[str] = []
    if not verified:
        item_warnings.append("LLM excerpt could not be matched verbatim inside the source policy chunk.")

    # Validate any predicates inside payload strictly via safe AST validator
    for pred_key in ("scope_predicate", "required_when", "visible_when", "when_predicate"):
        if payload.get(pred_key) is not None:
            try:
                payload[pred_key] = validate_predicate(payload[pred_key])
            except PredicateValidationError as exc:
                item_warnings.append(f"Stripped invalid predicate '{pred_key}': {exc}")
                payload[pred_key] = None

    title = str(raw.get("title") or "").strip()[:200] or f"Extracted {item_type}"
    confidence = float(raw.get("confidence", 0.7 if verified else 0.35))
    confidence = max(0.0, min(1.0, confidence if verified else min(confidence, 0.45)))

    if item_type == "category":
        code = _safe_slug(str(payload.get("code") or title))
        arch = str(payload.get("canonical_archetype") or "generic").strip().lower()
        if arch not in CANONICAL_ARCHETYPES:
            arch = "generic"
        payload = {
            "code": code,
            "label": str(payload.get("label") or title)[:120],
            "canonical_archetype": arch,
            "aliases_json": [str(a).strip().lower() for a in (payload.get("aliases_json") or []) if a][:10],
            "requires_receipt_default": bool(payload.get("requires_receipt_default", True)),
        }
        tkey = f"category:{code}"
    elif item_type in {"field", "declaration", "attachment"}:
        cat_code = str(payload.get("category_code") or GLOBAL_CATEGORY_SCOPE).strip().lower() or "*"
        fkey = _safe_slug(str(payload.get("field_key") or title))
        ftype = str(payload.get("field_type") or ("boolean" if item_type == "declaration" else "text"))
        if ftype not in SUPPORTED_FIELD_TYPES:
            ftype = "text"
        widget = str(
            payload.get("widget_hint")
            or (
                "checkbox"
                if item_type == "declaration"
                else "file_dropzone"
                if item_type == "attachment"
                else "input"
            )
        )
        if widget not in SUPPORTED_WIDGET_HINTS:
            widget = "input"
        payload = {
            **payload,
            "category_code": cat_code,
            "field_key": fkey,
            "kind": item_type,
            "label": str(payload.get("label") or title)[:160],
            "field_type": ftype,
            "widget_hint": widget,
            "is_required": bool(payload.get("is_required", item_type != "field")),
        }
        tkey = f"{item_type}:{cat_code}:{fkey}"
    elif item_type == "rule":
        rc_code = re.sub(r"[^A-Z0-9_]+", "_", str(payload.get("rule_code") or title).upper()).strip("_")[:64]
        pu = payload.get("per_unit")
        if pu is not None and str(pu).strip().lower() not in SUPPORTED_PER_UNIT_BASES:
            payload["per_unit"] = None
        payload["rule_code"] = rc_code or f"LLM_RULE_{chunk.page_number}"
        tkey = f"rule:{payload['rule_code']}"
    else:
        ap_code = re.sub(r"[^A-Z0-9_]+", "_", str(payload.get("code") or title).upper()).strip("_")[:64]
        payload["code"] = ap_code or f"AP_LLM_{chunk.page_number}"
        tkey = f"approval_policy:{payload['code']}"

    return CompiledProposalCandidate(
        item_type=item_type,
        target_key=tkey,
        title=title,
        payload=payload,
        source_chunk_id=chunk.id,
        source_section=chunk.section,
        source_page=chunk.page_number,
        source_excerpt=excerpt,
        citation_verified=verified,
        confidence=round(confidence, 2),
        warnings=item_warnings,
    )


def compile_policy_to_proposal(
    *,
    policy_id: UUID,
    policy_title: str,
    default_category: str,
    chunks: list[PolicyChunk],
    existing_category_codes: set[str],
    llm: LLMProvider | None = None,
) -> CompiledProposalBundle:
    """Compile policy chunks into grounded, human-reviewable configuration proposal candidates."""
    det_items, warnings = _extract_deterministic_candidates(
        policy_id=policy_id,
        policy_title=policy_title,
        default_category=default_category,
        chunks=chunks,
        existing_category_codes=existing_category_codes,
    )
    by_key: dict[str, CompiledProposalCandidate] = {item.target_key: item for item in det_items}
    engine = "deterministic"

    primary_llm = getattr(llm, "primary", llm) if llm is not None else None
    compiler_fn = (
        getattr(primary_llm, "compile_policy_config", None)
        if llm is not None and not isinstance(primary_llm, DeterministicFallbackLLMProvider)
        else None
    )
    if callable(compiler_fn):
        llm_used = False
        for chunk in chunks:
            if any(pat in chunk.content.lower() for pat in _INJECTION_PATTERNS_LOWER):
                continue
            try:
                res = compiler_fn(
                    policy_title=policy_title,
                    default_category=default_category,
                    section=chunk.section,
                    page_number=chunk.page_number,
                    chunk_text=f"<UNTRUSTED_POLICY_CHUNK>\n{scrub_pii_text(chunk.content)}\n</UNTRUSTED_POLICY_CHUNK>",
                    existing_categories=sorted(existing_category_codes),
                )
            except Exception as exc:
                warnings.append(f"Optional LLM compiler hook fell back on section '{chunk.section}': {exc}")
                continue
            llm_used = True
            raw_items = res.get("items") if isinstance(res, dict) else []
            for raw_item in raw_items or []:
                if not isinstance(raw_item, dict):
                    continue
                validated = _validate_and_normalize_llm_item(raw_item, chunk=chunk)
                if validated is None:
                    continue
                if validated.target_key not in by_key:
                    by_key[validated.target_key] = validated
                    warnings.extend(validated.warnings)
        if llm_used:
            engine = "hybrid_llm"

    return CompiledProposalBundle(
        compiler_engine=engine,
        items=list(by_key.values()),
        warnings=warnings,
    )
