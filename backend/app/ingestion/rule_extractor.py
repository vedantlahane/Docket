"""Automated numeric limit, receipt threshold, and approval rule extraction (Section 12)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from backend.app.schemas.common import UserRole
from backend.app.schemas.policy import PolicyChunkIn

_SYMBOL_TO_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}

_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("lodging", ("lodging", "hotel", "accommodation", "nightly room", "stay")),
    ("meals", ("meal", "meals", "dining", "breakfast", "lunch", "dinner", "per diem")),
    ("airfare", ("airfare", "flight", "airline", "economy", "cabin")),
    ("ground_transport", ("ground transport", "taxi", "rideshare", "uber", "lyft", "mileage", "train", "rail")),
    ("software", ("software", "saas", "subscription", "cloud")),
    ("equipment", ("equipment", "hardware", "laptop", "monitor")),
)

_CAP_PATTERN = re.compile(
    r"(?i)(?:cap|limit|maximum|max(?:\s+amount)?|allowance|up\s+to|not\s+exceed)\s*"
    r"(?:is|of|at|:)?\s*([$€£])?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(USD|EUR|GBP)?\b"
)

_RECEIPT_OVER_PATTERN = re.compile(
    r"(?i)(?:receipts?|folios?)\s+(?:are\s+)?(?:required|mandatory|needed)\s+"
    r"(?:for\s+(?:all\s+)?(?:expenses|claims|items|purchases)\s+)?"
    r"(?:over|above|exceeding|>)\s*([$€£])?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(USD|EUR|GBP)?\b"
)

_ALWAYS_RECEIPT_PATTERN = re.compile(
    r"(?i)(?:itemized\s+receipt|receipts?\s+(?:are\s+)?(?:always\s+)?mandatory)"
)

_ADMIN_APPROVAL_PATTERN = re.compile(
    r"(?i)\b(?:admin|vp|vice president|executive|cfo|director)\s+approval\b"
)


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


def _parse_money(symbol: str | None, raw_number: str, code: str | None) -> tuple[Decimal | None, str]:
    cleaned = raw_number.replace(",", "").strip()
    try:
        amount = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None, "USD"
    currency = (code or _SYMBOL_TO_CURRENCY.get(symbol or "", "USD")).upper()
    return amount, currency


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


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
    merged_by_key: dict[tuple[str, str], dict[str, Any]] = {}

    for chunk in chunks:
        section_fallback = _infer_category(chunk.section, default_category)
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(chunk.content) if s.strip()]

        for sentence in sentences:
            cap_match = _CAP_PATTERN.search(sentence)
            receipt_match = _RECEIPT_OVER_PATTERN.search(sentence)
            always_receipt = _ALWAYS_RECEIPT_PATTERN.search(sentence) is not None

            if not cap_match and not receipt_match and not always_receipt:
                continue

            category = _infer_category(sentence, section_fallback)
            max_amount: Decimal | None = None
            requires_receipt_over: Decimal | None = None
            currency = "USD"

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

            approval_role = (
                UserRole.ADMIN
                if _ADMIN_APPROVAL_PATTERN.search(sentence)
                else UserRole.REVIEWER
            )

            key = (category, currency)
            entry = merged_by_key.get(key)
            if entry is None:
                merged_by_key[key] = {
                    "category": category,
                    "currency": currency,
                    "max_amount": max_amount,
                    "requires_receipt_over": requires_receipt_over,
                    "approval_role_required": approval_role,
                    "section": chunk.section,
                    "page_number": chunk.page_number,
                }
            else:
                if max_amount is not None and (
                    entry["max_amount"] is None or max_amount < entry["max_amount"]
                ):
                    entry["max_amount"] = max_amount
                if requires_receipt_over is not None and (
                    entry["requires_receipt_over"] is None
                    or requires_receipt_over < entry["requires_receipt_over"]
                ):
                    entry["requires_receipt_over"] = requires_receipt_over
                if approval_role == UserRole.ADMIN:
                    entry["approval_role_required"] = UserRole.ADMIN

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
                conditions_json={
                    "auto_extracted": True,
                    "source_section": entry["section"],
                    "source_page": entry["page_number"],
                },
            )
        )
    return candidates
