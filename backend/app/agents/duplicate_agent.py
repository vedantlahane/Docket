"""Deterministic Duplicate Detection Agent backed by search_fingerprints tool."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from dateutil import parser as date_parser
from sqlalchemy.orm import Session

from backend.app.agents.tools import SearchFingerprintsIn, search_fingerprints
from backend.app.core.config import Settings, get_settings
from backend.app.schemas.common import AgentType, FindingSeverity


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


def run_duplicate_agent(
    db: Session,
    *,
    claim_ctx: dict[str, Any],
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Detect exact, SHA-256 document-hash, cross-employee, and rapidfuzz duplicates."""
    cfg = settings or get_settings()
    claim_id = UUID(str(claim_ctx["claim_id"]))
    raw_submitter = claim_ctx.get("submitter_id")
    submitter_id = UUID(str(raw_submitter)) if raw_submitter else None

    search_res = search_fingerprints(
        db,
        SearchFingerprintsIn(
            claim_id=claim_id,
            submitter_id=submitter_id,
            vendor_name=claim_ctx.get("vendor_name"),
            invoice_number=claim_ctx.get("invoice_number"),
            invoice_date=_parse_date(claim_ctx.get("invoice_date")),
            total_amount=_to_decimal(claim_ctx.get("total_amount")),
            currency=str(claim_ctx.get("currency") or "USD").strip().upper(),
            document_checksums=[str(c) for c in (claim_ctx.get("document_checksums") or []) if c],
            history_days=cfg.duplicate_history_days,
        ),
    )

    findings: list[dict[str, Any]] = []
    for match in search_res.matches:
        diffs_json = [d.model_dump(mode="json") for d in match.differences]
        structured = {
            "matched_claim_id": str(match.matched_claim_id),
            "matched_claim_number": match.matched_claim_number,
            "matched_submitter_id": str(match.matched_submitter_id),
            "cross_employee": match.cross_employee,
            "match_type": match.match_type,
            "similarity_score": match.similarity_score,
            "vendor_similarity": match.vendor_similarity,
            "invoice_similarity": match.invoice_similarity,
            "matched_total_amount": str(match.total_amount),
            "matched_currency": match.currency,
            "differences": diffs_json,
        }

        if match.match_type == "document_hash":
            prefix = (
                "Cross-employee identical document upload"
                if match.cross_employee
                else "Identical document upload"
            )
            findings.append(
                {
                    "agent_type": AgentType.DUPLICATE.value,
                    "severity": FindingSeverity.CRITICAL.value,
                    "rule_code": "DOCUMENT_HASH_DUPLICATE",
                    "source_field_key": "vendor_name",
                    "title": f"{prefix}: {match.matched_claim_number}",
                    "explanation": (
                        f"Uploaded document SHA-256 matches claim {match.matched_claim_number} "
                        f"({match.vendor_name or 'Unknown vendor'}, {match.total_amount:.2f} {match.currency})"
                        + (" submitted by a different employee." if match.cross_employee else ".")
                    ),
                    "citations": [],
                    "structured_output": structured,
                }
            )
        elif match.match_type == "exact":
            prefix = "Cross-employee exact duplicate" if match.cross_employee else "Exact duplicate claim"
            findings.append(
                {
                    "agent_type": AgentType.DUPLICATE.value,
                    "severity": FindingSeverity.CRITICAL.value,
                    "rule_code": "EXACT_DUPLICATE_CLAIM",
                    "source_field_key": "invoice_number",
                    "title": f"{prefix}: {match.matched_claim_number}",
                    "explanation": (
                        f"Claim matches {match.matched_claim_number} on normalized fingerprint or "
                        f"vendor+invoice_number ({match.vendor_name or 'Unknown'} / "
                        f"{match.invoice_number or 'N/A'})"
                        + (" across different employees." if match.cross_employee else ".")
                    ),
                    "citations": [],
                    "structured_output": structured,
                }
            )
        else:
            severity = (
                FindingSeverity.VIOLATION.value if match.cross_employee else FindingSeverity.WARNING.value
            )
            rule_code = (
                "CROSS_EMPLOYEE_FUZZY_DUPLICATE" if match.cross_employee else "FUZZY_DUPLICATE_CANDIDATE"
            )
            label = (
                "Cross-employee potential duplicate" if match.cross_employee else "Potential fuzzy duplicate"
            )
            findings.append(
                {
                    "agent_type": AgentType.DUPLICATE.value,
                    "severity": severity,
                    "rule_code": rule_code,
                    "source_field_key": "vendor_name",
                    "title": f"{label} of {match.matched_claim_number}",
                    "explanation": (
                        f"Vendor similarity {match.vendor_similarity:.2f} and invoice similarity "
                        f"{match.invoice_similarity:.2f} with {match.matched_claim_number} "
                        f"({match.vendor_name or 'Unknown'}, {match.total_amount:.2f} {match.currency})."
                    ),
                    "citations": [],
                    "structured_output": structured,
                }
            )

    if not findings:
        findings.append(
            {
                "agent_type": AgentType.DUPLICATE.value,
                "severity": FindingSeverity.INFO.value,
                "rule_code": "NO_DUPLICATE_FOUND",
                "source_field_key": None,
                "title": "No duplicate claims detected",
                "explanation": (
                    f"Scanned {search_res.candidates_scanned} historical claims over the past "
                    f"{cfg.duplicate_history_days} days; no exact, document-hash, or fuzzy matches found."
                ),
                "citations": [],
                "structured_output": {
                    "candidates_scanned": search_res.candidates_scanned,
                    "history_days": cfg.duplicate_history_days,
                },
            }
        )

    return findings
