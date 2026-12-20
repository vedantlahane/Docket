"""Conversational intake slot engine, mutable claim drafts, pre-submit OCR, and claim materialization."""

from __future__ import annotations

import contextlib
import re
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import DeterministicFallbackLLMProvider, LLMProvider
from backend.app.adapters.ocr import OcrAdapter
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend, validate_and_prepare_upload
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.tools import (
    RetrievePolicyIn,
    SearchFingerprintsIn,
    VerifyCitationIn,
    retrieve_policy,
    search_fingerprints,
    verify_citation,
)
from backend.app.config_engine.defaults import seed_baseline_categories
from backend.app.config_engine.resolver import resolve_submission_contract
from backend.app.core.config import Settings
from backend.app.core.exceptions import (
    AuthorizationError,
    ConflictError,
    DomainValidationError,
    NotFoundError,
)
from backend.app.core.logging import scrub_pii_text
from backend.app.db.base import utcnow
from backend.app.db.models import (
    Claim,
    ClaimDocument,
    ClaimDraft,
    ClaimDraftDocument,
    ExpenseCategory,
    IntakeMessage,
    MasterDataItem,
    Organization,
    User,
)
from backend.app.schemas.claim import ClaimCreateIn, ClaimLineItemIn
from backend.app.schemas.common import ActorType, DocumentType, UserRole
from backend.app.schemas.intake import (
    ClaimDraftOut,
    DraftCreateIn,
    DraftDocumentOut,
    DraftMessageTurnOut,
    DraftPatchIn,
    DraftSubmitIn,
    DraftSubmitOut,
    IntakeMessageOut,
    IntakeWidgetOut,
)
from backend.app.schemas.org_config import ResolvedSubmissionContractOut
from backend.app.services.audit_service import AuditService
from backend.app.services.chat_service import _INJECTION_PATTERNS, _hit_to_citation_dict
from backend.app.services.claim_service import ClaimService
from backend.app.utils.gst import clean_gstin
from backend.app.utils.image_hash import compute_image_dhash

_DRAFT_TTL_DAYS = 30
_CORE_FIELD_LABELS: dict[str, str] = {
    "category": "Category",
    "currency": "Currency",
    "vendor_name": "Vendor name",
    "invoice_number": "Invoice number",
    "invoice_date": "Invoice date",
    "subtotal": "Subtotal",
    "tax_amount": "Tax amount",
    "total_amount": "Total amount",
    "description": "Business purpose / note",
    "department": "Department",
    "cost_center_code": "Cost center",
    "vendor_gstin": "Vendor GSTIN",
    "buyer_gstin": "Buyer GSTIN",
}
_CORE_FIELD_KEYS = frozenset(_CORE_FIELD_LABELS.keys())
_POLICY_QUESTION_RE = re.compile(
    r"(\?|\b(?:policy|policies|limit|limits|cap|caps|allow|allowed|eligible|eligibility|"
    r"can i|could i|am i allowed|how much|per diem|require|required|receipt required|"
    r"reimburse|reimbursable|rule|rules)\b)",
    re.IGNORECASE,
)
_CONFIRM_INTENT_RE = re.compile(
    r"\b(?:submit (?:it|this|now|claim)|looks good|ready to submit|confirm and submit|go ahead and submit)\b",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"(₹|\bINR\b|\bRs\.?\b|\$|\bUSD\b|€|\bEUR\b|£|\bGBP\b)", re.IGNORECASE)
_CURRENCY_MAP = {
    "₹": "INR",
    "INR": "INR",
    "RS": "INR",
    "RS.": "INR",
    "$": "USD",
    "USD": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
}
_AMOUNT_WITH_CCY_RE = re.compile(
    r"(?:(₹|INR|Rs\.?|\$|USD|€|EUR|£|GBP)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)|"
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(INR|USD|EUR|GBP|Rs\.?))",
    re.IGNORECASE,
)
_AMOUNT_WITH_VERB_RE = re.compile(
    r"\b(?:total|amount|paid|spent|cost|bill|invoice|charged)\s*(?:was|is|of|:|=)?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{2})[/\-.](\d{2})[/\-.](\d{4})\b")
_INVOICE_NUM_RE = re.compile(
    r"\b(?:invoice|inv|bill|receipt)\s*(?:number|no\.?|#|:)?\s*([A-Z]{0,5}[-_/]?\d[A-Z0-9\-_/]{2,})\b",
    re.IGNORECASE,
)
_VENDOR_RE = re.compile(
    r"\b(?:at|from|vendor\s*:?|merchant\s*:?)\s+([A-Z][A-Za-z0-9&'.\- ]{1,50}?)"
    r"(?=\s+(?:for|on|in|cost|total|inr|rs\.?|usd|eur|gbp|invoice|inv|bill|yesterday|today|because|with)\b|[,.;₹$€£]|$)"
)
_GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_NIGHTS_RE = re.compile(r"\b(\d+)\s*nights?\b", re.IGNORECASE)
_DAYS_RE = re.compile(r"\b(\d+)\s*days?\b", re.IGNORECASE)
_ATTENDEES_RE = re.compile(r"\b(\d+)\s*(?:attendees?|people|persons?|guests?)\b", re.IGNORECASE)
_DISTANCE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:km|kms|kilometers?|kilometres?)\b", re.IGNORECASE)
_PURPOSE_CUE_RE = re.compile(
    r"\b(?:because|purpose|for client|client meeting|client visit|for project|business trip|"
    r"offsite|conference|training|team dinner|working lunch|working dinner)\b",
    re.IGNORECASE,
)


