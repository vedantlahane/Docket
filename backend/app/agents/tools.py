"""Named, typed, timeout-guarded, and logged agent tools (Section 6)."""

from __future__ import annotations

import concurrent.futures
import re
import time
from collections.abc import Callable
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field
from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.ocr import OcrAdapter
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.fx import STATIC_FX_VERSION, convert_currency
from backend.app.config_engine.predicates import evaluate_predicate
from backend.app.core.exceptions import TransientProcessingError
from backend.app.core.logging import get_logger, redact_value
from backend.app.db.base import utcnow
from backend.app.db.models import Claim, ClaimDocument, Policy, PolicyRule
from backend.app.schemas.common import ClaimStatus, UserRole
from backend.app.schemas.policy import PolicySearchHitOut, PolicySearchIn
from backend.app.services.claim_service import compute_claim_fingerprint
from backend.app.services.policy_service import PolicyService
from backend.app.services.rule_service import RuleService
from backend.app.utils.image_hash import dhash_hamming_distance

_TOOL_LOGGER = get_logger("docket.tools")
_TOut = TypeVar("_TOut")
_WS_RE = re.compile(r"\s+")
_LEGAL_VENDOR_WORDS_RE = re.compile(
    r"\b(?:private|pvt|limited|ltd|llp|inc|llc|corp|corporation|co|company)\b"
)


def _normalize_vendor_key(name: str | None) -> str:
    if not name:
        return ""
    cleaned = _LEGAL_VENDOR_WORDS_RE.sub(" ", name.lower())
    return re.sub(r"[^a-z0-9]", "", cleaned)


def _normalize_invoice_key(inv: str | None) -> str:
    if not inv:
        return ""
    segments = re.findall(r"[A-Z]+|[0-9]+", inv.upper())
    normalized = [seg.lstrip("0") or "0" if seg.isdigit() else seg for seg in segments]
    return "".join(normalized)


def _vendors_match(a_name: str, b_name: str) -> bool:
    ka = _normalize_vendor_key(a_name)
    kb = _normalize_vendor_key(b_name)
    if not ka or not kb:
        return False
    return ka == kb or ka in kb or kb in ka


def _run_tool_logged(
    tool_name: str,
    args_summary: dict[str, Any],
    fn: Callable[[], _TOut],
    *,
    timeout_seconds: float | None = None,
    use_thread_timeout: bool = False,
) -> _TOut:
    t0 = time.perf_counter()
    safe_args = redact_value(args_summary, redact_sensitive=True)
    _TOOL_LOGGER.info("tool.started", tool=tool_name, args=safe_args)
    try:
        if use_thread_timeout and timeout_seconds is not None:
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = pool.submit(fn)
            try:
                result = future.result(timeout=timeout_seconds)
            except concurrent.futures.TimeoutError as exc:
                raise TransientProcessingError(
                    f"Tool '{tool_name}' exceeded timeout of {timeout_seconds}s."
                ) from exc
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
        else:
            result = fn()
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        _TOOL_LOGGER.warning(
            "tool.failed",
            tool=tool_name,
            duration_ms=elapsed_ms,
            error_type=type(exc).__name__,
        )
        raise

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    _TOOL_LOGGER.info("tool.completed", tool=tool_name, duration_ms=elapsed_ms)
    return result


# ---------------------------------------------------------------------------
# Tool 1: fetch_from_s3
# ---------------------------------------------------------------------------
class FetchFromS3In(BaseModel):
    storage_key: str = Field(..., min_length=1)
    timeout_seconds: float = Field(default=15.0, gt=0.0)


class FetchFromS3Out(BaseModel):
    storage_key: str
    size_bytes: int
    data: bytes


