"""Automated numeric limit, receipt threshold, and approval rule extraction (Section 12)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from backend.app.schemas.common import UserRole
from backend.app.schemas.policy import PolicyChunkIn

_SYMBOL_TO_CURRENCY = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "INR": "INR",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
}

_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("client_entertainment", ("client entertainment", "client meal", "client dinner", "hosting")),
    ("lodging", ("lodging", "hotel", "accommodation", "nightly room", "stay", "room tariff")),
    ("meals", ("meals", "meal", "dining", "breakfast", "lunch", "dinner", "per diem")),
    ("airfare", ("airfare", "flight", "airline", "economy", "cabin")),
    (
        "ground_transport",
        ("ground transport", "taxi", "rideshare", "uber", "lyft", "cab", "mileage", "train", "rail"),
    ),
    ("telecom", ("telecom", "internet", "broadband", "mobile", "phone", "wifi")),
    ("medical", ("medical", "pharmacy", "hospital", "clinic", "health", "prescription")),
    ("software", ("software", "saas", "subscription", "cloud")),
    ("equipment", ("equipment", "hardware", "laptop", "monitor")),
    ("travel", ("travel", "itinerary", "trip")),
)

_CAP_PATTERN = re.compile(
    r"(?i)(?:cap|limit|maximum|max(?:\s+amount)?|allowance|up\s+to|not\s+exceed)\s*"
    r"(?:is|of|at|:|=)?\s*(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?(?=\s|[.,;)\n]|$)"
)

_RECEIPT_OVER_PATTERN = re.compile(
    r"(?i)(?:receipts?|folios?)\s+(?:are\s+)?(?:required|mandatory|needed)\s+"
    r"(?:for\s+(?:all\s+)?(?:expenses|claims|items|purchases)\s+)?"
    r"(?:over|above|exceeding|>)\s*(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?(?=\s|[.,;)\n]|$)"
)

_ALWAYS_RECEIPT_PATTERN = re.compile(
    r"(?i)(?:itemized\s+receipt|receipts?\s+(?:are\s+)?(?:always\s+)?mandatory)"
)

_ADMIN_APPROVAL_PATTERN = re.compile(r"(?i)\b(?:admin|vp|vice president|executive|cfo|director)\s+approval\b")
_MANAGER_APPROVAL_PATTERN = re.compile(
    r"(?i)\b(?:manager|dept_head|department\s+head|finance(?:\s+head)?)\s+approval\b"
)
_PER_UNIT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("per_night", re.compile(r"(?i)\b(?:per|a)\s+night\b|/night\b|\bnightly\b")),
    ("per_day", re.compile(r"(?i)\b(?:per|a)\s+day\b|/day\b|\bdaily\b")),
    ("per_person", re.compile(r"(?i)\b(?:per|a)\s+(?:person|attendee|guest|head|employee)\b|/person\b")),
    ("per_km", re.compile(r"(?i)\b(?:per|a)\s+(?:km|kilometer|kilometre)\b|/km\b")),
)
_GRADE_CODE_PATTERN = re.compile(
    r"\b(?:grade|band|level)\s+([A-Z]\d{1,2}|L\d{1,2}|E\d{1,2}|M\d{1,2})\b", re.I
)


def detect_per_unit(text: str) -> str | None:
    """Detect structured spend-limit unit basis from policy prose."""
    for unit, pattern in _PER_UNIT_PATTERNS:
        if pattern.search(text):
            return unit
    return None


def detect_grade_scope(text: str) -> list[str]:
    """Detect explicit employee grade/level tokens mentioned in a policy sentence."""
    matches = _GRADE_CODE_PATTERN.findall(text)
    if not matches:
        return []
    seen: list[str] = []
    for token in matches:
        up = token.upper()
        if up not in seen:
            seen.append(up)
    return seen


@dataclass(frozen=True)
class ExtractedRuleCandidate:
    """Draft structured policy rule pending Policy Administrator verification."""

    rule_code: str
    name: str
    category: str
    max_amount: Decimal | None
    currency: str
    requires_receipt_over: Decimal | None
    approval_role_required: UserRole
    conditions_json: dict[str, Any] = field(default_factory=dict)
    per_unit: str | None = None
    scope_predicate: dict[str, Any] | None = None
    source_excerpt: str | None = None
    source_section: str | None = None
    source_page: int | None = None


def _parse_money(prefix: str | None, raw_number: str, suffix: str | None) -> tuple[Decimal | None, str]:
    cleaned = raw_number.replace(",", "").strip()
    try:
        amount = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None, "USD"
    raw_token = (prefix or suffix or "").strip().upper()
    currency = _SYMBOL_TO_CURRENCY.get(raw_token, "USD")
    return amount, currency


_SENTENCE_SPLIT_RE = re.compile(r"(?<!\bRs\.)(?<!\brs\.)(?<!\bPvt\.)(?<!\bLtd\.)(?<=[.!?])\s+|\n+")


def _infer_category(text: str, default_category: str) -> str:
    lowered = text.lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        if any(kw in lowered for kw in keywords):
            return category
    return default_category.strip().lower()


def extract_policy_rules(
    *,
    policy_id: UUID,
    policy_title: str,
    default_category: str,
    chunks: list[PolicyChunkIn],
) -> list[ExtractedRuleCandidate]:
    """Identify numeric spend limits, receipt thresholds, and approval roles from chunks."""
    short_policy = policy_id.hex[:6].upper()
    merged_by_key: dict[tuple[str, str, tuple[str, ...]], dict[str, Any]] = {}

    for chunk in chunks:
        section_fallback = _infer_category(chunk.section, default_category)
        normalized_content = chunk.content.replace("|", " ")
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(normalized_content) if s.strip()]

        for sentence in sentences:
            cap_match = _CAP_PATTERN.search(sentence)
            receipt_match = _RECEIPT_OVER_PATTERN.search(sentence)
            always_receipt = _ALWAYS_RECEIPT_PATTERN.search(sentence) is not None

            if not cap_match and not receipt_match and not always_receipt:
                continue

            category = _infer_category(sentence, section_fallback)
            max_amount: Decimal | None = None
            requires_receipt_over: Decimal | None = None
            default_ccy = (
                "INR" if ("₹" in chunk.content or "Rs." in chunk.content or "INR" in chunk.content) else "USD"
            )
            currency = default_ccy

            if cap_match:
                max_amount, currency = _parse_money(
                    cap_match.group(1), cap_match.group(2), cap_match.group(3)
                )
            if receipt_match:
                requires_receipt_over, rec_curr = _parse_money(
                    receipt_match.group(1), receipt_match.group(2), receipt_match.group(3)
                )
                if not cap_match:
                    currency = rec_curr
            elif always_receipt:
                requires_receipt_over = Decimal("0.00")

            if max_amount is None and requires_receipt_over is None:
                continue

            approval_role = UserRole.ADMIN if _ADMIN_APPROVAL_PATTERN.search(sentence) else UserRole.REVIEWER
            approval_tier = (
                "executive"
                if approval_role == UserRole.ADMIN
                else ("manager" if _MANAGER_APPROVAL_PATTERN.search(sentence) else "standard")
            )

            per_unit = detect_per_unit(sentence)
            grades = detect_grade_scope(sentence)
            scope_predicate: dict[str, Any] | None = None
            if grades:
                scope_predicate = (
                    {"op": "eq", "field": "employee.grade", "value": grades[0]}
                    if len(grades) == 1
                    else {"op": "in", "field": "employee.grade", "value": grades}
                )
            excerpt = sentence[:320]

            key = (category, currency, tuple(grades))
            entry = merged_by_key.get(key)
            if entry is None:
                merged_by_key[key] = {
                    "category": category,
                    "currency": currency,
                    "max_amount": max_amount,
                    "requires_receipt_over": requires_receipt_over,
                    "approval_role_required": approval_role,
                    "approval_tier": approval_tier,
                    "per_unit": per_unit,
                    "scope_predicate": scope_predicate,
                    "source_excerpt": excerpt,
                    "section": chunk.section,
                    "page_number": chunk.page_number,
                }
            else:
                if max_amount is not None and (
                    entry["max_amount"] is None or max_amount < entry["max_amount"]
                ):
                    entry["max_amount"] = max_amount
                    entry["source_excerpt"] = excerpt
                    if per_unit is not None:
                        entry["per_unit"] = per_unit
                elif entry["per_unit"] is None and per_unit is not None:
                    entry["per_unit"] = per_unit
                if requires_receipt_over is not None and (
                    entry["requires_receipt_over"] is None
                    or requires_receipt_over < entry["requires_receipt_over"]
                ):
                    entry["requires_receipt_over"] = requires_receipt_over
                if approval_role == UserRole.ADMIN:
                    entry["approval_role_required"] = UserRole.ADMIN
                    entry["approval_tier"] = "executive"

    candidates: list[ExtractedRuleCandidate] = []
    for idx, entry in enumerate(merged_by_key.values(), start=1):
        cat_token = re.sub(r"[^A-Z0-9]+", "_", entry["category"].upper()).strip("_")
        rule_code = f"AUTO_{cat_token}_{short_policy}_{idx}"
        candidates.append(
            ExtractedRuleCandidate(
                rule_code=rule_code[:64],
                name=f"{policy_title} - {entry['category'].replace('_', ' ').title()} Rule",
                category=entry["category"],
                max_amount=entry["max_amount"],
                currency=entry["currency"],
                requires_receipt_over=entry["requires_receipt_over"],
                approval_role_required=entry["approval_role_required"],
                per_unit=entry["per_unit"],
                scope_predicate=entry["scope_predicate"],
                source_excerpt=entry["source_excerpt"],
                source_section=entry["section"],
                source_page=entry["page_number"],
                conditions_json={
                    "auto_extracted": True,
                    "source_section": entry["section"],
                    "source_page": entry["page_number"],
                    "approval_tier": entry["approval_tier"],
                },
            )
        )
    return candidates