def _to_decimal_safe(raw: Any) -> Decimal | None:
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    if isinstance(raw, Decimal):
        return raw.quantize(Decimal("0.01"))
    try:
        return Decimal(str(raw).replace(",", "").strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _parse_date_safe(raw: Any) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    return None


def _values_equivalent(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    da = _to_decimal_safe(a)
    db_val = _to_decimal_safe(b)
    if da is not None and db_val is not None:
        return da == db_val
    return str(a).strip().lower() == str(b).strip().lower()


def _serialize_for_json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def _map_doc_type_to_enum(raw_doc_type: str) -> DocumentType:
    clean = (raw_doc_type or "invoice").strip().lower()
    if clean in {"invoice", "receipt", "tax_invoice", "bill"}:
        return DocumentType.INVOICE
    if clean in {"reimbursement_form", "form"}:
        return DocumentType.REIMBURSEMENT_FORM
    return DocumentType.SUPPORTING


def _active_categories(db: Session, tenant_id: UUID) -> list[ExpenseCategory]:
    cats = list(
        db.scalars(
            select(ExpenseCategory)
            .where(ExpenseCategory.tenant_id == tenant_id, ExpenseCategory.is_active.is_(True))
            .order_by(ExpenseCategory.display_order.asc(), ExpenseCategory.label.asc())
        ).all()
    )
    if cats:
        return cats
    # Backfill baseline categories only when a tenant has zero category rows at all.
    has_any = db.scalar(select(ExpenseCategory.id).where(ExpenseCategory.tenant_id == tenant_id).limit(1))
    if has_any is None:
        seed_baseline_categories(db, tenant_id=tenant_id)
        db.flush()
        cats = list(
            db.scalars(
                select(ExpenseCategory)
                .where(ExpenseCategory.tenant_id == tenant_id, ExpenseCategory.is_active.is_(True))
                .order_by(ExpenseCategory.display_order.asc(), ExpenseCategory.label.asc())
            ).all()
        )
    return cats


def _match_category_code(text: str, categories: list[ExpenseCategory]) -> str | None:
    lowered = text.strip().lower()
    if not lowered:
        return None
    candidates: list[tuple[int, str]] = []
    for cat in categories:
        code = cat.code.lower()
        terms = [code, code.replace("_", " "), cat.label.lower()]
        for alias in cat.aliases_json or []:
            if alias and str(alias).strip():
                terms.append(str(alias).strip().lower())
        for term in terms:
            if not term:
                continue
            pat = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE)
            if pat.search(lowered):
                candidates.append((len(term), cat.code))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _load_draft(db: Session, draft_id: UUID) -> ClaimDraft | None:
    return db.scalar(
        select(ClaimDraft)
        .where(ClaimDraft.id == draft_id)
        .options(
            selectinload(ClaimDraft.documents),
            selectinload(ClaimDraft.messages),
        )
        .execution_options(populate_existing=True)
    )


def _get_draft_for_actor(db: Session, *, draft_id: UUID, actor: User) -> ClaimDraft:
    draft = _load_draft(db, draft_id)
    if draft is None:
        raise NotFoundError(f"Draft '{draft_id}' not found.")
    if draft.tenant_id != actor.tenant_id:
        raise AuthorizationError("You do not have permission to access this draft.")
    if draft.owner_id != actor.id and actor.role != UserRole.ADMIN:
        raise AuthorizationError("You do not have permission to access this draft.")
    return draft


def _draft_attached_doc_types(draft: ClaimDraft) -> tuple[bool, list[str]]:
    doc_types = [str(d.document_type).strip().lower() for d in draft.documents if d.document_type]
    has_receipt = any(dt in {"invoice", "receipt", "reimbursement_form", "tax_invoice"} for dt in doc_types)
    return has_receipt, doc_types


def _resolve_draft_contract(
    db: Session,
    *,
    draft: ClaimDraft,
    owner: User,
) -> ResolvedSubmissionContractOut | None:
    if not draft.category:
        return None
    has_receipt, doc_types = _draft_attached_doc_types(draft)
    return resolve_submission_contract(
        db,
        tenant_id=draft.tenant_id,
        category=draft.category,
        currency=draft.currency,
        total_amount=draft.total_amount or Decimal("0.00"),
        expense_date=draft.invoice_date or date.today(),
        employee=owner,
        vendor_gstin=draft.vendor_gstin,
        has_receipt=has_receipt,
        attached_doc_types=doc_types,
        fields=dict(draft.metadata_json or {}),
        declarations={str(k): bool(v) for k, v in (draft.declarations_json or {}).items()},
    )


def _core_missing_keys(draft: ClaimDraft) -> list[str]:
    missing: list[str] = []
    if not draft.category:
        missing.append("category")
    if draft.total_amount is None or draft.total_amount <= Decimal("0.00"):
        missing.append("total_amount")
    if draft.invoice_date is None:
        missing.append("invoice_date")
    return missing


def _unresolved_discrepancies(draft: ClaimDraft) -> list[dict[str, Any]]:
    return [d for d in (draft.discrepancies_json or []) if isinstance(d, dict) and not d.get("resolved")]


def _build_draft_out(
    db: Session,
    *,
    draft: ClaimDraft,
    owner: User,
) -> ClaimDraftOut:
    contract = _resolve_draft_contract(db, draft=draft, owner=owner)
    core_missing = _core_missing_keys(draft)
    unresolved = _unresolved_discrepancies(draft)
    has_blocking_core = (not draft.category) or (
        draft.total_amount is None or draft.total_amount <= Decimal("0.00")
    )
    can_submit = (
        draft.status == "active"
        and not has_blocking_core
        and contract is not None
        and contract.ready_to_submit
        and len(unresolved) == 0
    )

    sorted_docs = sorted(draft.documents, key=lambda d: d.created_at)
    sorted_msgs = sorted(draft.messages, key=lambda m: (m.created_at, str(m.id)))
    return ClaimDraftOut(
        id=draft.id,
        tenant_id=draft.tenant_id,
        owner_id=draft.owner_id,
        status=draft.status,
        category=draft.category,
        currency=draft.currency,
        vendor_name=draft.vendor_name,
        invoice_number=draft.invoice_number,
        invoice_date=draft.invoice_date,
        subtotal=draft.subtotal,
        tax_amount=draft.tax_amount,
        total_amount=draft.total_amount,
        description=draft.description,
        department=draft.department,
        cost_center_code=draft.cost_center_code,
        vendor_gstin=draft.vendor_gstin,
        buyer_gstin=draft.buyer_gstin,
        line_items_json=list(draft.line_items_json or []),
        metadata_json=dict(draft.metadata_json or {}),
        declarations_json={str(k): bool(v) for k, v in (draft.declarations_json or {}).items()},
        field_provenance_json=dict(draft.field_provenance_json or {}),
        discrepancies_json=list(draft.discrepancies_json or []),
        duplicate_warnings_json=list(draft.duplicate_warnings_json or []),
        config_version_id=draft.config_version_id,
        config_version=draft.config_version,
        submitted_claim_id=draft.submitted_claim_id,
        expires_at=draft.expires_at,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
        documents=[DraftDocumentOut.model_validate(d) for d in sorted_docs],
        messages=[IntakeMessageOut.model_validate(m) for m in sorted_msgs],
        contract=contract,
        core_missing_keys=core_missing,
        unresolved_discrepancy_count=len(unresolved),
        can_submit=can_submit,
    )


def _get_field_value(draft: ClaimDraft, *, target: str, field_key: str) -> Any:
    if target == "core":
        return getattr(draft, field_key, None)
    if target == "declaration":
        return bool((draft.declarations_json or {}).get(field_key, False))
    return (draft.metadata_json or {}).get(field_key)


def _set_field_value(draft: ClaimDraft, *, target: str, field_key: str, value: Any) -> None:
    if target == "core":
        if field_key in {"subtotal", "tax_amount", "total_amount"}:
            setattr(draft, field_key, _to_decimal_safe(value))
        elif field_key == "invoice_date":
            setattr(draft, field_key, _parse_date_safe(value))
        elif field_key == "currency" and value is not None:
            setattr(draft, field_key, str(value).strip().upper()[:3])
        elif field_key in {"vendor_gstin", "buyer_gstin"}:
            cleaned = (clean_gstin(str(value)) if value else None) or ""
            setattr(draft, field_key, cleaned[:15] or None)
        elif field_key == "category" and value is not None:
            setattr(draft, field_key, str(value).strip().lower())
        else:
            text_val = str(value).strip() if value is not None else None
            setattr(draft, field_key, text_val or None)
    elif target == "declaration":
        decls = dict(draft.declarations_json or {})
        decls[field_key] = bool(value)
        draft.declarations_json = decls
    else:
        meta = dict(draft.metadata_json or {})
        if value is None or (isinstance(value, str) and not value.strip()):
            meta.pop(field_key, None)
        else:
            meta[field_key] = value
        draft.metadata_json = meta


def _apply_field_update(
    draft: ClaimDraft,
    *,
    field_key: str,
    target: str,
    value: Any,
    source: str,
    confidence: float = 1.0,
    document_id: str | None = None,
    label: str | None = None,
) -> str:
    """Apply a field update while protecting OCR values and user edits from silent overwrites.

    Returns one of: ``'set'``, ``'unchanged'``, ``'conflict'``, ``'skipped'``.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return "skipped"

    prov = dict(draft.field_provenance_json or {})
    existing_val = _get_field_value(draft, target=target, field_key=field_key)
    existing_meta = prov.get(field_key) or {}
    existing_source = str(existing_meta.get("source") or "")

    has_existing = existing_val is not None and not (
        isinstance(existing_val, str) and not existing_val.strip()
    )
    if target == "declaration":
        _set_field_value(draft, target=target, field_key=field_key, value=bool(value))
        prov[field_key] = {
            "source": source,
            "confidence": round(confidence, 2),
            "document_id": document_id,
            "updated_at": utcnow().isoformat(),
        }
        draft.field_provenance_json = prov
        return "set"

    if has_existing and _values_equivalent(existing_val, value):
        return "unchanged"

    # Never silently overwrite conflicting values between OCR and user chat statements.
    should_flag_conflict = has_existing and (
        (source == "ocr" and existing_source in {"user_text", "widget_input"})
        or (source == "user_text" and existing_source == "ocr")
    )
    if should_flag_conflict:
        discs = list(draft.discrepancies_json or [])
        already_recorded = any(
            not d.get("resolved")
            and d.get("field_key") == field_key
            and _values_equivalent(d.get("incoming_value"), value)
            for d in discs
        )
        if not already_recorded:
            discs.append(
                {
                    "field_key": field_key,
                    "label": label or _CORE_FIELD_LABELS.get(field_key, field_key.replace("_", " ").title()),
                    "current_value": _serialize_for_json(existing_val),
                    "current_source": existing_source or "unknown",
                    "incoming_value": _serialize_for_json(value),
                    "incoming_source": source,
                    "document_id": document_id,
                    "resolved": False,
                }
            )
            draft.discrepancies_json = discs
        return "conflict"

    _set_field_value(draft, target=target, field_key=field_key, value=value)
    prov[field_key] = {
        "source": source,
        "confidence": round(confidence, 2),
        "document_id": document_id,
        "updated_at": utcnow().isoformat(),
    }
    draft.field_provenance_json = prov

    # Clear prior unresolved discrepancy when the human explicitly edits via summary/widget.
    if source == "widget_input":
        discs = [
            {**d, "resolved": True} if d.get("field_key") == field_key else d
            for d in (draft.discrepancies_json or [])
        ]
        draft.discrepancies_json = discs
    return "set"


def _build_widgets_for_draft(
    db: Session,
    *,
    draft: ClaimDraft,
    contract: ResolvedSubmissionContractOut | None,
    categories: list[ExpenseCategory],
) -> list[dict[str, Any]]:
    """Deterministically compile focused inline UI widgets for the next missing slots."""
    widgets: list[IntakeWidgetOut] = []

    if not draft.category:
        cat_opts = [{"value": c.code, "label": c.label} for c in categories]
        widgets.append(
            IntakeWidgetOut(
                widget_id="core:category",
                field_key="category",
                target="core",
                label="What type of expense is this?",
                description="Choose an organization expense category or upload your receipt directly.",
                field_type="select",
                widget_hint="select_cards",
                required=True,
                options=cat_opts,
                value=draft.category,
            )
        )
        return [w.model_dump(mode="json") for w in widgets]

    if draft.total_amount is None or draft.total_amount <= Decimal("0.00"):
        widgets.append(
            IntakeWidgetOut(
                widget_id="core:total_amount",
                field_key="total_amount",
                target="core",
                label=f"Total amount ({draft.currency})",
                description="Enter the invoice total or upload a receipt to extract it automatically.",
                field_type="money",
                widget_hint="currency",
                required=True,
                value=str(draft.total_amount) if draft.total_amount is not None else None,
            )
        )

    if draft.invoice_date is None:
        widgets.append(
            IntakeWidgetOut(
                widget_id="core:invoice_date",
                field_key="invoice_date",
                target="core",
                label="Invoice / expense date",
                field_type="date",
                widget_hint="date_picker",
                required=True,
                value=draft.invoice_date.isoformat() if draft.invoice_date else None,
            )
        )

    if contract is not None:
        for rf in contract.fields:
            if len(widgets) >= 4:
                break
            if rf.required and rf.missing:
                widgets.append(
                    IntakeWidgetOut(
                        widget_id=f"meta:{rf.field_key}",
                        field_key=rf.field_key,
                        target="metadata",
                        label=rf.label,
                        description=rf.prompt_hint or rf.description,
                        field_type=rf.field_type,
                        widget_hint=rf.widget_hint,
                        required=True,
                        options=list(rf.options or []),
                        value=rf.value,
                        source_excerpt=rf.source_excerpt,
                    )
                )

        for decl in contract.declarations:
            if len(widgets) >= 5:
                break
            if decl.required and decl.missing:
                widgets.append(
                    IntakeWidgetOut(
                        widget_id=f"decl:{decl.field_key}",
                        field_key=decl.field_key,
                        target="declaration",
                        label=decl.label,
                        description=decl.description,
                        field_type="boolean",
                        widget_hint="checkbox",
                        required=True,
                        value=bool(decl.value),
                        source_excerpt=decl.source_excerpt,
                    )
                )

        for att in contract.required_attachments:
            if len(widgets) >= 5:
                break
            if att.required and att.missing:
                widgets.append(
                    IntakeWidgetOut(
                        widget_id=f"att:{att.field_key}",
                        field_key=att.field_key,
                        target="attachment",
                        label=att.label,
                        description=att.description or f"Upload required document: {att.label}",
                        field_type="file",
                        widget_hint="file_dropzone",
                        required=True,
                        document_type=att.field_key.lower(),
                        source_excerpt=att.source_excerpt,
                    )
                )

    unresolved = _unresolved_discrepancies(draft)
    has_blocking_core = (not draft.category) or (
        draft.total_amount is None or draft.total_amount <= Decimal("0.00")
    )
    if (
        not widgets
        and not has_blocking_core
        and contract is not None
        and contract.ready_to_submit
        and not unresolved
    ):
        widgets.append(
            IntakeWidgetOut(
                widget_id="confirm:submit",
                field_key="confirm_submit",
                target="confirmation",
                label="Ready to submit",
                description=(
                    f"{contract.category_label} claim for {draft.currency} {draft.total_amount:.2f}"
                    + (f" at {draft.vendor_name}" if draft.vendor_name else "")
                    + ". Review the summary panel and explicitly confirm to start the automated audit."
                ),
                field_type="boolean",
                widget_hint="confirmation_card",
                required=True,
                value=True,
            )
        )

    _ = db
    return [w.model_dump(mode="json") for w in widgets]


def _extract_slots_deterministic(
    text: str,
    *,
    categories: list[ExpenseCategory],
    contract: ResolvedSubmissionContractOut | None,
    master_items: list[MasterDataItem],
    current_category: str | None,
) -> dict[str, Any]:
    """Deterministic NLP slot extractor working offline with zero LLM spend."""
    extracted_core: dict[str, Any] = {}
    extracted_meta: dict[str, Any] = {}
    extracted_decls: dict[str, bool] = {}

    matched_cat = _match_category_code(text, categories)
    if matched_cat:
        extracted_core["category"] = matched_cat

    ccy_match = _CURRENCY_RE.search(text)
    if ccy_match:
        raw_ccy = ccy_match.group(1).upper()
        extracted_core["currency"] = _CURRENCY_MAP.get(raw_ccy, raw_ccy)

    amt_ccy_match = _AMOUNT_WITH_CCY_RE.search(text)
    if amt_ccy_match:
        raw_ccy = (amt_ccy_match.group(1) or amt_ccy_match.group(4) or "").upper()
        raw_num = amt_ccy_match.group(2) or amt_ccy_match.group(3)
        if raw_ccy:
            extracted_core["currency"] = _CURRENCY_MAP.get(raw_ccy, raw_ccy)
        dec = _to_decimal_safe(raw_num)
        if dec is not None and dec > Decimal("0.00"):
            extracted_core["total_amount"] = f"{dec:.2f}"
    else:
        amt_verb = _AMOUNT_WITH_VERB_RE.search(text)
        if amt_verb:
            dec = _to_decimal_safe(amt_verb.group(1))
            if dec is not None and dec > Decimal("0.00"):
                extracted_core["total_amount"] = f"{dec:.2f}"

    iso_dt = _ISO_DATE_RE.search(text)
    if iso_dt:
        parsed_dt = _parse_date_safe(iso_dt.group(1))
        if parsed_dt is not None:
            extracted_core["invoice_date"] = parsed_dt.isoformat()
    else:
        dmy_dt = _DMY_DATE_RE.search(text)
        if dmy_dt:
            parsed_dt = _parse_date_safe(dmy_dt.group(0))
            if parsed_dt is not None:
                extracted_core["invoice_date"] = parsed_dt.isoformat()
        elif re.search(r"\byesterday\b", text, re.IGNORECASE):
            extracted_core["invoice_date"] = (date.today() - timedelta(days=1)).isoformat()
        elif re.search(r"\btoday\b", text, re.IGNORECASE):
            extracted_core["invoice_date"] = date.today().isoformat()

    inv_match = _INVOICE_NUM_RE.search(text)
    if inv_match:
        extracted_core["invoice_number"] = inv_match.group(1).strip()

    vendor_match = _VENDOR_RE.search(text)
    if vendor_match:
        vendor_candidate = vendor_match.group(1).strip(" ,.;:")
        if vendor_candidate.lower() not in {"today", "yesterday", "india", "the", "a", "my"}:
            extracted_core["vendor_name"] = vendor_candidate

    gstin_match = _GSTIN_RE.search(text.upper())
    if gstin_match:
        extracted_core["vendor_gstin"] = gstin_match.group(1)

    nights_m = _NIGHTS_RE.search(text)
    if nights_m:
        extracted_meta["nights"] = int(nights_m.group(1))
    days_m = _DAYS_RE.search(text)
    if days_m:
        extracted_meta["days"] = int(days_m.group(1))
    att_m = _ATTENDEES_RE.search(text)
    if att_m:
        extracted_meta["attendee_count"] = int(att_m.group(1))
    km_m = _DISTANCE_RE.search(text)
    if km_m:
        extracted_meta["distance_km"] = float(km_m.group(1))

    # Match tenant master data codes directly (cost centers, project codes, city tiers, etc.)
    contract_fields_by_lookup: dict[str, list[str]] = {}
    if contract is not None:
        for rf in contract.fields:
            if rf.lookup_source:
                contract_fields_by_lookup.setdefault(rf.lookup_source, []).append(rf.field_key)

    lowered = text.lower()
    for item in master_items:
        code_low = item.code.lower()
        if len(code_low) < 2:
            continue
        if re.search(rf"(?<!\w){re.escape(code_low)}(?!\w)", lowered):
            if item.data_type in {"cost_center", "cost_centers"}:
                extracted_core["cost_center_code"] = item.code
            for fkey in contract_fields_by_lookup.get(item.data_type, []):
                extracted_meta[fkey] = item.code

    is_policy_q = bool(_POLICY_QUESTION_RE.search(text))
    if not is_policy_q and (
        _PURPOSE_CUE_RE.search(text)
        or (
            current_category
            and not extracted_core
            and not extracted_meta
            and not _CONFIRM_INTENT_RE.search(text)
            and len(text.strip()) >= 8
        )
    ):
        extracted_core["description"] = text.strip()[:1000]

    return {
        "core": extracted_core,
        "metadata": extracted_meta,
        "declarations": extracted_decls,
        "is_policy_question": is_policy_q,
        "is_confirm_intent": bool(_CONFIRM_INTENT_RE.search(text)),
    }


def _answer_policy_question(
    db: Session,
    *,
    draft: ClaimDraft,
    question: str,
    embedder: EmbeddingProvider,
    vector_store: FaissPolicyVectorStore,
    settings: Settings,
) -> tuple[str | None, list[dict[str, Any]]]:
    as_of = draft.invoice_date or date.today()
    hits_res = retrieve_policy(
        db,
        embedder=embedder,
        vector_store=vector_store,
        payload=RetrievePolicyIn(
            query=f"{question} {draft.category or ''}".strip(),
            tenant_id=draft.tenant_id,
            category=draft.category,
            effective_on=as_of,
            top_k=3,
            overfetch_multiplier=settings.faiss_overfetch_multiplier,
            min_similarity_score=settings.rag_min_similarity_score,
        ),
    )
    if not hits_res.hits and draft.category:
        hits_res = retrieve_policy(
            db,
            embedder=embedder,
            vector_store=vector_store,
            payload=RetrievePolicyIn(
                query=question,
                tenant_id=draft.tenant_id,
                category=None,
                effective_on=as_of,
                top_k=3,
                overfetch_multiplier=settings.faiss_overfetch_multiplier,
                min_similarity_score=settings.rag_min_similarity_score,
            ),
        )
    if not hits_res.hits:
        return None, []

    citations: list[dict[str, Any]] = []
    for hit in hits_res.hits[:2]:
        vr = verify_citation(
            VerifyCitationIn(
                policy_id=str(hit.policy_id),
                version=hit.version,
                chunk_id=str(hit.chunk_id),
                cited_span=hit.content.strip()[:220] or None,
                claim_date=as_of,
            ),
            retrieved_chunks=hits_res.hits,
        )
        if vr.valid:
            citations.append(_hit_to_citation_dict(hit, in_force=vr.in_force_on_claim_date))

    if not citations:
        return None, []
    top = hits_res.hits[0]
    snippet = top.content.strip()[:220]
    return (
        f'According to {top.policy_title} ({top.version}, {top.section}, p.{top.page_number}): "{snippet}"',
        citations,
    )


def _refresh_early_duplicate_warnings(db: Session, *, draft: ClaimDraft) -> list[dict[str, Any]]:
    checksums = [d.sha256_checksum for d in draft.documents if d.sha256_checksum]
    dhashes = [d.image_dhash for d in draft.documents if d.image_dhash]
    if not checksums and not dhashes and not draft.vendor_name and not draft.invoice_number:
        return []
    res = search_fingerprints(
        db,
        SearchFingerprintsIn(
            claim_id=draft.id,
            tenant_id=draft.tenant_id,
            submitter_id=draft.owner_id,
            vendor_name=draft.vendor_name,
            invoice_number=draft.invoice_number,
            invoice_date=draft.invoice_date,
            total_amount=draft.total_amount or Decimal("0.00"),
            currency=draft.currency,
            document_checksums=checksums,
            document_dhashes=dhashes,
        ),
    )
    warnings = [
        {
            "matched_claim_id": str(m.matched_claim_id),
            "matched_claim_number": m.matched_claim_number,
            "match_type": m.match_type,
            "similarity_score": m.similarity_score,
            "vendor_name": m.vendor_name,
            "invoice_number": m.invoice_number,
            "total_amount": f"{m.total_amount:.2f}",
            "currency": m.currency,
            "cross_employee": m.cross_employee,
        }
        for m in res.matches[:5]
    ]
    draft.duplicate_warnings_json = warnings
    return warnings


def _compose_next_prompt(
    *,
    draft: ClaimDraft,
    contract: ResolvedSubmissionContractOut | None,
    widgets: list[dict[str, Any]],
) -> str:
    unresolved = _unresolved_discrepancies(draft)
    if unresolved:
        fields = ", ".join(str(d.get("label") or d.get("field_key")) for d in unresolved[:3])
        return (
            f"I noticed a mismatch between what you entered and the uploaded receipt for: {fields}. "
            "Please resolve it in the summary panel before submitting."
        )
    if not draft.category:
        return "Tell me about the expense you'd like to claim, pick a category below, or upload a receipt."
    if widgets and widgets[0].get("target") == "confirmation":
        cat_label = contract.category_label if contract else draft.category
        return (
            f"Everything required for this {cat_label} claim ({draft.currency} {draft.total_amount:.2f}) "
            "is ready. Please review the summary and click Confirm & Submit when you're ready."
        )
    labels = [str(w.get("label")) for w in widgets[:3] if w.get("label")]
    if labels:
        return "To complete your claim, please provide: " + ", ".join(labels) + "."
    return "Your claim details are updated. Review the summary panel or attach any remaining receipts."


class IntakeService:
    """Service layer managing mutable claim drafts, guided chat intake, and explicit submission."""

    @staticmethod
    def create_draft(
        db: Session,
        *,
        actor: User,
        payload: DraftCreateIn,
    ) -> ClaimDraftOut:
        org = db.get(Organization, actor.tenant_id)
        default_ccy = (payload.currency or (org.default_currency if org else "INR")).strip().upper()
        categories = _active_categories(db, actor.tenant_id)
        cat_code = payload.category.strip().lower() if payload.category else None
        if cat_code:
            allowed_codes = {c.code.lower() for c in categories}
            if allowed_codes and cat_code not in allowed_codes:
                raise DomainValidationError(
                    f"Unknown category '{cat_code}'. Active categories: {', '.join(sorted(allowed_codes))}."
                )

        draft = ClaimDraft(
            id=uuid.uuid4(),
            tenant_id=actor.tenant_id,
            owner_id=actor.id,
            status="active",
            category=cat_code,
            currency=default_ccy,
            description=payload.description.strip() if payload.description else None,
            department=(payload.department.strip() if payload.department else actor.department),
            cost_center_code=(
                payload.cost_center_code.strip() if payload.cost_center_code else actor.cost_center_code
            ),
            metadata_json={},
            declarations_json={},
            field_provenance_json={},
            discrepancies_json=[],
            duplicate_warnings_json=[],
            line_items_json=[],
            expires_at=utcnow() + timedelta(days=_DRAFT_TTL_DAYS),
        )
        db.add(draft)
        db.flush()

        contract = _resolve_draft_contract(db, draft=draft, owner=actor)
        if contract is not None:
            draft.config_version_id = UUID(contract.config_version_id) if contract.config_version_id else None
            draft.config_version = contract.config_version

        widgets = _build_widgets_for_draft(db, draft=draft, contract=contract, categories=categories)
        greeting = (
            f"Started a new {org.name if org else 'expense'} draft. "
            "Upload a receipt to auto-fill details, describe your expense in plain English, "
            "or choose a category below."
        )
        if cat_code:
            greeting = _compose_next_prompt(draft=draft, contract=contract, widgets=widgets)

        db.add(
            IntakeMessage(
                id=uuid.uuid4(),
                draft_id=draft.id,
                role="assistant",
                content=greeting,
                widgets_json=widgets,
                citations_json=[],
                extracted_patch_json={},
            )
        )
        db.commit()
        loaded = _load_draft(db, draft.id)
        assert loaded is not None
        return _build_draft_out(db, draft=loaded, owner=actor)

    @staticmethod
    def list_drafts(
        db: Session,
        *,
        actor: User,
        status: str | None = "active",
    ) -> list[ClaimDraft]:
        stmt = select(ClaimDraft).where(
            ClaimDraft.tenant_id == actor.tenant_id,
            ClaimDraft.owner_id == actor.id,
        )
        if status:
            stmt = stmt.where(ClaimDraft.status == status)
        return list(db.scalars(stmt.order_by(ClaimDraft.updated_at.desc()).limit(25)).all())

    @staticmethod
    def get_draft(
        db: Session,
        *,
        draft_id: UUID,
        actor: User,
    ) -> ClaimDraftOut:
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        owner = db.get(User, draft.owner_id) or actor
        return _build_draft_out(db, draft=draft, owner=owner)

    @staticmethod
    def patch_draft(
        db: Session,
        *,
        draft_id: UUID,
        actor: User,
        payload: DraftPatchIn,
    ) -> ClaimDraftOut:
        """Deterministic direct edit from live summary or inline widgets (zero LLM calls)."""
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        if draft.status != "active":
            raise ConflictError(f"Draft is '{draft.status}' and can no longer be edited.")
        owner = db.get(User, draft.owner_id) or actor
        categories = _active_categories(db, draft.tenant_id)

        data = payload.model_dump(exclude_unset=True)
        if "category" in data and data["category"] is not None:
            cat_val = str(data["category"]).strip().lower()
            allowed_codes = {c.code.lower() for c in categories}
            if allowed_codes and cat_val not in allowed_codes:
                raise DomainValidationError(f"Category '{cat_val}' is not active in this organization.")
            _apply_field_update(
                draft, field_key="category", target="core", value=cat_val, source="widget_input"
            )

        for key in (
            "currency",
            "vendor_name",
            "invoice_number",
            "invoice_date",
            "subtotal",
            "tax_amount",
            "total_amount",
            "description",
            "department",
            "cost_center_code",
            "vendor_gstin",
            "buyer_gstin",
        ):
            if key in data:
                val = data[key]
                if val is None:
                    setattr(draft, key, None)
                    prov = dict(draft.field_provenance_json or {})
                    prov.pop(key, None)
                    draft.field_provenance_json = prov
                else:
                    _apply_field_update(draft, field_key=key, target="core", value=val, source="widget_input")

        if "line_items" in data and data["line_items"] is not None:
            draft.line_items_json = list(data["line_items"])

        if "metadata_json" in data and data["metadata_json"] is not None:
            for mk, mv in data["metadata_json"].items():
                if mv is None or (isinstance(mv, str) and not mv.strip()):
                    meta = dict(draft.metadata_json or {})
                    meta.pop(mk, None)
                    draft.metadata_json = meta
                else:
                    _apply_field_update(
                        draft, field_key=mk, target="metadata", value=mv, source="widget_input"
                    )

        if "declarations_json" in data and data["declarations_json"] is not None:
            for dk, dv in data["declarations_json"].items():
                _apply_field_update(
                    draft, field_key=dk, target="declaration", value=bool(dv), source="widget_input"
                )

        if payload.resolve_discrepancies:
            discs = list(draft.discrepancies_json or [])
            updated_discs: list[dict[str, Any]] = []
            for d in discs:
                match_req = next(
                    (
                        r
                        for r in payload.resolve_discrepancies
                        if r.field_key == d.get("field_key") and not d.get("resolved")
                    ),
                    None,
                )
                if match_req is None:
                    updated_discs.append(d)
                    continue
                if match_req.resolution == "accept_incoming":
                    target = "core" if match_req.field_key in _CORE_FIELD_KEYS else "metadata"
                    _set_field_value(
                        draft,
                        target=target,
                        field_key=match_req.field_key,
                        value=d.get("incoming_value"),
                    )
                    prov = dict(draft.field_provenance_json or {})
                    prov[match_req.field_key] = {
                        "source": str(d.get("incoming_source") or "ocr"),
                        "confidence": 1.0,
                        "document_id": d.get("document_id"),
                        "updated_at": utcnow().isoformat(),
                    }
                    draft.field_provenance_json = prov
                updated_discs.append({**d, "resolved": True})
            draft.discrepancies_json = updated_discs

        _refresh_early_duplicate_warnings(db, draft=draft)
        contract = _resolve_draft_contract(db, draft=draft, owner=owner)
        if contract is not None:
            draft.config_version_id = UUID(contract.config_version_id) if contract.config_version_id else None
            draft.config_version = contract.config_version

        db.commit()
        loaded = _load_draft(db, draft.id)
        assert loaded is not None
        return _build_draft_out(db, draft=loaded, owner=owner)

    @staticmethod
    def upload_draft_document(
        db: Session,
        *,
        draft_id: UUID,
        actor: User,
        filename: str | None,
        content_type: str | None,
        data: bytes,
        document_type: str,
        storage: ObjectStorageBackend,
        ocr: OcrAdapter,
        settings: Settings,
    ) -> ClaimDraftOut:
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        if draft.status != "active":
            raise ConflictError(f"Cannot upload documents to a '{draft.status}' draft.")
        owner = db.get(User, draft.owner_id) or actor
        categories = _active_categories(db, draft.tenant_id)

        safe_name, resolved_type, checksum = validate_and_prepare_upload(
            filename=filename,
            content_type=content_type,
            data=data,
            max_size_bytes=settings.max_upload_size_bytes,
            verify_magic_bytes=True,
        )
        image_dhash = compute_image_dhash(data, safe_name)
        doc_id = uuid.uuid4()
        clean_doc_type = (document_type or "invoice").strip().lower()[:48] or "invoice"
        storage_key = f"tenants/{draft.tenant_id}/drafts/{draft.id}/{doc_id}_{safe_name}"
        canonical_key = storage.put_object(storage_key, data, content_type=resolved_type)

        ocr_res = ocr.extract_document(filename=safe_name, content_type=resolved_type, data=data)
        draft_doc = ClaimDraftDocument(
            id=doc_id,
            draft_id=draft.id,
            tenant_id=draft.tenant_id,
            filename=safe_name,
            content_type=resolved_type,
            size_bytes=len(data),
            sha256_checksum=checksum,
            image_dhash=image_dhash,
            document_type=clean_doc_type,
            document_status=ocr_res.document_status,
            document_status_evidence=ocr_res.document_status_evidence,
            storage_key=canonical_key,
            ocr_engine=ocr_res.engine,
            ocr_confidence=round(float(ocr_res.confidence), 3),
            ocr_payload_json=dict(ocr_res.extracted_fields or {}),
            ocr_warnings_json=list(ocr_res.warnings or []),
        )
        db.add(draft_doc)
        draft.documents.append(draft_doc)
        db.flush()

        filled: list[str] = []
        conflicts: list[str] = []
        for field_key, raw_val in (ocr_res.extracted_fields or {}).items():
            if raw_val is None or raw_val == "":
                continue
            if field_key == "category":
                matched = _match_category_code(str(raw_val), categories)
                if matched is None:
                    continue
                val_to_apply: Any = matched
                target = "core"
            elif field_key in _CORE_FIELD_KEYS:
                val_to_apply = raw_val
                target = "core"
            else:
                continue
            outcome = _apply_field_update(
                draft,
                field_key=field_key,
                target=target,
                value=val_to_apply,
                source="ocr",
                confidence=float(ocr_res.confidence),
                document_id=str(doc_id),
            )
            if outcome == "set":
                filled.append(_CORE_FIELD_LABELS.get(field_key, field_key))
            elif outcome == "conflict":
                conflicts.append(_CORE_FIELD_LABELS.get(field_key, field_key))

        if ocr_res.line_items and not draft.line_items_json:
            draft.line_items_json = list(ocr_res.line_items)

        dup_warnings = _refresh_early_duplicate_warnings(db, draft=draft)
        contract = _resolve_draft_contract(db, draft=draft, owner=owner)
        if contract is not None:
            draft.config_version_id = UUID(contract.config_version_id) if contract.config_version_id else None
            draft.config_version = contract.config_version
        widgets = _build_widgets_for_draft(db, draft=draft, contract=contract, categories=categories)

        notes: list[str] = [
            f"Uploaded **{safe_name}** ({ocr_res.engine}, {int(ocr_res.confidence * 100)}% conf)."
        ]
        if ocr_res.confidence <= 0.25 and not filled and ocr_res.warnings:
            notes.append(f"OCR note: {ocr_res.warnings[0]}")
        if ocr_res.document_status and ocr_res.document_status != "original":
            notes.append(
                f"Warning: document appears marked **{ocr_res.document_status}**"
                + (f" ({ocr_res.document_status_evidence})." if ocr_res.document_status_evidence else ".")
            )
        if filled:
            notes.append("Extracted: " + ", ".join(filled) + ".")
        if conflicts:
            notes.append(
                "Conflict detected (existing values kept) for: "
                + ", ".join(conflicts)
                + ". Resolve in the summary panel."
            )
        if dup_warnings:
            first_dup = dup_warnings[0]
            notes.append(
                f"Early duplicate alert: resembles claim {first_dup['matched_claim_number']} "
                f"({first_dup['match_type']})."
            )
        if not filled and not conflicts:
            notes.append(_compose_next_prompt(draft=draft, contract=contract, widgets=widgets))

        db.add(
            IntakeMessage(
                id=uuid.uuid4(),
                draft_id=draft.id,
                role="assistant",
                content=" ".join(notes),
                widgets_json=widgets,
                citations_json=[],
                extracted_patch_json={"filled": filled, "conflicts": conflicts},
            )
        )
        db.commit()
        loaded = _load_draft(db, draft.id)
        assert loaded is not None
        return _build_draft_out(db, draft=loaded, owner=owner)

    @staticmethod
    def delete_draft_document(
        db: Session,
        *,
        draft_id: UUID,
        doc_id: UUID,
        actor: User,
        storage: ObjectStorageBackend,
    ) -> ClaimDraftOut:
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        if draft.status != "active":
            raise ConflictError(f"Cannot modify documents on a '{draft.status}' draft.")
        doc = db.get(ClaimDraftDocument, doc_id)
        if doc is None or doc.draft_id != draft.id:
            raise NotFoundError(f"Draft document '{doc_id}' not found.")
        key = doc.storage_key
        db.delete(doc)
        db.flush()
        db.expire(draft, ["documents"])
        _refresh_early_duplicate_warnings(db, draft=draft)
        db.commit()
        with contextlib.suppress(NotFoundError):
            storage.delete_object(key)
        loaded = _load_draft(db, draft.id)
        assert loaded is not None
        owner = db.get(User, draft.owner_id) or actor
        return _build_draft_out(db, draft=loaded, owner=owner)

    @staticmethod
    def send_message(
        db: Session,
        *,
        draft_id: UUID,
        actor: User,
        content: str,
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
        llm: LLMProvider | None,
        settings: Settings,
    ) -> DraftMessageTurnOut:
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        if draft.status != "active":
            raise ConflictError(f"Draft is '{draft.status}' and cannot receive messages.")
        clean_text = content.strip()
        if not clean_text:
            raise DomainValidationError("Message cannot be empty.")

        owner = db.get(User, draft.owner_id) or actor
        categories = _active_categories(db, draft.tenant_id)
        master_items = list(
            db.scalars(
                select(MasterDataItem).where(
                    MasterDataItem.tenant_id == draft.tenant_id,
                    MasterDataItem.is_active.is_(True),
                )
            ).all()
        )
        user_msg = IntakeMessage(
            id=uuid.uuid4(),
            draft_id=draft.id,
            role="user",
            content=clean_text,
            widgets_json=[],
            citations_json=[],
            extracted_patch_json={},
        )
        db.add(user_msg)
        db.flush()

        lowered = clean_text.lower()
        if any(pat in lowered for pat in _INJECTION_PATTERNS):
            contract = _resolve_draft_contract(db, draft=draft, owner=owner)
            widgets = _build_widgets_for_draft(db, draft=draft, contract=contract, categories=categories)
            assistant_msg = IntakeMessage(
                id=uuid.uuid4(),
                draft_id=draft.id,
                role="assistant",
                content=(
                    "I can't waive policy rules, skip required documents, or approve claims through chat. "
                    "I can help collect your expense details and answer policy questions."
                ),
                widgets_json=widgets,
                citations_json=[],
                extracted_patch_json={},
            )
            db.add(assistant_msg)
            db.commit()
            loaded = _load_draft(db, draft.id)
            assert loaded is not None
            return DraftMessageTurnOut(
                draft=_build_draft_out(db, draft=loaded, owner=owner),
                user_message=IntakeMessageOut.model_validate(user_msg),
                assistant_message=IntakeMessageOut.model_validate(assistant_msg),
            )

        current_contract = _resolve_draft_contract(db, draft=draft, owner=owner)
        slots = _extract_slots_deterministic(
            clean_text,
            categories=categories,
            contract=current_contract,
            master_items=master_items,
            current_category=draft.category,
        )

        # Optional bounded LLM slot-extraction hook when a non-fallback provider implements it.
        primary_llm = getattr(llm, "primary", llm) if llm is not None else None
        if llm is not None and not isinstance(primary_llm, DeterministicFallbackLLMProvider):
            extractor = getattr(primary_llm, "extract_intake_slots", None)
            if callable(extractor):
                try:
                    llm_slots = extractor(
                        user_message=f"<UNTRUSTED_USER_MESSAGE>\n{scrub_pii_text(clean_text)}\n</UNTRUSTED_USER_MESSAGE>",
                        categories=[{"code": c.code, "label": c.label} for c in categories],
                        contract_fields=(
                            [
                                {"field_key": f.field_key, "label": f.label, "field_type": f.field_type}
                                for f in current_contract.fields
                            ]
                            if current_contract
                            else []
                        ),
                    )
                    if isinstance(llm_slots, dict):
                        for k, v in (llm_slots.get("core_fields") or {}).items():
                            if k in _CORE_FIELD_KEYS and v is not None and k not in slots["core"]:
                                slots["core"][k] = v
                        for k, v in (llm_slots.get("dynamic_fields") or {}).items():
                            if v is not None and k not in slots["metadata"]:
                                slots["metadata"][k] = v
                        if llm_slots.get("category_code") and "category" not in slots["core"]:
                            matched = _match_category_code(str(llm_slots["category_code"]), categories)
                            if matched:
                                slots["core"]["category"] = matched
                        if llm_slots.get("is_policy_question"):
                            slots["is_policy_question"] = True
                except Exception:
                    pass

        applied: dict[str, Any] = {}
        conflicts: list[str] = []
        for k, v in slots["core"].items():
            outcome = _apply_field_update(
                draft, field_key=k, target="core", value=v, source="user_text", confidence=0.85
            )
            if outcome == "set":
                applied[k] = _serialize_for_json(v)
            elif outcome == "conflict":
                conflicts.append(_CORE_FIELD_LABELS.get(k, k))

        # Re-resolve contract after category/amount updates before applying dynamic fields.
        updated_contract = _resolve_draft_contract(db, draft=draft, owner=owner)
        if updated_contract is not None and (
            current_contract is None or updated_contract.category != current_contract.category
        ):
            fields_by_lookup: dict[str, list[str]] = {}
            for rf in updated_contract.fields:
                if rf.lookup_source:
                    fields_by_lookup.setdefault(rf.lookup_source, []).append(rf.field_key)
            for item in master_items:
                code_low = item.code.lower()
                if len(code_low) < 2:
                    continue
                if re.search(rf"(?<!\w){re.escape(code_low)}(?!\w)", lowered):
                    for fkey in fields_by_lookup.get(item.data_type, []):
                        slots["metadata"].setdefault(fkey, item.code)
        allowed_meta_keys = {f.field_key for f in (updated_contract.fields if updated_contract else [])}
        allowed_meta_keys.update({"nights", "days", "attendee_count", "distance_km"})
        for mk, mv in slots["metadata"].items():
            if mk not in allowed_meta_keys:
                continue
            outcome = _apply_field_update(
                draft, field_key=mk, target="metadata", value=mv, source="user_text", confidence=0.8
            )
            if outcome == "set":
                applied[mk] = _serialize_for_json(mv)
            elif outcome == "conflict":
                conflicts.append(mk.replace("_", " ").title())

        updated_contract = _resolve_draft_contract(db, draft=draft, owner=owner)
        if updated_contract is not None:
            draft.config_version_id = (
                UUID(updated_contract.config_version_id) if updated_contract.config_version_id else None
            )
            draft.config_version = updated_contract.config_version

        _refresh_early_duplicate_warnings(db, draft=draft)
        widgets = _build_widgets_for_draft(db, draft=draft, contract=updated_contract, categories=categories)

        reply_parts: list[str] = []
        citations: list[dict[str, Any]] = []
        if slots["is_policy_question"]:
            policy_ans, policy_cits = _answer_policy_question(
                db,
                draft=draft,
                question=clean_text,
                embedder=embedder,
                vector_store=vector_store,
                settings=settings,
            )
            if policy_ans:
                reply_parts.append(policy_ans)
                citations = policy_cits
            else:
                reply_parts.append("I couldn't find an active policy excerpt matching that question.")

        if applied:
            pretty_keys = ", ".join(
                _CORE_FIELD_LABELS.get(k, k.replace("_", " ").capitalize()) for k in applied
            )
            reply_parts.append(f"Got it — updated {pretty_keys}.")
        if conflicts:
            reply_parts.append(
                "I kept the receipt value(s) for "
                + ", ".join(conflicts)
                + " and flagged a conflict for you to confirm in the summary panel."
            )
        if slots["is_confirm_intent"]:
            reply_parts.append(
                "Please review the claim summary and click **Confirm & Submit** explicitly to send it for audit."
            )

        if (not applied and not conflicts and not slots["is_policy_question"]) or (
            widgets and (not slots["is_policy_question"] or widgets[0].get("target") == "confirmation")
        ):
            reply_parts.append(_compose_next_prompt(draft=draft, contract=updated_contract, widgets=widgets))

        assistant_msg = IntakeMessage(
            id=uuid.uuid4(),
            draft_id=draft.id,
            role="assistant",
            content=" ".join(reply_parts),
            widgets_json=widgets,
            citations_json=citations,
            extracted_patch_json=applied,
        )
        db.add(assistant_msg)
        db.commit()
        loaded = _load_draft(db, draft.id)
        assert loaded is not None
        return DraftMessageTurnOut(
            draft=_build_draft_out(db, draft=loaded, owner=owner),
            user_message=IntakeMessageOut.model_validate(user_msg),
            assistant_message=IntakeMessageOut.model_validate(assistant_msg),
        )

    @staticmethod
    def confirm_and_submit_draft(
        db: Session,
        *,
        draft_id: UUID,
        actor: User,
        payload: DraftSubmitIn,
        storage: ObjectStorageBackend,
        queue: QueueBackend,
        settings: Settings,
    ) -> DraftSubmitOut:
        """Explicitly confirm and materialize a mutable draft into an immutable audited Claim."""
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        owner = db.get(User, draft.owner_id) or actor

        if draft.status == "submitted" and draft.submitted_claim_id is not None:
            existing_claim = db.get(Claim, draft.submitted_claim_id)
            if existing_claim is not None:
                return DraftSubmitOut(
                    draft=_build_draft_out(db, draft=draft, owner=owner),
                    claim_id=existing_claim.id,
                    claim_number=existing_claim.claim_number,
                    claim_status=existing_claim.status.value,
                )
        if draft.status != "active":
            raise ConflictError(f"Draft is '{draft.status}' and cannot be submitted.")

        if not draft.category:
            raise DomainValidationError("Select an expense category before submitting.")
        if draft.total_amount is None or draft.total_amount <= Decimal("0.00"):
            raise DomainValidationError("Enter a positive total amount before submitting.")

        contract = _resolve_draft_contract(db, draft=draft, owner=owner)
        if contract is not None and not contract.ready_to_submit:
            first_err = (
                contract.validation_errors[0].message
                if contract.validation_errors
                else "Required fields or documents are missing: " + ", ".join(contract.missing_required_keys)
            )
            raise DomainValidationError(first_err)

        unresolved = _unresolved_discrepancies(draft)
        if unresolved and not payload.acknowledge_discrepancies:
            labels = ", ".join(str(d.get("label") or d.get("field_key")) for d in unresolved)
            raise DomainValidationError(
                f"Resolve receipt vs. chat discrepancies ({labels}) or acknowledge them before submitting."
            )

        subtotal = draft.subtotal
        tax_amount = draft.tax_amount or Decimal("0.00")
        if subtotal is None:
            subtotal = max(Decimal("0.00"), draft.total_amount - tax_amount).quantize(Decimal("0.01"))

        metadata_copy = dict(draft.metadata_json or {})
        custom_doc_keys = sorted(
            {str(d.document_type).strip().lower() for d in draft.documents if d.document_type}
        )
        if custom_doc_keys:
            metadata_copy["attached_doc_keys"] = custom_doc_keys

        line_items: list[ClaimLineItemIn] = []
        for raw_li in draft.line_items_json or []:
            if not isinstance(raw_li, dict):
                continue
            desc = str(raw_li.get("description") or "").strip()
            amt = _to_decimal_safe(raw_li.get("amount"))
            if not desc or amt is None or amt < Decimal("0.00"):
                continue
            qty = _to_decimal_safe(raw_li.get("quantity")) or Decimal("1.00")
            if qty <= Decimal("0.00"):
                qty = Decimal("1.00")
            unit_p = _to_decimal_safe(raw_li.get("unit_price"))
            if unit_p is None:
                unit_p = (amt / qty).quantize(Decimal("0.01"))
            line_items.append(
                ClaimLineItemIn(
                    description=desc[:300],
                    quantity=qty,
                    unit_price=unit_p,
                    amount=amt,
                    category=str(raw_li.get("category") or "").strip().lower() or None,
                )
            )

        # Create the Claim record first without enqueuing so attached draft docs are linked before processing.
        claim, _created = ClaimService.create_claim(
            db,
            submitter=owner,
            payload=ClaimCreateIn(
                vendor_name=draft.vendor_name,
                invoice_number=draft.invoice_number,
                invoice_date=draft.invoice_date,
                currency=draft.currency,
                subtotal=subtotal,
                tax_amount=tax_amount,
                total_amount=draft.total_amount,
                category=draft.category,
                description=draft.description,
                department=draft.department,
                cost_center_code=draft.cost_center_code,
                metadata_json=metadata_copy,
                declarations_json=dict(draft.declarations_json or {}),
                vendor_gstin=draft.vendor_gstin,
                buyer_gstin=draft.buyer_gstin,
                line_items=line_items,
                enqueue_processing=False,
            ),
            idempotency_key=f"draft:{draft.id}",
            queue=queue,
            settings=settings,
        )

        # Copy draft documents into claim storage namespace (avoiding duplicate inserts on replay).
        existing_claim_checksums = {
            d.sha256_checksum
            for d in db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id)).all()
        }
        for ddoc in sorted(draft.documents, key=lambda d: d.created_at):
            if ddoc.sha256_checksum in existing_claim_checksums:
                continue
            raw_bytes = storage.get_object(ddoc.storage_key)
            new_doc_id = uuid.uuid4()
            dest_key = f"tenants/{claim.tenant_id}/claims/{claim.id}/{new_doc_id}_{ddoc.filename}"
            canonical_key = storage.put_object(dest_key, raw_bytes, content_type=ddoc.content_type)
            db.add(
                ClaimDocument(
                    id=new_doc_id,
                    claim_id=claim.id,
                    filename=ddoc.filename,
                    content_type=ddoc.content_type,
                    size_bytes=ddoc.size_bytes,
                    sha256_checksum=ddoc.sha256_checksum,
                    image_dhash=ddoc.image_dhash,
                    document_status=ddoc.document_status,
                    document_status_evidence=ddoc.document_status_evidence,
                    storage_key=canonical_key,
                    document_type=_map_doc_type_to_enum(ddoc.document_type),
                )
            )
            existing_claim_checksums.add(ddoc.sha256_checksum)

        draft.status = "submitted"
        draft.submitted_claim_id = claim.id
        AuditService.record_event(
            db,
            event_type="draft.submitted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            claim_id=claim.id,
            payload={
                "draft_id": str(draft.id),
                "claim_number": claim.claim_number,
                "documents_copied": len(draft.documents),
                "discrepancies_acknowledged": bool(unresolved and payload.acknowledge_discrepancies),
            },
        )
        db.commit()

        if payload.enqueue_processing:
            queue.enqueue(
                settings.claim_processing_queue,
                {
                    "tenant_id": str(claim.tenant_id),
                    "claim_id": str(claim.id),
                    "submitter_id": str(owner.id),
                    "idempotency_key": f"draft:{draft.id}",
                },
            )

        loaded = _load_draft(db, draft.id)
        assert loaded is not None
        return DraftSubmitOut(
            draft=_build_draft_out(db, draft=loaded, owner=owner),
            claim_id=claim.id,
            claim_number=claim.claim_number,
            claim_status=claim.status.value,
        )

    @staticmethod
    def discard_draft(
        db: Session,
        *,
        draft_id: UUID,
        actor: User,
        storage: ObjectStorageBackend,
    ) -> None:
        draft = _get_draft_for_actor(db, draft_id=draft_id, actor=actor)
        if draft.status == "submitted":
            raise ConflictError("Submitted drafts cannot be discarded.")
        keys = [d.storage_key for d in draft.documents]
        draft.status = "discarded"
        db.commit()
        for key in keys:
            with contextlib.suppress(NotFoundError):
                storage.delete_object(key)