def fetch_from_s3(storage: ObjectStorageBackend, payload: FetchFromS3In) -> FetchFromS3Out:
    """Fetch document bytes from configured S3/local object storage with timeout."""
    raw = _run_tool_logged(
        "fetch_from_s3",
        {"storage_key": payload.storage_key},
        lambda: storage.get_object(payload.storage_key),
        timeout_seconds=payload.timeout_seconds,
        use_thread_timeout=True,
    )
    return FetchFromS3Out(storage_key=payload.storage_key, size_bytes=len(raw), data=raw)


# ---------------------------------------------------------------------------
# Tool 2: ocr_extract
# ---------------------------------------------------------------------------
class OcrExtractIn(BaseModel):
    filename: str
    content_type: str
    data: bytes
    timeout_seconds: float = Field(default=30.0, gt=0.0)


class OcrExtractOut(BaseModel):
    raw_text: str
    confidence: float
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    engine: str
    warnings: list[str] = Field(default_factory=list)


def ocr_extract(ocr: OcrAdapter, payload: OcrExtractIn) -> OcrExtractOut:
    """Run configured OCR extractor on raw document bytes with timeout and redaction."""
    res = _run_tool_logged(
        "ocr_extract",
        {"filename": payload.filename, "content_type": payload.content_type, "size_bytes": len(payload.data)},
        lambda: ocr.extract_document(
            filename=payload.filename,
            content_type=payload.content_type,
            data=payload.data,
        ),
        timeout_seconds=payload.timeout_seconds,
        use_thread_timeout=True,
    )
    return OcrExtractOut(
        raw_text=res.raw_text,
        confidence=res.confidence,
        extracted_fields=res.extracted_fields,
        engine=res.engine,
        warnings=res.warnings,
    )


# ---------------------------------------------------------------------------
# Tool 3: compute_totals (pure Decimal + static FX conversion)
# ---------------------------------------------------------------------------
class LineItemCalcIn(BaseModel):
    quantity: Decimal = Decimal("1")
    unit_price: Decimal = Decimal("0.00")
    amount: Decimal = Decimal("0.00")


class ComputeTotalsIn(BaseModel):
    subtotal: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    total_amount: Decimal = Decimal("0.00")
    discount: Decimal = Decimal("0.00")
    round_off: Decimal = Decimal("0.00")
    allow_tax_inclusive: bool = False
    currency: str = "USD"
    target_fx_currency: str = "INR"
    line_items: list[LineItemCalcIn] = Field(default_factory=list)
    math_tolerance: Decimal = Decimal("0.02")


class ComputeTotalsOut(BaseModel):
    line_items_sum: Decimal | None
    expected_base: Decimal
    line_items_match: bool
    computed_total: Decimal
    totals_match: bool
    tax_inclusive_detected: bool = False
    fx_target_currency: str
    fx_rate: Decimal
    fx_converted_total: Decimal
    fx_version: str = STATIC_FX_VERSION


