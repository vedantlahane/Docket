"""B. Duplicate Detection Agent (Section 7)."""

from __future__ import annotations

import difflib
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Claim
from backend.app.schemas.common import AgentType, ClaimStatus, FindingSeverity
from backend.app.services.claim_service import compute_claim_fingerprint


def _to_decimal(val: Any) -> Decimal:
    try:
        return Decimal(str(val or "0.00"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _parse_iso_date(val: Any) -> date | None:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()


def run_duplicate_agent(
    db: Session,
    *,
    claim_ctx: dict[str, Any],
) -> list[dict[str, Any]]:
    """Detect exact and fuzzy duplicate claims across historical non-rejected claims (D1 -> D4)."""
    claim_id = UUID(str(claim_ctx["claim_id"]))
    vendor_name = (claim_ctx.get("vendor_name") or "").strip()
    invoice_number = (claim_ctx.get("invoice_number") or "").strip()
    invoice_date = _parse_iso_date(claim_ctx.get("invoice_date"))
    total_amount = _to_decimal(claim_ctx.get("total_amount"))

    # D1: Generate fingerprint
    fingerprint = compute_claim_fingerprint(
        vendor_name=vendor_name or None,
        total_amount=total_amount,
        invoice_date=invoice_date,
        invoice_number=invoice_number or None,
    )

    candidates = list(
        db.scalars(
            select(Claim).where(
                Claim.id != claim_id,
                Claim.status != ClaimStatus.REJECTED,
            )
        ).all()
    )

    findings: list[dict[str, Any]] = []
    exact_matched_ids: set[UUID] = set()

    # D2: Exact Match Search (fingerprint or normalized vendor + invoice number)
    norm_vendor = vendor_name.lower()
    norm_inv = invoice_number.lower()
    for other in candidates:
        other_vendor = (other.vendor_name or "").strip().lower()
        other_inv = (other.invoice_number or "").strip().lower()
        is_fp_match = fingerprint is not None and other.fingerprint == fingerprint
        is_inv_match = bool(
            norm_vendor and norm_inv and other_vendor == norm_vendor and other_inv == norm_inv
        )
        if is_fp_match or is_inv_match:
            exact_matched_ids.add(other.id)
            findings.append(
                {
                    "agent_type": AgentType.DUPLICATE.value,
                    "severity": FindingSeverity.CRITICAL.value,
                    "rule_code": "EXACT_DUPLICATE_CLAIM",
                    "title": f"Exact duplicate of {other.claim_number}",
                    "explanation": (
                        f"Matches existing claim {other.claim_number} "
                        f"(vendor='{other.vendor_name}', invoice='{other.invoice_number}', "
                        f"total={other.total_amount:.2f})."
                    ),
                    "citations": [],
                    "structured_output": {
                        "matched_claim_id": str(other.id),
                        "matched_claim_number": other.claim_number,
                        "match_type": "exact",
                        "similarity_score": 1.0,
                    },
                }
            )

    # D3: Fuzzy Similarity Search (Vendor + Amount + Date + Invoice Number)
    for other in candidates:
        if other.id in exact_matched_ids:
            continue
        other_amount = Decimal(str(other.total_amount))
        if total_amount <= Decimal("0.00") and other_amount <= Decimal("0.00"):
            continue
        amount_diff = abs(total_amount - other_amount)
        max_amt = max(total_amount, other_amount, Decimal("1.00"))
        if (amount_diff / max_amt) > Decimal("0.02"):
            continue

        if (
            invoice_date is not None
            and other.invoice_date is not None
            and abs((invoice_date - other.invoice_date).days) > 3
        ):
            continue

        vendor_sim = _similarity(vendor_name, other.vendor_name or "")
        inv_sim = (
            _similarity(invoice_number, other.invoice_number or "")
            if invoice_number and other.invoice_number
            else 0.0
        )
        if vendor_sim >= 0.85 or (vendor_sim >= 0.65 and inv_sim >= 0.80):
            score = round(max(vendor_sim, (vendor_sim + inv_sim) / 2.0), 4)
            findings.append(
                {
                    "agent_type": AgentType.DUPLICATE.value,
                    "severity": FindingSeverity.WARNING.value,
                    "rule_code": "FUZZY_DUPLICATE_CANDIDATE",
                    "title": f"Possible duplicate of {other.claim_number}",
                    "explanation": (
                        f"Similar vendor/amount/date to {other.claim_number} "
                        f"(vendor='{other.vendor_name}', total={other.total_amount:.2f}, "
                        f"similarity={score:.2f})."
                    ),
                    "citations": [],
                    "structured_output": {
                        "matched_claim_id": str(other.id),
                        "matched_claim_number": other.claim_number,
                        "match_type": "fuzzy",
                        "similarity_score": score,
                        "vendor_similarity": round(vendor_sim, 4),
                        "invoice_similarity": round(inv_sim, 4),
                    },
                }
            )

    # D4: Duplicate Candidate Findings summary if clean
    if not findings:
        findings.append(
            {
                "agent_type": AgentType.DUPLICATE.value,
                "severity": FindingSeverity.INFO.value,
                "rule_code": "NO_DUPLICATES_FOUND",
                "title": "No duplicate claims detected",
                "explanation": "No exact fingerprint or fuzzy duplicate candidates matched.",
                "citations": [],
                "structured_output": {"candidates_scanned": len(candidates)},
            }
        )

    return findings
