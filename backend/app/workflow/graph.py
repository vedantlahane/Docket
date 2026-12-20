"""LangGraph claim processing orchestrator with durable checkpoints, interrupt/resume, parallel barrier, and deterministic router."""

from __future__ import annotations

import inspect
import operator
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, TypedDict
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import AuditSynthesisOutput, LLMProvider
from backend.app.adapters.ocr import OcrAdapter
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.duplicate_agent import run_duplicate_agent
from backend.app.agents.policy_rag_agent import run_policy_rag_agent
from backend.app.agents.synthesis_agent import run_synthesis_agent
from backend.app.agents.validation_agent import run_validation_agent
from backend.app.core.config import Settings
from backend.app.core.exceptions import InvalidStateTransitionError, NotFoundError, TransientProcessingError
from backend.app.core.metrics import WORKFLOW_DURATION_SECONDS
from backend.app.db.base import utcnow
from backend.app.db.models import (
    AgentFinding,
    Claim,
    ClaimDocument,
    ClaimLineItem,
    DuplicateMatch,
    ExtractedData,
    ExtractedField,
    ReviewDecision,
)
from backend.app.schemas.common import (
    ActorType,
    AgentType,
    ClaimStatus,
    FindingSeverity,
    ReviewAction,
    RiskLevel,
)
from backend.app.schemas.workflow import ClaimProcessingResultOut
from backend.app.services.audit_service import AuditService
from backend.app.services.chaos_service import ChaosService
from backend.app.services.claim_service import compute_claim_fingerprint
from backend.app.services.notification_service import NotificationService
from backend.app.workflow.checkpointer import build_checkpointer
from backend.app.workflow.models import (
    EXTRACTED_FIELD_LABELS,
    AgentFailure,
    AgentOutcome,
    RoutingContext,
)
from backend.app.workflow.router import evaluate_routing_table
from backend.app.workflow.telemetry import emit_workflow_event, record_agent_run

TERMINAL_CLAIM_STATUSES = {ClaimStatus.APPROVED, ClaimStatus.REJECTED}