def compute_totals(payload: ComputeTotalsIn, *, db: Session | None = None) -> ComputeTotalsOut:
    """Recompute line-item and subtotal+tax sums with Decimal and convert to static FX currency."""

    def _calc() -> ComputeTotalsOut:
        subtotal = payload.subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax = payload.tax_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total = payload.total_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        discount = payload.discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        round_off = payload.round_off.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        expected_base = subtotal if subtotal > Decimal("0.00") else (total - tax)

        line_sum: Decimal | None = None
        line_match = True
        if payload.line_items:
            line_sum = sum(
                (
                    item.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    for item in payload.line_items
                ),
                Decimal("0.00"),
            )
            net_line_sum = (line_sum - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            line_match = (
                abs(line_sum - expected_base) <= payload.math_tolerance
                or abs(net_line_sum - expected_base) <= payload.math_tolerance
                or (
                    payload.allow_tax_inclusive
                    and tax > Decimal("0.00")
                    and (
                        abs(line_sum - total) <= payload.math_tolerance
                        or abs(net_line_sum - total) <= payload.math_tolerance
                    )
                )
            )

        tax_inclusive_detected = False
        if subtotal > Decimal("0.00") or tax > Decimal("0.00"):
            base_computed = (subtotal + tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if abs(base_computed - total) <= payload.math_tolerance:
                computed_total = base_computed
                totals_match = True
            elif (
                round_off != Decimal("0.00")
                and abs((base_computed + round_off) - total) <= payload.math_tolerance
            ):
                computed_total = (base_computed + round_off).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                totals_match = True
            elif (
                payload.allow_tax_inclusive
                and tax > Decimal("0.00")
                and abs(subtotal - total) <= payload.math_tolerance
            ):
                computed_total = total
                totals_match = True
                tax_inclusive_detected = True
            else:
                computed_total = base_computed
                totals_match = False
        else:
            computed_total = total
            totals_match = True

        fx_res = convert_currency(
            total,
            payload.currency,
            payload.target_fx_currency,
            db=db,
            version=STATIC_FX_VERSION,
        )
        return ComputeTotalsOut(
            line_items_sum=line_sum,
            expected_base=expected_base.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            line_items_match=line_match,
            computed_total=computed_total,
            totals_match=totals_match,
            tax_inclusive_detected=tax_inclusive_detected,
            fx_target_currency=fx_res.target_currency,
            fx_rate=fx_res.rate,
            fx_converted_total=fx_res.target_amount,
            fx_version=fx_res.version,
        )

    return _run_tool_logged(
        "compute_totals",
        {"currency": payload.currency, "total_amount": str(payload.total_amount)},
        _calc,
    )


# ---------------------------------------------------------------------------
# Tool 4: lookup_rules
# ---------------------------------------------------------------------------
class LookupRulesIn(BaseModel):
    category: str
    as_of_date: date
    claim_currency: str = "USD"
    verified_only: bool = True
    tenant_id: UUID | None = None
    eval_context: dict[str, Any] | None = None


class ResolvedRuleOut(BaseModel):
    id: UUID
    rule_code: str
    name: str
    category: str
    currency: str
    per_unit: str | None = None
    priority: int = 100
    max_amount: Decimal | None
    converted_max_amount: Decimal | None
    requires_receipt_over: Decimal | None
    converted_requires_receipt_over: Decimal | None
    fx_rate_used: Decimal
    approval_role_required: UserRole
    effective_date: date
    scope_predicate: dict[str, Any] | None = None
    required_fields_json: list[str] = Field(default_factory=list)
    required_doc_types_json: list[str] = Field(default_factory=list)
    required_declarations_json: list[str] = Field(default_factory=list)
    source_chunk_id: UUID | None = None
    source_excerpt: str | None = None


class LookupRulesOut(BaseModel):
    rules: list[ResolvedRuleOut]


def lookup_rules(db: Session, payload: LookupRulesIn) -> LookupRulesOut:
    """Look up verified active rules on `as_of_date` scoped by tenant and optional predicate context."""

    def _query() -> LookupRulesOut:
        raw_rules = RuleService.lookup_active_rules(
            db,
            tenant_id=payload.tenant_id,
            category=payload.category,
            as_of_date=payload.as_of_date,
            verified_only=payload.verified_only,
        )
        if not raw_rules:
            # If an active rule took effect AFTER `as_of_date` (superseding a historical policy version),
            # fall back to the historical non-deleted rules that were effective on `as_of_date`.
            all_active_for_cat = RuleService.lookup_active_rules(
                db,
                tenant_id=payload.tenant_id,
                category=payload.category,
                as_of_date=None,
                verified_only=payload.verified_only,
                include_inactive=False,
            )
            has_newer_active = any(r.effective_date > payload.as_of_date for r in all_active_for_cat)
            if has_newer_active:
                hist_candidates = RuleService.lookup_active_rules(
                    db,
                    tenant_id=payload.tenant_id,
                    category=payload.category,
                    as_of_date=payload.as_of_date,
                    verified_only=payload.verified_only,
                    include_inactive=True,
                )
                latest_by_code: dict[str, PolicyRule] = {}
                for cand in hist_candidates:
                    if cand.policy_id is not None:
                        pol = db.get(Policy, cand.policy_id)
                        if pol is not None and pol.deleted_at is not None:
                            continue
                    if cand.rule_code not in latest_by_code:
                        latest_by_code[cand.rule_code] = cand
                raw_rules = list(latest_by_code.values())

        if payload.eval_context is not None:
            raw_rules = [r for r in raw_rules if evaluate_predicate(r.scope_predicate, payload.eval_context)]

        claim_ccy = payload.claim_currency.strip().upper()
        resolved: list[ResolvedRuleOut] = []
        for rule in raw_rules:
            rule_ccy = (rule.currency or claim_ccy).strip().upper()
            if rule_ccy == claim_ccy:
                rate = Decimal("1.000000")
                conv_max = rule.max_amount
                conv_receipt = rule.requires_receipt_over
            else:
                conv_max_fx = (
                    convert_currency(rule.max_amount, rule_ccy, claim_ccy, db=db)
                    if rule.max_amount is not None
                    else None
                )
                conv_rec_fx = (
                    convert_currency(rule.requires_receipt_over, rule_ccy, claim_ccy, db=db)
                    if rule.requires_receipt_over is not None
                    else None
                )
                rate = (
                    conv_max_fx.rate
                    if conv_max_fx is not None
                    else (conv_rec_fx.rate if conv_rec_fx is not None else Decimal("1.000000"))
                )
                conv_max = conv_max_fx.target_amount if conv_max_fx is not None else None
                conv_receipt = conv_rec_fx.target_amount if conv_rec_fx is not None else None

            resolved.append(
                ResolvedRuleOut(
                    id=rule.id,
                    rule_code=rule.rule_code,
                    name=rule.name,
                    category=rule.category,
                    currency=rule_ccy,
                    per_unit=rule.per_unit,
                    priority=rule.priority,
                    max_amount=rule.max_amount,
                    converted_max_amount=conv_max,
                    requires_receipt_over=rule.requires_receipt_over,
                    converted_requires_receipt_over=conv_receipt,
                    fx_rate_used=rate,
                    approval_role_required=rule.approval_role_required,
                    effective_date=rule.effective_date,
                    scope_predicate=rule.scope_predicate,
                    required_fields_json=list(rule.required_fields_json or []),
                    required_doc_types_json=list(rule.required_doc_types_json or []),
                    required_declarations_json=list(rule.required_declarations_json or []),
                    source_chunk_id=rule.source_chunk_id,
                    source_excerpt=rule.source_excerpt,
                )
            )
        return LookupRulesOut(rules=resolved)

    return _run_tool_logged(
        "lookup_rules",
        {"category": payload.category, "as_of_date": payload.as_of_date.isoformat()},
        _query,
    )


# ---------------------------------------------------------------------------
# Tool 5: search_fingerprints
# ---------------------------------------------------------------------------
class DuplicateFieldDiffOut(BaseModel):
    field: Literal["vendorName", "invoiceNumber", "invoiceDate", "totalAmount"]
    label: str
    currentValue: str
    matchedValue: str
    differs: bool


class DuplicateCandidateOut(BaseModel):
    matched_claim_id: UUID
    matched_claim_number: str
    matched_submitter_id: UUID
    cross_employee: bool
    match_type: Literal["exact", "altered_copy", "fuzzy", "document_hash", "perceptual_hash"]
    similarity_score: float
    vendor_similarity: float
    invoice_similarity: float
    image_distance: int | None = None
    vendor_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    total_amount: Decimal
    currency: str
    differences: list[DuplicateFieldDiffOut]


class SearchFingerprintsIn(BaseModel):
    claim_id: UUID
    tenant_id: UUID | None = None
    submitter_id: UUID | None = None
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    total_amount: Decimal = Decimal("0.00")
    currency: str = "USD"
    document_checksums: list[str] = Field(default_factory=list)
    document_dhashes: list[str] = Field(default_factory=list)
    max_image_distance: int = Field(default=12, ge=0, le=64)
    history_days: int = Field(default=365, ge=1)


class SearchFingerprintsOut(BaseModel):
    candidates_scanned: int
    matches: list[DuplicateCandidateOut]


def _build_field_diffs(
    *,
    cur_vendor: str,
    cur_inv: str,
    cur_date: date | None,
    cur_total: Decimal,
    other: Claim,
) -> list[DuplicateFieldDiffOut]:
    cur_date_s = cur_date.isoformat() if cur_date else "—"
    oth_date_s = other.invoice_date.isoformat() if other.invoice_date else "—"
    cur_tot_s = f"{cur_total:.2f}"
    oth_tot_s = f"{Decimal(str(other.total_amount)):.2f}"
    oth_vendor = (other.vendor_name or "").strip()
    oth_inv = (other.invoice_number or "").strip()
    return [
        DuplicateFieldDiffOut(
            field="vendorName",
            label="Vendor",
            currentValue=cur_vendor or "—",
            matchedValue=oth_vendor or "—",
            differs=cur_vendor.lower() != oth_vendor.lower(),
        ),
        DuplicateFieldDiffOut(
            field="invoiceNumber",
            label="Invoice #",
            currentValue=cur_inv or "—",
            matchedValue=oth_inv or "—",
            differs=cur_inv.lower() != oth_inv.lower(),
        ),
        DuplicateFieldDiffOut(
            field="invoiceDate",
            label="Date",
            currentValue=cur_date_s,
            matchedValue=oth_date_s,
            differs=cur_date_s != oth_date_s,
        ),
        DuplicateFieldDiffOut(
            field="totalAmount",
            label="Total",
            currentValue=cur_tot_s,
            matchedValue=oth_tot_s,
            differs=cur_tot_s != oth_tot_s,
        ),
    ]


def search_fingerprints(db: Session, payload: SearchFingerprintsIn) -> SearchFingerprintsOut:
    """Search historical non-rejected claims by fingerprint, SHA-256 doc hash, and rapidfuzz similarity."""

    def _search() -> SearchFingerprintsOut:
        cutoff = utcnow() - timedelta(days=payload.history_days)
        vendor_clean = (payload.vendor_name or "").strip()
        inv_clean = (payload.invoice_number or "").strip()
        fingerprint = compute_claim_fingerprint(
            vendor_name=vendor_clean or None,
            total_amount=payload.total_amount,
            invoice_date=payload.invoice_date,
            invoice_number=inv_clean or None,
        )

        cand_stmt = (
            select(Claim)
            .where(
                Claim.id != payload.claim_id,
                Claim.status != ClaimStatus.REJECTED,
                Claim.created_at >= cutoff,
            )
            .options(selectinload(Claim.documents))
        )
        if payload.tenant_id is not None:
            cand_stmt = cand_stmt.where(Claim.tenant_id == payload.tenant_id)
        candidates = list(db.scalars(cand_stmt).all())
        checksum_set = {c.strip().lower() for c in payload.document_checksums if c and c.strip()}
        dhash_set = {h.strip().lower() for h in payload.document_dhashes if h and h.strip()}
        if not checksum_set or not dhash_set:
            cur_docs = list(
                db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == payload.claim_id)).all()
            )
            if not checksum_set:
                checksum_set = {d.sha256_checksum.strip().lower() for d in cur_docs if d.sha256_checksum}
            if not dhash_set:
                dhash_set = {d.image_dhash.strip().lower() for d in cur_docs if d.image_dhash}

        norm_vendor = vendor_clean.lower()
        norm_inv = inv_clean.lower()
        inv_key = _normalize_invoice_key(inv_clean)
        matches: list[DuplicateCandidateOut] = []

        for other in candidates:
            other_vendor = (other.vendor_name or "").strip()
            other_inv = (other.invoice_number or "").strip()
            other_inv_key = _normalize_invoice_key(other_inv)
            other_checksums = {d.sha256_checksum.strip().lower() for d in other.documents}
            other_dhashes = [d.image_dhash.strip().lower() for d in other.documents if d.image_dhash]
            min_img_dist: int | None = None
            for cur_dh in dhash_set:
                for oth_dh in other_dhashes:
                    dist = dhash_hamming_distance(cur_dh, oth_dh)
                    if dist is not None and (min_img_dist is None or dist < min_img_dist):
                        min_img_dist = dist

            is_doc_hash_match = bool(checksum_set and (checksum_set & other_checksums))
            is_fp_match = fingerprint is not None and other.fingerprint == fingerprint
            is_key_match = bool(
                inv_key
                and other_inv_key
                and inv_key == other_inv_key
                and _vendors_match(vendor_clean, other_vendor)
            )
            is_inv_match = bool(
                norm_vendor
                and norm_inv
                and ((other_vendor.lower() == norm_vendor and other_inv.lower() == norm_inv) or is_key_match)
            )
            cross_emp = payload.submitter_id is not None and other.submitter_id != payload.submitter_id
            other_amount = Decimal(str(other.total_amount))
            same_date = (
                payload.invoice_date is None
                or other.invoice_date is None
                or payload.invoice_date == other.invoice_date
            )
            same_amt = abs(payload.total_amount - other_amount) <= Decimal("1.00")

            if is_doc_hash_match:
                matches.append(
                    DuplicateCandidateOut(
                        matched_claim_id=other.id,
                        matched_claim_number=other.claim_number,
                        matched_submitter_id=other.submitter_id,
                        cross_employee=cross_emp,
                        match_type="document_hash",
                        similarity_score=1.0,
                        vendor_similarity=1.0 if other_vendor.lower() == norm_vendor else 0.0,
                        invoice_similarity=1.0 if other_inv.lower() == norm_inv else 0.0,
                        image_distance=min_img_dist,
                        vendor_name=other.vendor_name,
                        invoice_number=other.invoice_number,
                        invoice_date=other.invoice_date,
                        total_amount=other.total_amount,
                        currency=other.currency,
                        differences=_build_field_diffs(
                            cur_vendor=vendor_clean,
                            cur_inv=inv_clean,
                            cur_date=payload.invoice_date,
                            cur_total=payload.total_amount,
                            other=other,
                        ),
                    )
                )
                continue

            if is_fp_match or is_inv_match:
                m_type: Literal["exact", "altered_copy"] = (
                    "exact" if (is_fp_match or (same_date and same_amt)) else "altered_copy"
                )
                matches.append(
                    DuplicateCandidateOut(
                        matched_claim_id=other.id,
                        matched_claim_number=other.claim_number,
                        matched_submitter_id=other.submitter_id,
                        cross_employee=cross_emp,
                        match_type=m_type,
                        similarity_score=1.0,
                        vendor_similarity=1.0 if _vendors_match(vendor_clean, other_vendor) else 0.0,
                        invoice_similarity=1.0,
                        image_distance=min_img_dist,
                        vendor_name=other.vendor_name,
                        invoice_number=other.invoice_number,
                        invoice_date=other.invoice_date,
                        total_amount=other.total_amount,
                        currency=other.currency,
                        differences=_build_field_diffs(
                            cur_vendor=vendor_clean,
                            cur_inv=inv_clean,
                            cur_date=payload.invoice_date,
                            cur_total=payload.total_amount,
                            other=other,
                        ),
                    )
                )
                continue

            if min_img_dist is not None and min_img_dist <= payload.max_image_distance:
                img_sim = round(max(0.0, 1.0 - (min_img_dist / 256.0)), 4)
                matches.append(
                    DuplicateCandidateOut(
                        matched_claim_id=other.id,
                        matched_claim_number=other.claim_number,
                        matched_submitter_id=other.submitter_id,
                        cross_employee=cross_emp,
                        match_type="perceptual_hash",
                        similarity_score=img_sim,
                        vendor_similarity=1.0 if _vendors_match(vendor_clean, other_vendor) else 0.0,
                        invoice_similarity=1.0 if inv_key and inv_key == other_inv_key else 0.0,
                        image_distance=min_img_dist,
                        vendor_name=other.vendor_name,
                        invoice_number=other.invoice_number,
                        invoice_date=other.invoice_date,
                        total_amount=other.total_amount,
                        currency=other.currency,
                        differences=_build_field_diffs(
                            cur_vendor=vendor_clean,
                            cur_inv=inv_clean,
                            cur_date=payload.invoice_date,
                            cur_total=payload.total_amount,
                            other=other,
                        ),
                    )
                )
                continue

            if payload.total_amount <= Decimal("0.00") and other_amount <= Decimal("0.00"):
                continue

            amount_diff = abs(payload.total_amount - other_amount)
            max_amt = max(payload.total_amount, other_amount, Decimal("1.00"))
            rounded_equal = int(round(payload.total_amount)) == int(round(other_amount))
            if (amount_diff / max_amt) > Decimal("0.05") and not rounded_equal:
                continue

            if (
                payload.invoice_date is not None
                and other.invoice_date is not None
                and abs((payload.invoice_date - other.invoice_date).days) > 5
            ):
                continue

            vendor_sim = (
                max(
                    fuzz.ratio(norm_vendor, other_vendor.lower()),
                    fuzz.token_sort_ratio(norm_vendor, other_vendor.lower()),
                )
                / 100.0
                if norm_vendor and other_vendor
                else 0.0
            )
            inv_sim = fuzz.ratio(norm_inv, other_inv.lower()) / 100.0 if norm_inv and other_inv else 0.0
            if vendor_sim >= 0.85 or (vendor_sim >= 0.65 and inv_sim >= 0.80):
                score = round(max(vendor_sim, (vendor_sim + inv_sim) / 2.0), 4)
                matches.append(
                    DuplicateCandidateOut(
                        matched_claim_id=other.id,
                        matched_claim_number=other.claim_number,
                        matched_submitter_id=other.submitter_id,
                        cross_employee=cross_emp,
                        match_type="fuzzy",
                        similarity_score=score,
                        vendor_similarity=round(vendor_sim, 4),
                        invoice_similarity=round(inv_sim, 4),
                        vendor_name=other.vendor_name,
                        invoice_number=other.invoice_number,
                        invoice_date=other.invoice_date,
                        total_amount=other.total_amount,
                        currency=other.currency,
                        differences=_build_field_diffs(
                            cur_vendor=vendor_clean,
                            cur_inv=inv_clean,
                            cur_date=payload.invoice_date,
                            cur_total=payload.total_amount,
                            other=other,
                        ),
                    )
                )

        return SearchFingerprintsOut(candidates_scanned=len(candidates), matches=matches)

    return _run_tool_logged(
        "search_fingerprints",
        {"claim_id": str(payload.claim_id), "history_days": payload.history_days},
        _search,
    )


# ---------------------------------------------------------------------------
# Tool 6: retrieve_policy
# ---------------------------------------------------------------------------
class RetrievePolicyIn(BaseModel):
    query: str = Field(..., min_length=2)
    tenant_id: UUID | None = None
    category: str | None = None
    version: str | None = None
    effective_on: date | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    overfetch_multiplier: int = Field(default=4, ge=1, le=20)
    min_similarity_score: float = Field(default=0.18, ge=-1.0, le=1.0)


class RetrievePolicyOut(BaseModel):
    hits: list[PolicySearchHitOut]
    filtered_below_threshold: int
    total_indexed_vectors: int


def retrieve_policy(
    db: Session,
    *,
    embedder: EmbeddingProvider,
    vector_store: FaissPolicyVectorStore,
    payload: RetrievePolicyIn,
) -> RetrievePolicyOut:
    """Retrieve FAISS policy chunks with 4x over-fetch, claim-date version filter, and score threshold."""

    def _retrieve() -> RetrievePolicyOut:
        PolicyService.ensure_vector_index_synced(db, embedder=embedder, vector_store=vector_store)
        raw_hits = PolicyService.search_policies(
            db,
            payload=PolicySearchIn(
                query=payload.query,
                tenant_id=payload.tenant_id,
                top_k=payload.top_k,
                category=payload.category,
                version=payload.version,
                effective_on=payload.effective_on,
            ),
            embedder=embedder,
            vector_store=vector_store,
            overfetch_multiplier=payload.overfetch_multiplier,
        )
        filtered = [h for h in raw_hits if h.score >= payload.min_similarity_score]
        return RetrievePolicyOut(
            hits=filtered,
            filtered_below_threshold=len(raw_hits) - len(filtered),
            total_indexed_vectors=vector_store.count(),
        )

    return _run_tool_logged(
        "retrieve_policy",
        {
            "category": payload.category,
            "effective_on": payload.effective_on.isoformat() if payload.effective_on else None,
            "top_k": payload.top_k,
        },
        _retrieve,
    )