def _merge_dict_reducer(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged = dict(left or {})
    merged.update(right or {})
    return merged


class ClaimWorkflowState(TypedDict):
    """Typed workflow state persisted across LangGraph super-steps and checkpoints."""

    claim_id: str
    thread_id: str
    claim_number: str
    claim_ctx: dict[str, Any]
    documents: list[dict[str, Any]]
    all_docs_known: bool
    precheck_matches: list[dict[str, Any]]
    ocr_results: list[dict[str, Any]]
    passed_quality_gate: bool
    missing_fields: list[str]
    confidence_score: float
    final_status: str
    risk_level: str | None
    agent_outcomes: Annotated[dict[str, dict[str, Any]], _merge_dict_reducer]
    agent_failures: list[dict[str, Any]]
    findings: Annotated[list[dict[str, Any]], operator.add]
    token_usage_entries: Annotated[list[dict[str, int]], operator.add]
    trace: Annotated[list[dict[str, Any]], operator.add]


@dataclass
class WorkflowRuntime:
    """Non-serialized runtime dependencies injected into LangGraph nodes."""

    settings: Settings
    session_factory: sessionmaker[Session]
    storage: ObjectStorageBackend
    embedder: EmbeddingProvider
    vector_store: FaissPolicyVectorStore
    ocr: OcrAdapter
    llm: LLMProvider
    queue: QueueBackend | None = None


def _serialize_claim(claim: Claim) -> dict[str, Any]:
    return {
        "tenant_id": str(claim.tenant_id),
        "claim_id": str(claim.id),
        "claim_number": claim.claim_number,
        "submitter_id": str(claim.submitter_id),
        "vendor_name": claim.vendor_name,
        "invoice_number": claim.invoice_number,
        "invoice_date": claim.invoice_date.isoformat() if claim.invoice_date else None,
        "currency": claim.currency,
        "subtotal": f"{claim.subtotal:.2f}",
        "tax_amount": f"{claim.tax_amount:.2f}",
        "total_amount": f"{claim.total_amount:.2f}",
        "category": claim.category,
        "description": claim.description,
        "department": claim.department,
        "cost_center_code": claim.cost_center_code,
        "config_version": claim.config_version,
        "metadata_json": dict(claim.metadata_json or {}),
        "declarations_json": dict(claim.declarations_json or {}),
        "vendor_gstin": claim.vendor_gstin,
        "buyer_gstin": claim.buyer_gstin,
        "document_checksums": [
            doc.sha256_checksum for doc in (claim.__dict__.get("documents") or []) if doc.sha256_checksum
        ],
        "document_dhashes": [
            doc.image_dhash for doc in (claim.__dict__.get("documents") or []) if doc.image_dhash
        ],
        "document_statuses": [
            {
                "document_id": str(doc.id),
                "filename": doc.filename,
                "document_type": doc.document_type.value if doc.document_type else "invoice",
                "document_status": doc.document_status or "original",
                "evidence": doc.document_status_evidence,
            }
            for doc in (claim.__dict__.get("documents") or [])
        ],
        "line_items": [
            {
                "id": str(item.id),
                "description": item.description,
                "quantity": str(item.quantity),
                "unit_price": f"{item.unit_price:.2f}",
                "amount": f"{item.amount:.2f}",
                "category": item.category,
            }
            for item in claim.line_items
        ],
    }


def _to_decimal(val: Any) -> Decimal | None:
    if val is None:
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return None


def _to_date(val: Any) -> date | None:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def _aggregate_tokens(entries: list[dict[str, int]]) -> dict[str, int]:
    totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for entry in entries:
        for key in totals:
            totals[key] += int(entry.get(key, 0))
    return totals


def _upsert_extracted_fields(
    db: Session,
    *,
    claim: Claim,
    document_id: UUID | None,
    avg_conf: float,
    missing_set: set[str],
    ocr_fields: dict[str, Any],
) -> None:
    existing = {
        ef.field_key: ef
        for ef in db.scalars(select(ExtractedField).where(ExtractedField.claim_id == claim.id)).all()
    }
    for key, label in EXTRACTED_FIELD_LABELS.items():
        val_obj = getattr(claim, key, None)
        val_str = (
            val_obj.isoformat()
            if isinstance(val_obj, date)
            else (str(val_obj) if val_obj is not None else None)
        )
        ef = existing.get(key)
        if ef is not None:
            if ef.source == "manual":
                continue
            ef.value = val_str
            ef.confidence = 0.0 if key in missing_set else round(avg_conf if key in ocr_fields else 0.9, 4)
            if document_id is not None:
                ef.document_id = document_id
        else:
            db.add(
                ExtractedField(
                    claim_id=claim.id,
                    document_id=document_id,
                    field_key=key,
                    label=label,
                    value=val_str,
                    confidence=0.0
                    if key in missing_set
                    else round(avg_conf if key in ocr_fields else 0.9, 4),
                    bbox_json=None,
                    source="ocr" if key in ocr_fields else "claim_form",
                )
            )


class ClaimWorkflowOrchestrator:
    """Compiles and executes Docket's LangGraph claim audit pipeline."""

    def __init__(self, runtime: WorkflowRuntime) -> None:
        self.runtime = runtime
        self.checkpointer, self._pg_pool = build_checkpointer(runtime.settings.database_url)
        self._agent_status_lock = threading.Lock()
        self._live_agent_states: dict[str, dict[str, str]] = {}
        self.graph = self._build_graph()

    def close(self) -> None:
        """Close backing PostgresSaver pool cleanly when shutting down."""
        if self._pg_pool is not None:
            self._pg_pool.close()

    def _init_live_agents(self, thread_id: str) -> dict[str, str]:
        with self._agent_status_lock:
            state = {"validation": "pending", "duplicate": "pending", "policy_rag": "pending"}
            self._live_agent_states[thread_id] = state
            return dict(state)

    def _update_live_agent(self, thread_id: str, agent_key: str, status_val: str) -> dict[str, str]:
        with self._agent_status_lock:
            current = self._live_agent_states.setdefault(
                thread_id,
                {"validation": "pending", "duplicate": "pending", "policy_rag": "pending"},
            )
            current[agent_key] = status_val
            return dict(current)

    def has_pending_interrupt(self, thread_id: str | None) -> bool:
        """Return True when the given thread is currently paused at a LangGraph interrupt."""
        if not thread_id:
            return False
        try:
            snap = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        except Exception:
            return False
        return bool(snap and snap.next)

    def _build_graph(self):
        runtime = self.runtime
        builder = StateGraph(ClaimWorkflowState)

        def retrieve_documents(state: ClaimWorkflowState, config: RunnableConfig) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            doc_cache: dict[str, bytes] = config.get("configurable", {}).get("doc_cache", {})
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            agents = self._init_live_agents(thread_id)

            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="reading",
                agents=agents,
                max_retries=max(1, runtime.settings.max_job_retries),
                message="Fetching claim metadata and documents from object storage.",
            )

            with runtime.session_factory() as db:
                claim = db.scalar(
                    select(Claim)
                    .where(Claim.id == claim_uuid)
                    .options(
                        selectinload(Claim.line_items),
                        selectinload(Claim.documents),
                    )
                )
                if claim is None:
                    raise NotFoundError(f"Claim '{claim_uuid}' not found.")
                if claim.status in TERMINAL_CLAIM_STATUSES:
                    raise InvalidStateTransitionError(
                        f"Claim '{claim.claim_number}' is in terminal status '{claim.status.value}'."
                    )

                claim.status = ClaimStatus.PROCESSING
                claim.checkpoint_thread_id = thread_id
                AuditService.record_event(
                    db,
                    event_type="claim.processing_started",
                    actor_type=ActorType.WORKER,
                    claim_id=claim.id,
                    payload={"claim_number": claim.claim_number, "thread_id": thread_id},
                )
                db.commit()

                docs_meta: list[dict[str, Any]] = []
                for doc in claim.documents:
                    raw_bytes = runtime.storage.get_object(doc.storage_key)
                    doc_cache[str(doc.id)] = raw_bytes
                    docs_meta.append(
                        {
                            "id": str(doc.id),
                            "filename": doc.filename,
                            "content_type": doc.content_type,
                            "document_type": doc.document_type.value,
                            "storage_key": doc.storage_key,
                        }
                    )
                claim_ctx = _serialize_claim(claim)
                claim_number = claim.claim_number

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="workflow",
                tool="fetch_from_s3",
                started_at=started_at,
                duration_ms=elapsed_ms,
                input_data={"claim_id": str(claim_uuid)},
                output_data={"documents_fetched": len(docs_meta)},
            )
            return {
                "claim_number": claim_number,
                "claim_ctx": claim_ctx,
                "documents": docs_meta,
                "trace": [{"node": "retrieve_documents", "duration_ms": elapsed_ms, "docs": len(docs_meta)}],
            }

        def precheck_duplicate(state: ClaimWorkflowState) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            docs = state.get("documents", [])
            precheck_matches: list[dict[str, Any]] = []
            all_docs_known = False

            if runtime.settings.skip_known_bills and docs:
                with runtime.session_factory() as db:
                    cur_claim = db.get(Claim, claim_uuid)
                    cur_submitter_id = cur_claim.submitter_id if cur_claim else None
                    cur_tenant_id = cur_claim.tenant_id if cur_claim else None
                    cur_docs = list(
                        db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim_uuid)).all()
                    )
                    unique_checksums = {
                        d.sha256_checksum.strip().lower() for d in cur_docs if d.sha256_checksum
                    }
                    if unique_checksums:
                        matched_checksums: set[str] = set()
                        prior_stmt = (
                            select(ClaimDocument, Claim)
                            .join(Claim, ClaimDocument.claim_id == Claim.id)
                            .where(
                                Claim.id != claim_uuid,
                                Claim.status != ClaimStatus.REJECTED,
                                ClaimDocument.sha256_checksum.in_(list(unique_checksums)),
                            )
                            .order_by(Claim.created_at.asc())
                        )
                        if cur_tenant_id is not None:
                            prior_stmt = prior_stmt.where(Claim.tenant_id == cur_tenant_id)
                        prior_rows = list(db.execute(prior_stmt).all())
                        seen_prior_claims: set[UUID] = set()
                        for prior_doc, prior_claim in prior_rows:
                            matched_checksums.add(prior_doc.sha256_checksum.strip().lower())
                            if prior_claim.id in seen_prior_claims:
                                continue
                            seen_prior_claims.add(prior_claim.id)
                            cross_emp = (
                                cur_submitter_id is not None and prior_claim.submitter_id != cur_submitter_id
                            )
                            cur_total = _to_decimal(state["claim_ctx"].get("total_amount")) or Decimal("0.00")
                            precheck_matches.append(
                                {
                                    "matched_claim_id": str(prior_claim.id),
                                    "matched_claim_number": prior_claim.claim_number,
                                    "matched_submitter_id": str(prior_claim.submitter_id),
                                    "cross_employee": cross_emp,
                                    "sha256_checksum": prior_doc.sha256_checksum,
                                    "matched_vendor_name": prior_claim.vendor_name,
                                    "matched_invoice_number": prior_claim.invoice_number,
                                    "matched_invoice_date": (
                                        prior_claim.invoice_date.isoformat()
                                        if prior_claim.invoice_date
                                        else None
                                    ),
                                    "matched_total_amount": f"{Decimal(str(prior_claim.total_amount)):.2f}",
                                    "matched_currency": prior_claim.currency,
                                    "differences": [
                                        {
                                            "field": "vendorName",
                                            "label": "Vendor",
                                            "currentValue": state["claim_ctx"].get("vendor_name") or "—",
                                            "matchedValue": prior_claim.vendor_name or "—",
                                            "differs": (state["claim_ctx"].get("vendor_name") or "").lower()
                                            != (prior_claim.vendor_name or "").lower(),
                                        },
                                        {
                                            "field": "invoiceNumber",
                                            "label": "Invoice #",
                                            "currentValue": state["claim_ctx"].get("invoice_number") or "—",
                                            "matchedValue": prior_claim.invoice_number or "—",
                                            "differs": (
                                                state["claim_ctx"].get("invoice_number") or ""
                                            ).lower()
                                            != (prior_claim.invoice_number or "").lower(),
                                        },
                                        {
                                            "field": "invoiceDate",
                                            "label": "Date",
                                            "currentValue": state["claim_ctx"].get("invoice_date") or "—",
                                            "matchedValue": (
                                                prior_claim.invoice_date.isoformat()
                                                if prior_claim.invoice_date
                                                else "—"
                                            ),
                                            "differs": (state["claim_ctx"].get("invoice_date") or "—")
                                            != (
                                                prior_claim.invoice_date.isoformat()
                                                if prior_claim.invoice_date
                                                else "—"
                                            ),
                                        },
                                        {
                                            "field": "totalAmount",
                                            "label": "Total",
                                            "currentValue": f"{cur_total:.2f}",
                                            "matchedValue": f"{Decimal(str(prior_claim.total_amount)):.2f}",
                                            "differs": f"{cur_total:.2f}"
                                            != f"{Decimal(str(prior_claim.total_amount)):.2f}",
                                        },
                                    ],
                                }
                            )
                        all_docs_known = len(matched_checksums) == len(unique_checksums)

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="precheck",
                tool="precheck_duplicate",
                started_at=started_at,
                duration_ms=elapsed_ms,
                input_data={"docs_checked": len(docs)},
                output_data={"all_docs_known": all_docs_known, "matches": len(precheck_matches)},
            )
            return {
                "all_docs_known": all_docs_known,
                "precheck_matches": precheck_matches,
                "trace": [
                    {
                        "node": "precheck_duplicate",
                        "duration_ms": elapsed_ms,
                        "all_docs_known": all_docs_known,
                        "matches": len(precheck_matches),
                    }
                ],
            }

        def route_after_precheck(state: ClaimWorkflowState) -> str:
            return "precheck_short_circuit" if state.get("all_docs_known") else "ocr_extract"

        def precheck_short_circuit(state: ClaimWorkflowState) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            matches = state.get("precheck_matches", [])
            matched_rule_id = "R1_PRECHECK_KNOWN_DOCUMENT"
            summary_text = (
                f"Pre-OCR duplicate check matched all {len(state.get('documents', []))} uploaded "
                "file(s) to previously processed claim(s); skipped OCR and LLM evaluation."
            )

            precheck_findings: list[dict[str, Any]] = []
            for m in matches:
                prefix = (
                    "Pre-OCR cross-employee identical document"
                    if m.get("cross_employee")
                    else "Pre-OCR identical document upload"
                )
                precheck_findings.append(
                    {
                        "agent_type": AgentType.DUPLICATE.value,
                        "severity": FindingSeverity.CRITICAL.value,
                        "rule_code": "DOCUMENT_HASH_DUPLICATE",
                        "source_field_key": "vendor_name",
                        "title": f"{prefix}: {m['matched_claim_number']}",
                        "explanation": (
                            f"Document SHA-256 already exists on claim {m['matched_claim_number']}; "
                            "OCR and LLM calls skipped."
                        ),
                        "citations": [],
                        "structured_output": {
                            "matched_claim_id": m["matched_claim_id"],
                            "matched_claim_number": m["matched_claim_number"],
                            "matched_submitter_id": m["matched_submitter_id"],
                            "cross_employee": bool(m.get("cross_employee")),
                            "match_type": "document_hash",
                            "similarity_score": 1.0,
                            "vendor_similarity": 1.0,
                            "invoice_similarity": 0.0,
                            "precheck_skipped_ocr": True,
                            "differences": m.get("differences") or [],
                        },
                    }
                )

            with runtime.session_factory() as db:
                claim = db.get(Claim, claim_uuid)
                assert claim is not None
                for old in db.scalars(select(AgentFinding).where(AgentFinding.claim_id == claim.id)).all():
                    db.delete(old)
                for old_d in db.scalars(
                    select(DuplicateMatch).where(DuplicateMatch.claim_id == claim.id)
                ).all():
                    db.delete(old_d)
                db.flush()

                for item in precheck_findings:
                    so = item["structured_output"]
                    db.add(
                        AgentFinding(
                            claim_id=claim.id,
                            agent_type=AgentType.DUPLICATE,
                            severity=FindingSeverity.CRITICAL,
                            rule_code=item["rule_code"],
                            source_field_key=item["source_field_key"],
                            title=item["title"],
                            explanation=item["explanation"],
                            citations=[],
                            structured_output=so,
                        )
                    )
                    db.add(
                        DuplicateMatch(
                            claim_id=claim.id,
                            matched_claim_id=UUID(str(so["matched_claim_id"])),
                            match_type="document_hash",
                            similarity_score=1.0,
                            differences_json=so.get("differences") or [],
                            explanation=item["explanation"],
                        )
                    )

                claim.status = ClaimStatus.ESCALATED
                claim.risk_level = RiskLevel.CRITICAL
                claim.ai_summary = summary_text
                claim.ai_confidence = 1.0
                claim.recommended_action = "escalate"
                claim.verdict = "escalated"
                claim.matched_rule_id = matched_rule_id

                AuditService.record_event(
                    db,
                    event_type="claim.routed_to_review",
                    actor_type=ActorType.AGENT,
                    claim_id=claim.id,
                    payload={
                        "status": ClaimStatus.ESCALATED.value,
                        "risk_level": RiskLevel.CRITICAL.value,
                        "matched_rule_id": matched_rule_id,
                        "precheck_skipped_ocr": True,
                        "findings_count": len(precheck_findings),
                    },
                )
                db.commit()

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="precheck",
                tool="precheck_short_circuit",
                started_at=started_at,
                duration_ms=elapsed_ms,
                model="deterministic-precheck",
                output_data={"status": ClaimStatus.ESCALATED.value, "skipped_ocr": True},
            )
            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="done",
                agents={"validation": "done", "duplicate": "done", "policy_rag": "done"},
                max_retries=max(1, runtime.settings.max_job_retries),
                claim_status=ClaimStatus.ESCALATED,
                message=f"Pre-OCR duplicate match escalated ({matched_rule_id}).",
            )
            return {
                "passed_quality_gate": True,
                "confidence_score": 1.0,
                "findings": precheck_findings,
                "final_status": ClaimStatus.ESCALATED.value,
                "risk_level": RiskLevel.CRITICAL.value,
                "trace": [{"node": "precheck_short_circuit", "duration_ms": elapsed_ms, "skipped_ocr": True}],
            }

        def ocr_extract(state: ClaimWorkflowState, config: RunnableConfig) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            doc_cache: dict[str, bytes] = config.get("configurable", {}).get("doc_cache", {})
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            results: list[dict[str, Any]] = []
            ocr_token_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            ocr_cost_inr = Decimal("0.0000")
            ocr_used_fallback = False
            ocr_model: str | None = None

            with runtime.session_factory() as db:
                for doc in state.get("documents", []):
                    raw_bytes = doc_cache.get(doc["id"])
                    if raw_bytes is None:
                        raw_bytes = runtime.storage.get_object(doc["storage_key"])
                    extracted = runtime.ocr.extract_document(
                        filename=doc["filename"],
                        content_type=doc["content_type"],
                        data=raw_bytes,
                    )
                    doc_status = getattr(extracted, "document_status", "original") or "original"
                    doc_evidence = getattr(extracted, "document_status_evidence", None)
                    doc_row = db.get(ClaimDocument, UUID(doc["id"]))
                    if doc_row is not None:
                        doc_row.document_status = doc_status
                        doc_row.document_status_evidence = doc_evidence

                    t_usage = getattr(extracted, "token_usage", {}) or {}
                    for k in ocr_token_usage:
                        ocr_token_usage[k] += int(t_usage.get(k, 0))
                    ocr_cost_inr += Decimal(str(getattr(extracted, "cost_inr", 0.0)))
                    ocr_used_fallback = ocr_used_fallback or bool(getattr(extracted, "used_fallback", False))
                    ext_model = getattr(extracted, "model_used", None)
                    if ext_model:
                        ocr_model = ext_model

                    results.append(
                        {
                            "document_id": doc["id"],
                            "filename": doc["filename"],
                            "raw_text": extracted.raw_text,
                            "confidence": extracted.confidence,
                            "extracted_fields": extracted.extracted_fields,
                            "engine": extracted.engine,
                            "warnings": extracted.warnings,
                            "document_status": doc_status,
                            "document_status_evidence": doc_evidence,
                            "discount": str(getattr(extracted, "discount", Decimal("0.00"))),
                            "round_off": str(getattr(extracted, "round_off", Decimal("0.00"))),
                            "gst_breakup": dict(getattr(extracted, "gst_breakup", {}) or {}),
                            "line_items": list(getattr(extracted, "line_items", []) or []),
                        }
                    )
                db.commit()

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="ocr",
                tool="ocr_extract",
                started_at=started_at,
                duration_ms=elapsed_ms,
                tokens_in=ocr_token_usage["prompt_tokens"],
                tokens_out=ocr_token_usage["completion_tokens"],
                cost_inr=ocr_cost_inr.quantize(Decimal("0.0001")),
                model=ocr_model,
                used_fallback=ocr_used_fallback,
                input_data={"documents": [d["filename"] for d in state.get("documents", [])]},
                output_data={"extracted_docs": len(results)},
            )
            return {
                "ocr_results": results,
                "token_usage_entries": [ocr_token_usage],
                "trace": [{"node": "ocr_extract", "duration_ms": elapsed_ms, "extracted_docs": len(results)}],
            }

        def normalize_and_check_confidence(state: ClaimWorkflowState) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            ocr_results = state.get("ocr_results", [])

            merged_ocr_fields: dict[str, Any] = {}
            merged_gst_breakup: dict[str, str] = {}
            merged_ocr_line_items: list[dict[str, Any]] = []
            total_discount = Decimal("0.00")
            total_round_off = Decimal("0.00")
            for res in ocr_results:
                for key, val in (res.get("extracted_fields") or {}).items():
                    if val is not None and key not in merged_ocr_fields:
                        merged_ocr_fields[key] = val
                for tax_k, tax_v in (res.get("gst_breakup") or {}).items():
                    if tax_k not in merged_gst_breakup and tax_v is not None:
                        merged_gst_breakup[tax_k] = str(tax_v)
                if not merged_ocr_line_items and res.get("line_items"):
                    merged_ocr_line_items = list(res["line_items"])
                disc_dec = _to_decimal(res.get("discount"))
                if disc_dec is not None:
                    total_discount += disc_dec
                ro_dec = _to_decimal(res.get("round_off"))
                if ro_dec is not None:
                    total_round_off += ro_dec

            with runtime.session_factory() as db:
                claim = db.scalar(
                    select(Claim)
                    .where(Claim.id == claim_uuid)
                    .options(
                        selectinload(Claim.line_items),
                        selectinload(Claim.documents),
                    )
                )
                assert claim is not None

                if not claim.vendor_name and merged_ocr_fields.get("vendor_name"):
                    claim.vendor_name = str(merged_ocr_fields["vendor_name"]).strip()
                if not claim.vendor_gstin and merged_ocr_fields.get("vendor_gstin"):
                    claim.vendor_gstin = str(merged_ocr_fields["vendor_gstin"]).strip()[:15]
                if not claim.buyer_gstin and merged_ocr_fields.get("buyer_gstin"):
                    claim.buyer_gstin = str(merged_ocr_fields["buyer_gstin"]).strip()[:15]
                if (
                    claim.total_amount == Decimal("0.00")
                    and merged_ocr_fields.get("currency")
                    and len(str(merged_ocr_fields["currency"]).strip()) == 3
                ):
                    claim.currency = str(merged_ocr_fields["currency"]).strip().upper()
                if not claim.invoice_number and merged_ocr_fields.get("invoice_number"):
                    claim.invoice_number = str(merged_ocr_fields["invoice_number"]).strip()
                if claim.invoice_date is None and merged_ocr_fields.get("invoice_date"):
                    parsed_dt = _to_date(merged_ocr_fields["invoice_date"])
                    if parsed_dt is not None:
                        claim.invoice_date = parsed_dt
                if claim.subtotal == Decimal("0.00") and merged_ocr_fields.get("subtotal"):
                    parsed_sub = _to_decimal(merged_ocr_fields["subtotal"])
                    if parsed_sub is not None:
                        claim.subtotal = parsed_sub
                if claim.tax_amount == Decimal("0.00") and merged_ocr_fields.get("tax_amount"):
                    parsed_tax = _to_decimal(merged_ocr_fields["tax_amount"])
                    if parsed_tax is not None:
                        claim.tax_amount = parsed_tax
                if claim.total_amount == Decimal("0.00") and merged_ocr_fields.get("total_amount"):
                    parsed_tot = _to_decimal(merged_ocr_fields["total_amount"])
                    if parsed_tot is not None:
                        claim.total_amount = parsed_tot
                if not claim.line_items and merged_ocr_line_items:
                    for item in merged_ocr_line_items:
                        qty = _to_decimal(item.get("quantity")) or Decimal("1.00")
                        if qty <= Decimal("0"):
                            qty = Decimal("1.00")
                        unit_p = _to_decimal(item.get("unit_price")) or Decimal("0.00")
                        amt = _to_decimal(item.get("amount")) or Decimal("0.00")
                        desc = str(item.get("description") or "").strip()[:300]
                        if desc and unit_p >= Decimal("0") and amt >= Decimal("0"):
                            claim.line_items.append(
                                ClaimLineItem(
                                    description=desc,
                                    quantity=qty,
                                    unit_price=unit_p,
                                    amount=amt,
                                    category=item.get("category"),
                                )
                            )
                    db.flush()

                claim.fingerprint = compute_claim_fingerprint(
                    vendor_name=claim.vendor_name,
                    total_amount=claim.total_amount,
                    invoice_date=claim.invoice_date,
                    invoice_number=claim.invoice_number,
                )

                updated_ctx = _serialize_claim(claim)
                updated_ctx["discount"] = f"{total_discount:.2f}"
                updated_ctx["round_off"] = f"{total_round_off:.2f}"
                updated_ctx["gst_breakup"] = merged_gst_breakup

                missing_fields: list[str] = []
                if not (claim.vendor_name and claim.vendor_name.strip()):
                    missing_fields.append("vendor_name")
                if claim.invoice_date is None:
                    missing_fields.append("invoice_date")
                if claim.total_amount is None or claim.total_amount <= Decimal("0.00"):
                    missing_fields.append("total_amount")
                if not (claim.category and claim.category.strip()):
                    missing_fields.append("category")
                if not (claim.currency and len(claim.currency.strip()) == 3):
                    missing_fields.append("currency")

                has_manual_correction = (
                    db.scalar(
                        select(ReviewDecision.id).where(
                            ReviewDecision.claim_id == claim.id,
                            ReviewDecision.action == ReviewAction.MANUAL_CORRECTION,
                        )
                    )
                    is not None
                )

                if ocr_results:
                    avg_conf = sum(float(r["confidence"]) for r in ocr_results) / len(ocr_results)
                    unreadable = any(
                        float(r["confidence"]) < runtime.settings.min_ocr_confidence for r in ocr_results
                    )
                else:
                    avg_conf = 0.85 if not missing_fields else 0.35
                    unreadable = False

                if has_manual_correction and len(missing_fields) == 0:
                    unreadable = False
                    avg_conf = max(avg_conf, 0.9)

                passed_gate = (len(missing_fields) == 0) and (not unreadable)
                primary_doc_id = UUID(ocr_results[0]["document_id"]) if ocr_results else None
                _upsert_extracted_fields(
                    db,
                    claim=claim,
                    document_id=primary_doc_id,
                    avg_conf=avg_conf,
                    missing_set=set(missing_fields),
                    ocr_fields=merged_ocr_fields,
                )

                if ocr_results:
                    for res in ocr_results:
                        db.add(
                            ExtractedData(
                                claim_id=claim.id,
                                document_id=UUID(res["document_id"]),
                                raw_text=res.get("raw_text") or "",
                                normalized_payload=updated_ctx,
                                confidence_score=round(float(res["confidence"]), 4),
                                missing_fields=missing_fields,
                                passed_quality_gate=passed_gate,
                            )
                        )
                else:
                    db.add(
                        ExtractedData(
                            claim_id=claim.id,
                            document_id=None,
                            raw_text=None,
                            normalized_payload=updated_ctx,
                            confidence_score=round(avg_conf, 4),
                            missing_fields=missing_fields,
                            passed_quality_gate=passed_gate,
                        )
                    )
                db.commit()

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="quality_gate",
                tool="normalize_and_check_confidence",
                started_at=started_at,
                duration_ms=elapsed_ms,
                input_data={"ocr_docs": len(ocr_results)},
                output_data={
                    "passed_quality_gate": passed_gate,
                    "confidence_score": round(avg_conf, 4),
                    "missing_fields": missing_fields,
                },
            )
            return {
                "claim_ctx": updated_ctx,
                "passed_quality_gate": passed_gate,
                "missing_fields": missing_fields,
                "confidence_score": round(avg_conf, 4),
                "trace": [
                    {
                        "node": "normalize_and_check_confidence",
                        "duration_ms": elapsed_ms,
                        "passed_quality_gate": passed_gate,
                        "confidence_score": round(avg_conf, 4),
                        "missing_fields": missing_fields,
                    }
                ],
            }

        def quality_gate_router(state: ClaimWorkflowState) -> str:
            return "start_parallel_analysis" if state["passed_quality_gate"] else "route_manual_correction"

        def route_manual_correction(state: ClaimWorkflowState) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            with runtime.session_factory() as db:
                claim = db.get(Claim, claim_uuid)
                assert claim is not None
                claim.status = ClaimStatus.NEEDS_MANUAL_CORRECTION
                claim.risk_level = RiskLevel.MEDIUM
                claim.verdict = "Needs manual correction"
                claim.recommended_action = "request_clarification"

                AuditService.record_event(
                    db,
                    event_type="claim.quality_gate_failed",
                    actor_type=ActorType.AGENT,
                    claim_id=claim.id,
                    payload={
                        "missing_fields": state["missing_fields"],
                        "confidence_score": state["confidence_score"],
                    },
                )
                NotificationService.notify_claim_status_change(
                    db,
                    claim=claim,
                    event_type="claim.needs_manual_correction",
                    message=(
                        f"Claim {claim.claim_number} requires manual correction or missing "
                        f"information ({', '.join(state['missing_fields']) or 'unreadable document'})."
                    ),
                )
                db.commit()

            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="quality_gate",
                agents=self._live_agent_states.get(
                    thread_id, {"validation": "pending", "duplicate": "pending", "policy_rag": "pending"}
                ),
                max_retries=max(1, runtime.settings.max_job_retries),
                claim_status=ClaimStatus.NEEDS_MANUAL_CORRECTION,
                message="Quality gate paused workflow; waiting for manual field correction.",
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="quality_gate",
                tool="route_manual_correction",
                started_at=started_at,
                duration_ms=elapsed_ms,
                output_data={"status": ClaimStatus.NEEDS_MANUAL_CORRECTION.value},
            )
            return {
                "final_status": ClaimStatus.NEEDS_MANUAL_CORRECTION.value,
                "risk_level": RiskLevel.MEDIUM.value,
                "trace": [{"node": "route_manual_correction", "duration_ms": elapsed_ms}],
            }

        def wait_for_correction(state: ClaimWorkflowState) -> dict[str, Any]:
            resume_payload = interrupt(
                {
                    "reason": "quality_gate_failed",
                    "claim_id": state["claim_id"],
                    "missing_fields": state["missing_fields"],
                }
            )
            claim_uuid = UUID(state["claim_id"])
            with runtime.session_factory() as db:
                claim = db.get(Claim, claim_uuid)
                if claim is not None:
                    claim.status = ClaimStatus.PROCESSING
                    db.commit()
            return {
                "final_status": ClaimStatus.PROCESSING.value,
                "trace": [
                    {"node": "wait_for_correction", "duration_ms": 0.0, "resume": bool(resume_payload)}
                ],
            }

        def start_parallel_analysis(state: ClaimWorkflowState) -> dict[str, Any]:
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            agents = {
                "validation": "running",
                "duplicate": "running",
                "policy_rag": "running",
            }
            with self._agent_status_lock:
                self._live_agent_states[thread_id] = dict(agents)
            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="checking",
                agents=agents,
                max_retries=max(1, runtime.settings.max_job_retries),
                message="Running validation, duplicate detection, and policy RAG checks in parallel.",
            )
            return {"trace": [{"node": "start_parallel_analysis", "duration_ms": 0.0}]}

        def _execute_parallel_agent(
            *,
            state: ClaimWorkflowState,
            agent_type: AgentType,
            tool_name: str,
            runner: Callable[[], tuple[list[dict[str, Any]], dict[str, int]]],
            telemetry_ref: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            agent_key = agent_type.value
            max_attempts = 1 + runtime.settings.worker_step_retries
            retries = 0
            last_exc: Exception | None = None
            injected_fault = False

            for attempt in range(1, max_attempts + 1):
                try:
                    fault_active, fault_mode = ChaosService.check_agent_fault(
                        runtime.queue,
                        runtime.settings,
                        agent=agent_key,
                        attempt=attempt,
                    )
                    if fault_active:
                        injected_fault = True
                        if fault_mode in {"transient", "timeout"}:
                            raise TransientProcessingError(
                                f"[CHAOS:{fault_mode}] Simulated {fault_mode} failure in {agent_key} "
                                f"agent (attempt {attempt}/{max_attempts})."
                            )
                        raise RuntimeError(
                            f"[CHAOS:{fault_mode}] Simulated upstream failure in {agent_key} agent."
                        )

                    findings, token_usage = runner()
                    t_meta = telemetry_ref or {}
                    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
                    agents = self._update_live_agent(thread_id, agent_key, "done")
                    emit_workflow_event(
                        runtime.session_factory,
                        claim_id=claim_uuid,
                        stage="checking",
                        agents=agents,
                        retry_count=retries,
                        max_retries=max(1, max_attempts - 1),
                        message=f"Completed {agent_key} agent ({len(findings)} finding(s)).",
                    )
                    default_model = (
                        runtime.settings.llm_model
                        if agent_type == AgentType.POLICY_RAG and runtime.settings.llm_provider != "fallback"
                        else "deterministic"
                    )
                    model_name = str(t_meta.get("model_used") or default_model)
                    prompt_ver = (
                        str(t_meta["prompt_version"]) if t_meta.get("prompt_version") is not None else None
                    )
                    step_cost = Decimal(str(t_meta.get("cost_inr", 0.0))).quantize(Decimal("0.0001"))
                    step_used_fallback = bool(t_meta.get("used_fallback", False))
                    llm_retries = int(t_meta.get("retries", 0))
                    record_agent_run(
                        runtime.session_factory,
                        claim_id=claim_uuid,
                        thread_id=thread_id,
                        agent=agent_key,
                        tool=tool_name,
                        started_at=started_at,
                        duration_ms=elapsed_ms,
                        tokens_in=int(token_usage.get("prompt_tokens", 0)),
                        tokens_out=int(token_usage.get("completion_tokens", 0)),
                        cost_inr=step_cost,
                        retries=retries + llm_retries,
                        model=model_name,
                        prompt_version=prompt_ver,
                        used_fallback=step_used_fallback,
                        injected_failure=injected_fault,
                        parallel_group="parallel_checks",
                        input_data={
                            "claim_number": state.get("claim_number"),
                            "category": state["claim_ctx"].get("category"),
                        },
                        output_data={"findings": len(findings)},
                    )
                    outcome = AgentOutcome(
                        agent=agent_type,
                        succeeded=True,
                        findings=findings,
                        token_usage=token_usage,
                        duration_ms=elapsed_ms,
                        retries=retries + llm_retries,
                        model=model_name,
                        used_fallback=step_used_fallback,
                    )
                    return {
                        "agent_outcomes": {agent_key: outcome.model_dump(mode="json")},
                        "trace": [
                            {
                                "node": f"{agent_key}_agent",
                                "duration_ms": elapsed_ms,
                                "findings": len(findings),
                            }
                        ],
                    }
                except TransientProcessingError as exc:
                    last_exc = exc
                    if attempt < max_attempts:
                        retries += 1
                        agents = self._update_live_agent(thread_id, agent_key, "retrying")
                        emit_workflow_event(
                            runtime.session_factory,
                            claim_id=claim_uuid,
                            stage="checking",
                            agents=agents,
                            retry_count=retries,
                            max_retries=max(1, max_attempts - 1),
                            message=f"Retrying {agent_key} agent (attempt {attempt + 1}/{max_attempts}).",
                            error=str(exc),
                        )
                        continue
                    break
                except Exception as exc:
                    last_exc = exc
                    break

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            error_msg = str(last_exc) if last_exc is not None else "Unknown agent failure"
            agents = self._update_live_agent(thread_id, agent_key, "failed")
            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="checking",
                agents=agents,
                retry_count=retries,
                max_retries=max(1, max_attempts - 1),
                message=f"Agent {agent_key} failed; routing to degraded human review.",
                error=error_msg,
            )
            failure = AgentFailure(
                agent=agent_type,
                error_type=type(last_exc).__name__ if last_exc is not None else "AgentError",
                message=error_msg,
                retryable=isinstance(last_exc, TransientProcessingError),
            )
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent=agent_key,
                tool=tool_name,
                started_at=started_at,
                duration_ms=elapsed_ms,
                retries=retries,
                error=error_msg,
                used_fallback=True,
                injected_failure=injected_fault,
                parallel_group="parallel_checks",
                input_data={"claim_number": state.get("claim_number")},
                output_data={"failed": True},
            )
            outcome = AgentOutcome(
                agent=agent_type,
                succeeded=False,
                failure=failure,
                duration_ms=elapsed_ms,
                retries=retries,
                used_fallback=True,
            )
            return {
                "agent_outcomes": {agent_key: outcome.model_dump(mode="json")},
                "trace": [
                    {
                        "node": f"{agent_key}_agent",
                        "duration_ms": elapsed_ms,
                        "findings": 0,
                        "error": error_msg,
                    }
                ],
            }

        def validation_agent(state: ClaimWorkflowState) -> dict[str, Any]:
            def _run() -> tuple[list[dict[str, Any]], dict[str, int]]:
                with runtime.session_factory() as db:
                    kwargs: dict[str, Any] = {
                        "claim_ctx": state["claim_ctx"],
                        "documents_count": len(state.get("documents", [])),
                    }
                    if "settings" in inspect.signature(run_validation_agent).parameters:
                        kwargs["settings"] = runtime.settings
                    res = run_validation_agent(db, **kwargs)
                return res, {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

            return _execute_parallel_agent(
                state=state,
                agent_type=AgentType.VALIDATION,
                tool_name="validate_claim_and_rules",
                runner=_run,
            )

        def duplicate_agent(state: ClaimWorkflowState) -> dict[str, Any]:
            def _run() -> tuple[list[dict[str, Any]], dict[str, int]]:
                with runtime.session_factory() as db:
                    kwargs: dict[str, Any] = {"claim_ctx": state["claim_ctx"]}
                    if "settings" in inspect.signature(run_duplicate_agent).parameters:
                        kwargs["settings"] = runtime.settings
                    res = run_duplicate_agent(db, **kwargs)
                return res, {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

            return _execute_parallel_agent(
                state=state,
                agent_type=AgentType.DUPLICATE,
                tool_name="search_fingerprints",
                runner=_run,
            )

        def policy_rag_agent(state: ClaimWorkflowState) -> dict[str, Any]:
            rag_telemetry: dict[str, Any] = {}

            def _run() -> tuple[list[dict[str, Any]], dict[str, int]]:
                with runtime.session_factory() as db:
                    sig_params = inspect.signature(run_policy_rag_agent).parameters
                    kwargs: dict[str, Any] = {
                        "claim_ctx": state["claim_ctx"],
                        "embedder": runtime.embedder,
                        "vector_store": runtime.vector_store,
                        "llm": runtime.llm,
                    }
                    if "settings" in sig_params:
                        kwargs["settings"] = runtime.settings
                    if "telemetry_out" in sig_params:
                        kwargs["telemetry_out"] = rag_telemetry
                    return run_policy_rag_agent(db, **kwargs)

            return _execute_parallel_agent(
                state=state,
                agent_type=AgentType.POLICY_RAG,
                tool_name="retrieve_policy",
                runner=_run,
                telemetry_ref=rag_telemetry,
            )

        def parallel_barrier(state: ClaimWorkflowState) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            raw_outcomes = state.get("agent_outcomes") or {}

            collected_findings: list[dict[str, Any]] = []
            collected_tokens: list[dict[str, int]] = []
            collected_failures: list[dict[str, Any]] = []
            final_agent_states: dict[str, str] = {}

            for branch_agent in (AgentType.VALIDATION, AgentType.DUPLICATE, AgentType.POLICY_RAG):
                key = branch_agent.value
                raw = raw_outcomes.get(key)
                if raw is None:
                    missing_fail = AgentFailure(
                        agent=branch_agent,
                        error_type="MissingBranchOutcome",
                        message=f"Parallel branch '{key}' did not report an outcome.",
                        retryable=False,
                    )
                    collected_failures.append(missing_fail.model_dump(mode="json"))
                    final_agent_states[key] = "failed"
                    continue
                outcome = AgentOutcome.model_validate(raw)
                collected_findings.extend(outcome.findings)
                collected_tokens.append(outcome.token_usage)
                if not outcome.succeeded and outcome.failure is not None:
                    collected_failures.append(outcome.failure.model_dump(mode="json"))
                    final_agent_states[key] = "failed"
                else:
                    final_agent_states[key] = "done"

            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="deciding",
                agents=final_agent_states,
                max_retries=max(1, runtime.settings.max_job_retries),
                message="All parallel agent checks collected; synthesizing deterministic route.",
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="workflow",
                tool="parallel_barrier",
                started_at=started_at,
                duration_ms=elapsed_ms,
                input_data={"branches": sorted(raw_outcomes.keys())},
                output_data={
                    "findings_collected": len(collected_findings),
                    "failures": len(collected_failures),
                },
            )
            return {
                "findings": collected_findings,
                "token_usage_entries": collected_tokens,
                "agent_failures": collected_failures,
                "trace": [
                    {
                        "node": "parallel_barrier",
                        "duration_ms": elapsed_ms,
                        "findings": len(collected_findings),
                        "failures": len(collected_failures),
                    }
                ],
            }

        def audit_synthesis(state: ClaimWorkflowState) -> dict[str, Any]:
            started_at = utcnow()
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            thread_id = state["thread_id"]
            branch_findings = list(state.get("findings") or [])
            failures = [AgentFailure.model_validate(f) for f in (state.get("agent_failures") or [])]

            llm_used_fallback = runtime.settings.llm_provider == "fallback"
            syn_injected = False
            syn_chaos_error: str | None = None
            syn_chaos_retries = 0

            fault_active, fault_mode = ChaosService.check_agent_fault(
                runtime.queue,
                runtime.settings,
                agent="synthesis",
                attempt=1,
            )
            if fault_active:
                syn_injected = True
                llm_used_fallback = True
                syn_chaos_error = (
                    f"[CHAOS:{fault_mode}] Simulated {fault_mode} fault in synthesis agent; "
                    "deterministic router fallback applied."
                )
                if fault_mode in {"transient", "timeout"}:
                    syn_chaos_retries = 1
                    emit_workflow_event(
                        runtime.session_factory,
                        claim_id=claim_uuid,
                        stage="deciding",
                        agents={
                            "validation": "done",
                            "duplicate": "done",
                            "policy_rag": "done",
                        },
                        retry_count=1,
                        max_retries=max(1, runtime.settings.max_job_retries),
                        message=syn_chaos_error,
                        error=syn_chaos_error,
                    )
                synthesis = AuditSynthesisOutput(
                    recommended_status=ClaimStatus.NEEDS_INFORMATION,
                    risk_level=RiskLevel.MEDIUM,
                    summary=syn_chaos_error,
                    has_rule_conflict=False,
                    citations=[],
                )
            else:
                try:
                    synthesis, _ = run_synthesis_agent(
                        claim_ctx=state["claim_ctx"],
                        findings=branch_findings,
                        llm=runtime.llm,
                    )
                except Exception:
                    llm_used_fallback = True
                    synthesis = AuditSynthesisOutput(
                        recommended_status=ClaimStatus.NEEDS_INFORMATION,
                        risk_level=RiskLevel.MEDIUM,
                        summary="Synthesis LLM unavailable; deterministic router applied.",
                        has_rule_conflict=False,
                        citations=[],
                    )

            deterministic_rule_conflict = any(
                f.get("rule_code") in {"RULE_CONFLICT", "POLICY_RULE_CONFLICT"} for f in branch_findings
            )
            claim_total = _to_decimal(state["claim_ctx"].get("total_amount")) or Decimal("0.00")
            route_decision = evaluate_routing_table(
                RoutingContext(
                    total_amount=claim_total,
                    currency=str(state["claim_ctx"].get("currency") or "USD"),
                    confidence_score=float(state.get("confidence_score") or 0.0),
                    min_ocr_confidence=runtime.settings.min_ocr_confidence,
                    escalation_amount_threshold=runtime.settings.escalation_amount_threshold,
                    findings=branch_findings,
                    agent_failures=failures,
                    has_rule_conflict=deterministic_rule_conflict,
                    llm_recommended_status=synthesis.recommended_status,
                )
            )

            degraded_findings: list[dict[str, Any]] = []
            for fail in failures:
                degraded_findings.append(
                    {
                        "agent_type": fail.agent.value,
                        "severity": FindingSeverity.WARNING.value,
                        "rule_code": "AGENT_EXECUTION_DEGRADED",
                        "title": f"Agent '{fail.agent.value}' degraded during execution",
                        "explanation": f"{fail.error_type}: {fail.message}",
                        "citations": [],
                        "structured_output": fail.model_dump(mode="json"),
                    }
                )

            has_conflict = synthesis.has_rule_conflict or (
                synthesis.recommended_status != route_decision.status
            )
            summary_text = synthesis.summary
            if route_decision.degraded or route_decision.matched_rule_id == "R4_HIGH_AMOUNT_APPROVAL_MATRIX":
                summary_text = f"{route_decision.reason} {summary_text}".strip()

            synthesis_severity = (
                FindingSeverity.CRITICAL
                if route_decision.status == ClaimStatus.ESCALATED
                else (
                    FindingSeverity.VIOLATION
                    if route_decision.status == ClaimStatus.NON_COMPLIANT
                    else (
                        FindingSeverity.WARNING
                        if route_decision.status == ClaimStatus.NEEDS_INFORMATION
                        else FindingSeverity.INFO
                    )
                )
            )
            synthesis_finding = {
                "agent_type": AgentType.SYNTHESIS.value,
                "severity": synthesis_severity.value,
                "rule_code": f"ROUTE_{route_decision.status.value.upper()}",
                "title": f"Audit synthesis routed claim to {route_decision.status.value}",
                "explanation": summary_text,
                "citations": [c.model_dump(mode="json") for c in synthesis.citations],
                "structured_output": {
                    "recommended_status": route_decision.status.value,
                    "risk_level": route_decision.risk_level.value,
                    "has_rule_conflict": has_conflict,
                    "matched_rule_id": route_decision.matched_rule_id,
                    "degraded": route_decision.degraded,
                },
            }

            all_findings = [*branch_findings, *degraded_findings, synthesis_finding]

            with runtime.session_factory() as db:
                claim = db.get(Claim, claim_uuid)
                assert claim is not None

                old_findings = list(
                    db.scalars(select(AgentFinding).where(AgentFinding.claim_id == claim.id)).all()
                )
                for old in old_findings:
                    db.delete(old)
                old_dups = list(
                    db.scalars(select(DuplicateMatch).where(DuplicateMatch.claim_id == claim.id)).all()
                )
                for old_d in old_dups:
                    db.delete(old_d)
                db.flush()

                seen_dup_pairs: set[UUID] = set()
                for item in all_findings:
                    db.add(
                        AgentFinding(
                            claim_id=claim.id,
                            agent_type=AgentType(item["agent_type"]),
                            severity=FindingSeverity(item["severity"]),
                            rule_code=item.get("rule_code"),
                            source_field_key=item.get("source_field_key"),
                            title=item["title"],
                            explanation=item["explanation"],
                            citations=item.get("citations") or [],
                            structured_output=item.get("structured_output") or {},
                        )
                    )
                    if item["agent_type"] == AgentType.DUPLICATE.value:
                        so = item.get("structured_output") or {}
                        matched_raw = so.get("matched_claim_id")
                        if matched_raw:
                            matched_uuid = UUID(str(matched_raw))
                            if matched_uuid not in seen_dup_pairs:
                                seen_dup_pairs.add(matched_uuid)
                                db.add(
                                    DuplicateMatch(
                                        claim_id=claim.id,
                                        matched_claim_id=matched_uuid,
                                        match_type=str(so.get("match_type") or "fuzzy"),
                                        similarity_score=float(so.get("similarity_score") or 0.0),
                                        differences_json=so.get("differences") or [],
                                        explanation=item["explanation"],
                                    )
                                )

                claim.status = route_decision.status
                claim.risk_level = route_decision.risk_level
                claim.ai_summary = summary_text
                claim.ai_confidence = float(state.get("confidence_score") or 0.0)
                claim.recommended_action = route_decision.recommended_action
                claim.verdict = route_decision.status.value.replace("_", " ")
                claim.matched_rule_id = route_decision.matched_rule_id

                AuditService.record_event(
                    db,
                    event_type="claim.routed_to_review",
                    actor_type=ActorType.AGENT,
                    claim_id=claim.id,
                    payload={
                        "status": route_decision.status.value,
                        "risk_level": route_decision.risk_level.value,
                        "matched_rule_id": route_decision.matched_rule_id,
                        "degraded": route_decision.degraded,
                        "has_rule_conflict": has_conflict,
                        "findings_count": len(all_findings),
                    },
                )
                db.commit()

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            toks = synthesis.token_usage or {}
            syn_cost = Decimal(str(getattr(synthesis, "cost_inr", 0.0))).quantize(Decimal("0.0001"))
            syn_model = str(
                getattr(synthesis, "model_used", None)
                or (runtime.settings.llm_model if not llm_used_fallback else "deterministic")
            )
            syn_prompt_ver = getattr(synthesis, "prompt_version", None)
            syn_used_fallback = bool(
                llm_used_fallback or getattr(synthesis, "used_fallback", False) or route_decision.degraded
            )
            syn_retries = max(syn_chaos_retries, int(getattr(synthesis, "retries", 0)))
            record_agent_run(
                runtime.session_factory,
                claim_id=claim_uuid,
                thread_id=thread_id,
                agent="synthesis",
                tool="deterministic_router",
                started_at=started_at,
                duration_ms=elapsed_ms,
                tokens_in=int(toks.get("prompt_tokens", 0)),
                tokens_out=int(toks.get("completion_tokens", 0)),
                cost_inr=syn_cost,
                retries=syn_retries,
                error=syn_chaos_error,
                used_fallback=syn_used_fallback,
                injected_failure=syn_injected,
                model=syn_model,
                prompt_version=syn_prompt_ver,
                input_data={"findings": len(branch_findings), "failures": len(failures)},
                output_data={
                    "status": route_decision.status.value,
                    "risk_level": route_decision.risk_level.value,
                    "rule_id": route_decision.matched_rule_id,
                },
            )
            final_agents = {
                fail_key: ("failed" if any(f.agent.value == fail_key for f in failures) else "done")
                for fail_key in ("validation", "duplicate", "policy_rag")
            }
            emit_workflow_event(
                runtime.session_factory,
                claim_id=claim_uuid,
                stage="done",
                agents=final_agents,
                max_retries=max(1, runtime.settings.max_job_retries),
                claim_status=route_decision.status,
                message=f"Claim routed to '{route_decision.status.value}' ({route_decision.matched_rule_id}).",
            )
            return {
                "findings": [*degraded_findings, synthesis_finding],
                "token_usage_entries": [synthesis.token_usage],
                "final_status": route_decision.status.value,
                "risk_level": route_decision.risk_level.value,
                "trace": [{"node": "audit_synthesis", "duration_ms": elapsed_ms}],
            }

        builder.add_node("retrieve_documents", retrieve_documents)
        builder.add_node("precheck_duplicate", precheck_duplicate)
        builder.add_node("precheck_short_circuit", precheck_short_circuit)
        builder.add_node("ocr_extract", ocr_extract)
        builder.add_node("normalize_and_check_confidence", normalize_and_check_confidence)
        builder.add_node("route_manual_correction", route_manual_correction)
        builder.add_node("wait_for_correction", wait_for_correction)
        builder.add_node("start_parallel_analysis", start_parallel_analysis)
        builder.add_node("validation_agent", validation_agent)
        builder.add_node("duplicate_agent", duplicate_agent)
        builder.add_node("policy_rag_agent", policy_rag_agent)
        builder.add_node("parallel_barrier", parallel_barrier)
        builder.add_node("audit_synthesis", audit_synthesis)

        builder.add_edge(START, "retrieve_documents")
        builder.add_edge("retrieve_documents", "precheck_duplicate")
        builder.add_conditional_edges(
            "precheck_duplicate",
            route_after_precheck,
            {
                "ocr_extract": "ocr_extract",
                "precheck_short_circuit": "precheck_short_circuit",
            },
        )
        builder.add_edge("precheck_short_circuit", END)
        builder.add_edge("ocr_extract", "normalize_and_check_confidence")
        builder.add_conditional_edges(
            "normalize_and_check_confidence",
            quality_gate_router,
            {
                "start_parallel_analysis": "start_parallel_analysis",
                "route_manual_correction": "route_manual_correction",
            },
        )
        builder.add_edge("route_manual_correction", "wait_for_correction")
        builder.add_edge("wait_for_correction", "normalize_and_check_confidence")

        # Parallel fan-out -> barrier fan-in -> synthesis -> END
        builder.add_edge("start_parallel_analysis", "validation_agent")
        builder.add_edge("start_parallel_analysis", "duplicate_agent")
        builder.add_edge("start_parallel_analysis", "policy_rag_agent")
        builder.add_edge("validation_agent", "parallel_barrier")
        builder.add_edge("duplicate_agent", "parallel_barrier")
        builder.add_edge("policy_rag_agent", "parallel_barrier")
        builder.add_edge("parallel_barrier", "audit_synthesis")
        builder.add_edge("audit_synthesis", END)

        return builder.compile(checkpointer=self.checkpointer)

    def _finalize_run_result(
        self,
        *,
        claim_id: UUID,
        thread_id: str,
        t0: float,
        final_state: dict[str, Any],
    ) -> ClaimProcessingResultOut:
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        WORKFLOW_DURATION_SECONDS.labels(status=str(final_state["final_status"])).observe(
            max(0.0, duration_ms) / 1000.0
        )
        token_usage = _aggregate_tokens(final_state.get("token_usage_entries", []))
        trace = final_state.get("trace", [])

        with self.runtime.session_factory() as db:
            AuditService.record_event(
                db,
                event_type="workflow.completed",
                actor_type=ActorType.WORKER,
                claim_id=claim_id,
                payload={
                    "checkpoint_thread_id": thread_id,
                    "duration_ms": duration_ms,
                    "token_usage": token_usage,
                    "status": final_state["final_status"],
                    "passed_quality_gate": final_state["passed_quality_gate"],
                    "trace": trace,
                },
            )
            db.commit()

        return ClaimProcessingResultOut(
            claim_id=claim_id,
            claim_number=final_state["claim_number"],
            status=ClaimStatus(final_state["final_status"]),
            risk_level=RiskLevel(final_state["risk_level"]) if final_state.get("risk_level") else None,
            passed_quality_gate=bool(final_state["passed_quality_gate"]),
            findings_count=len(final_state.get("findings", [])),
            duration_ms=duration_ms,
            token_usage=token_usage,
            checkpoint_thread_id=thread_id,
            trace=trace,
        )

    def run_claim(self, claim_id: UUID, *, thread_id: str | None = None) -> ClaimProcessingResultOut:
        """Execute (or resume if paused at quality gate) the LangGraph pipeline for a claim."""
        with self.runtime.session_factory() as db:
            existing_claim = db.get(Claim, claim_id)
            existing_thread = existing_claim.checkpoint_thread_id if existing_claim else None

        if thread_id is None and existing_thread and self.has_pending_interrupt(existing_thread):
            return self.resume_after_correction(claim_id, thread_id=existing_thread)

        t0 = time.perf_counter()
        resolved_thread_id = thread_id or f"claim-{claim_id}-{uuid.uuid4().hex[:8]}"
        doc_cache: dict[str, bytes] = {}

        initial_state: ClaimWorkflowState = {
            "claim_id": str(claim_id),
            "thread_id": resolved_thread_id,
            "claim_number": "",
            "claim_ctx": {},
            "documents": [],
            "all_docs_known": False,
            "precheck_matches": [],
            "ocr_results": [],
            "passed_quality_gate": False,
            "missing_fields": [],
            "confidence_score": 0.0,
            "final_status": "",
            "risk_level": None,
            "agent_outcomes": {},
            "agent_failures": [],
            "findings": [],
            "token_usage_entries": [],
            "trace": [],
        }

        final_state = self.graph.invoke(
            initial_state,
            config={
                "configurable": {
                    "thread_id": resolved_thread_id,
                    "doc_cache": doc_cache,
                }
            },
        )
        return self._finalize_run_result(
            claim_id=claim_id,
            thread_id=resolved_thread_id,
            t0=t0,
            final_state=final_state,
        )

    def resume_after_correction(
        self,
        claim_id: UUID,
        *,
        thread_id: str | None = None,
    ) -> ClaimProcessingResultOut:
        """Resume a paused workflow checkpoint from normalize_and_check_confidence (without re-running OCR)."""
        t0 = time.perf_counter()
        resolved_thread_id = thread_id
        if not resolved_thread_id:
            with self.runtime.session_factory() as db:
                claim = db.get(Claim, claim_id)
                if claim is None:
                    raise NotFoundError(f"Claim '{claim_id}' not found.")
                resolved_thread_id = claim.checkpoint_thread_id

        if resolved_thread_id and self.has_pending_interrupt(resolved_thread_id):
            doc_cache: dict[str, bytes] = {}
            final_state = self.graph.invoke(
                Command(resume={"resumed": True}),
                config={
                    "configurable": {
                        "thread_id": resolved_thread_id,
                        "doc_cache": doc_cache,
                    }
                },
            )
            return self._finalize_run_result(
                claim_id=claim_id,
                thread_id=resolved_thread_id,
                t0=t0,
                final_state=final_state,
            )

        return self.run_claim(claim_id)