# ---------------------------------------------------------------------------
# Tool 7: verify_citation
# ---------------------------------------------------------------------------
class VerifyCitationIn(BaseModel):
    policy_id: str
    version: str
    chunk_id: str
    cited_span: str | None = None
    excerpt: str | None = None
    claim_date: date | None = None


class VerifyCitationOut(BaseModel):
    valid: bool
    reason: str | None = None
    in_force_on_claim_date: bool = True
    matched_chunk_id: str | None = None


def _normalize_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip().lower()


def verify_citation(
    payload: VerifyCitationIn,
    *,
    retrieved_chunks: list[PolicySearchHitOut],
) -> VerifyCitationOut:
    """Verify a citation's chunk ID, effective-date applicability, and verbatim span."""

    def _verify() -> VerifyCitationOut:
        by_id = {str(hit.chunk_id): hit for hit in retrieved_chunks}
        chunk = by_id.get(payload.chunk_id)
        if chunk is None:
            return VerifyCitationOut(
                valid=False,
                reason=f"Cited chunk_id '{payload.chunk_id}' is not among retrieved chunks.",
                in_force_on_claim_date=False,
            )

        if str(chunk.policy_id) != str(payload.policy_id):
            return VerifyCitationOut(
                valid=False,
                reason="Cited policy_id does not match retrieved chunk.",
                in_force_on_claim_date=False,
            )

        if chunk.version != payload.version:
            return VerifyCitationOut(
                valid=False,
                reason=f"Cited version '{payload.version}' does not match retrieved chunk '{chunk.version}'.",
                in_force_on_claim_date=False,
            )

        in_force = True
        if payload.claim_date is not None and chunk.effective_date > payload.claim_date:
            in_force = False

        span_to_check = (payload.cited_span or "").strip() or (payload.excerpt or "").strip()
        if span_to_check and _normalize_ws(span_to_check) not in _normalize_ws(chunk.content):
            return VerifyCitationOut(
                valid=False,
                reason="Cited span/excerpt not found verbatim in retrieved chunk content.",
                in_force_on_claim_date=in_force,
                matched_chunk_id=str(chunk.chunk_id),
            )

        if not in_force:
            return VerifyCitationOut(
                valid=False,
                reason=(
                    f"Policy version effective date {chunk.effective_date.isoformat()} "
                    "was not in force on claim date."
                ),
                in_force_on_claim_date=False,
                matched_chunk_id=str(chunk.chunk_id),
            )

        return VerifyCitationOut(
            valid=True,
            in_force_on_claim_date=True,
            matched_chunk_id=str(chunk.chunk_id),
        )

    return _run_tool_logged(
        "verify_citation",
        {"chunk_id": payload.chunk_id, "policy_id": payload.policy_id},
        _verify,
    )
