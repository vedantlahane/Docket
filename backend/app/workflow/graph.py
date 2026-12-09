"""LangGraph claim processing orchestrator with checkpoints, quality gate, and parallel agents."""

from __future__ import annotations

import operator
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, TypedDict
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import LLMProvider
from backend.app.adapters.ocr import OcrAdapter
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.agents.duplicate_agent import run_duplicate_agent
from backend.app.agents.policy_rag_agent import run_policy_rag_agent
from backend.app.agents.synthesis_agent import run_synthesis_agent
from backend.app.agents.validation_agent import run_validation_agent
from backend.app.core.config import Settings
from backend.app.core.exceptions import InvalidStateTransitionError, NotFoundError
from backend.app.db.models import AgentFinding, Claim, ExtractedData, ReviewDecision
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
from backend.app.services.claim_service import compute_claim_fingerprint
from backend.app.services.notification_service import NotificationService

TERMINAL_CLAIM_STATUSES = {ClaimStatus.APPROVED, ClaimStatus.REJECTED}


class ClaimWorkflowState(TypedDict):
    """State persisted across LangGraph super-steps and checkpoints."""

    claim_id: str
    claim_number: str
    claim_ctx: dict[str, Any]
    documents: list[dict[str, Any]]
    ocr_results: list[dict[str, Any]]
    passed_quality_gate: bool
    missing_fields: list[str]
    confidence_score: float
    final_status: str
    risk_level: str | None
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


def _serialize_claim(claim: Claim) -> dict[str, Any]:
    return {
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


class ClaimWorkflowOrchestrator:
    """Compiles and executes Docket's LangGraph claim audit pipeline."""

    def __init__(self, runtime: WorkflowRuntime) -> None:
        self.runtime = runtime
        self.checkpointer = MemorySaver()
        self.graph = self._build_graph()

    def _build_graph(self):
        runtime = self.runtime
        builder = StateGraph(ClaimWorkflowState)

        def retrieve_documents(state: ClaimWorkflowState, config: RunnableConfig) -> dict[str, Any]:
            t0 = time.perf_counter()
            doc_cache: dict[str, bytes] = config.get("configurable", {}).get("doc_cache", {})
            claim_uuid = UUID(state["claim_id"])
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
                AuditService.record_event(
                    db,
                    event_type="claim.processing_started",
                    actor_type=ActorType.WORKER,
                    claim_id=claim.id,
                    payload={"claim_number": claim.claim_number},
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
            return {
                "claim_number": claim_number,
                "claim_ctx": claim_ctx,
                "documents": docs_meta,
                "trace": [{"node": "retrieve_documents", "duration_ms": elapsed_ms, "docs": len(docs_meta)}],
            }

        def ocr_extract(state: ClaimWorkflowState, config: RunnableConfig) -> dict[str, Any]:
            t0 = time.perf_counter()
            doc_cache: dict[str, bytes] = config.get("configurable", {}).get("doc_cache", {})
            results: list[dict[str, Any]] = []
            for doc in state.get("documents", []):
                raw_bytes = doc_cache.get(doc["id"])
                if raw_bytes is None:
                    raw_bytes = runtime.storage.get_object(doc["storage_key"])
                extracted = runtime.ocr.extract_document(
                    filename=doc["filename"],
                    content_type=doc["content_type"],
                    data=raw_bytes,
                )
                results.append(
                    {
                        "document_id": doc["id"],
                        "filename": doc["filename"],
                        "raw_text": extracted.raw_text,
                        "confidence": extracted.confidence,
                        "extracted_fields": extracted.extracted_fields,
                        "engine": extracted.engine,
                        "warnings": extracted.warnings,
                    }
                )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "ocr_results": results,
                "trace": [{"node": "ocr_extract", "duration_ms": elapsed_ms, "extracted_docs": len(results)}],
            }

        def normalize_and_check_confidence(state: ClaimWorkflowState) -> dict[str, Any]:
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            claim_ctx = dict(state["claim_ctx"])
            ocr_results = state.get("ocr_results", [])

            merged_ocr_fields: dict[str, Any] = {}
            for res in ocr_results:
                for key, val in (res.get("extracted_fields") or {}).items():
                    if val is not None and key not in merged_ocr_fields:
                        merged_ocr_fields[key] = val

            with runtime.session_factory() as db:
                claim = db.scalar(
                    select(Claim)
                    .where(Claim.id == claim_uuid)
                    .options(selectinload(Claim.line_items))
                )
                assert claim is not None

                # Enrich missing claim fields using OCR output
                if not claim.vendor_name and merged_ocr_fields.get("vendor_name"):
                    claim.vendor_name = str(merged_ocr_fields["vendor_name"]).strip()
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

                claim.fingerprint = compute_claim_fingerprint(
                    vendor_name=claim.vendor_name,
                    total_amount=claim.total_amount,
                    invoice_date=claim.invoice_date,
                    invoice_number=claim.invoice_number,
                )

                updated_ctx = _serialize_claim(claim)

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
                        float(r["confidence"]) < runtime.settings.min_ocr_confidence
                        for r in ocr_results
                    )
                else:
                    avg_conf = 0.85 if not missing_fields else 0.35
                    unreadable = False

                if has_manual_correction and len(missing_fields) == 0:
                    # Human correction resolves prior unreadable OCR scans once required fields are present
                    unreadable = False

                passed_gate = (len(missing_fields) == 0) and (not unreadable)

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
            t0 = time.perf_counter()
            claim_uuid = UUID(state["claim_id"])
            with runtime.session_factory() as db:
                claim = db.get(Claim, claim_uuid)
                assert claim is not None
                claim.status = ClaimStatus.NEEDS_MANUAL_CORRECTION
                claim.risk_level = RiskLevel.MEDIUM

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

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "final_status": ClaimStatus.NEEDS_MANUAL_CORRECTION.value,
                "risk_level": RiskLevel.MEDIUM.value,
                "trace": [{"node": "route_manual_correction", "duration_ms": elapsed_ms}],
            }

        def start_parallel_analysis(state: ClaimWorkflowState) -> dict[str, Any]:
            del state
            return {"trace": [{"node": "start_parallel_analysis", "duration_ms": 0.0}]}

        def validation_agent(state: ClaimWorkflowState) -> dict[str, Any]:
            t0 = time.perf_counter()
            with runtime.session_factory() as db:
                findings = run_validation_agent(
                    db,
                    claim_ctx=state["claim_ctx"],
                    documents_count=len(state.get("documents", [])),
                )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "findings": findings,
                "trace": [{"node": "validation_agent", "duration_ms": elapsed_ms, "findings": len(findings)}],
            }

        def duplicate_agent(state: ClaimWorkflowState) -> dict[str, Any]:
            t0 = time.perf_counter()
            with runtime.session_factory() as db:
                findings = run_duplicate_agent(db, claim_ctx=state["claim_ctx"])
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "findings": findings,
                "trace": [{"node": "duplicate_agent", "duration_ms": elapsed_ms, "findings": len(findings)}],
            }

        def policy_rag_agent(state: ClaimWorkflowState) -> dict[str, Any]:
            t0 = time.perf_counter()
            with runtime.session_factory() as db:
                findings, token_usage = run_policy_rag_agent(
                    db,
                    claim_ctx=state["claim_ctx"],
                    embedder=runtime.embedder,
                    vector_store=runtime.vector_store,
                    llm=runtime.llm,
                )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "findings": findings,
                "token_usage_entries": [token_usage],
                "trace": [{"node": "policy_rag_agent", "duration_ms": elapsed_ms, "findings": len(findings)}],
            }

        def audit_synthesis(state: ClaimWorkflowState) -> dict[str, Any]:
            t0 = time.perf_counter()
            synthesis, synthesis_findings = run_synthesis_agent(
                claim_ctx=state["claim_ctx"],
                findings=state.get("findings", []),
                llm=runtime.llm,
            )
            all_findings = [*state.get("findings", []), *synthesis_findings]

            claim_uuid = UUID(state["claim_id"])
            with runtime.session_factory() as db:
                claim = db.get(Claim, claim_uuid)
                assert claim is not None

                # Replace prior agent findings cleanly on reprocessing
                old_findings = list(
                    db.scalars(select(AgentFinding).where(AgentFinding.claim_id == claim.id)).all()
                )
                for old in old_findings:
                    db.delete(old)
                db.flush()

                for item in all_findings:
                    db.add(
                        AgentFinding(
                            claim_id=claim.id,
                            agent_type=AgentType(item["agent_type"]),
                            severity=FindingSeverity(item["severity"]),
                            rule_code=item.get("rule_code"),
                            title=item["title"],
                            explanation=item["explanation"],
                            citations=item.get("citations") or [],
                            structured_output=item.get("structured_output") or {},
                        )
                    )

                claim.status = synthesis.recommended_status
                claim.risk_level = synthesis.risk_level

                AuditService.record_event(
                    db,
                    event_type="claim.routed_to_review",
                    actor_type=ActorType.AGENT,
                    claim_id=claim.id,
                    payload={
                        "status": synthesis.recommended_status.value,
                        "risk_level": synthesis.risk_level.value,
                        "has_rule_conflict": synthesis.has_rule_conflict,
                        "findings_count": len(all_findings),
                    },
                )
                db.commit()

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "findings": synthesis_findings,
                "token_usage_entries": [synthesis.token_usage],
                "final_status": synthesis.recommended_status.value,
                "risk_level": synthesis.risk_level.value,
                "trace": [{"node": "audit_synthesis", "duration_ms": elapsed_ms}],
            }

        builder.add_node("retrieve_documents", retrieve_documents)
        builder.add_node("ocr_extract", ocr_extract)
        builder.add_node("normalize_and_check_confidence", normalize_and_check_confidence)
        builder.add_node("route_manual_correction", route_manual_correction)
        builder.add_node("start_parallel_analysis", start_parallel_analysis)
        builder.add_node("validation_agent", validation_agent)
        builder.add_node("duplicate_agent", duplicate_agent)
        builder.add_node("policy_rag_agent", policy_rag_agent)
        builder.add_node("audit_synthesis", audit_synthesis)

        builder.add_edge(START, "retrieve_documents")
        builder.add_edge("retrieve_documents", "ocr_extract")
        builder.add_edge("ocr_extract", "normalize_and_check_confidence")
        builder.add_conditional_edges(
            "normalize_and_check_confidence",
            quality_gate_router,
            {
                "start_parallel_analysis": "start_parallel_analysis",
                "route_manual_correction": "route_manual_correction",
            },
        )
        builder.add_edge("route_manual_correction", END)

        # Parallel fan-out from start_parallel_analysis -> fan-in to audit_synthesis
        builder.add_edge("start_parallel_analysis", "validation_agent")
        builder.add_edge("start_parallel_analysis", "duplicate_agent")
        builder.add_edge("start_parallel_analysis", "policy_rag_agent")
        builder.add_edge("validation_agent", "audit_synthesis")
        builder.add_edge("duplicate_agent", "audit_synthesis")
        builder.add_edge("policy_rag_agent", "audit_synthesis")
        builder.add_edge("audit_synthesis", END)

        return builder.compile(checkpointer=self.checkpointer)

    def run_claim(self, claim_id: UUID, *, thread_id: str | None = None) -> ClaimProcessingResultOut:
        """Execute the LangGraph pipeline for a claim and record workflow metrics/trace."""
        t0 = time.perf_counter()
        resolved_thread_id = thread_id or f"claim-{claim_id}-{uuid.uuid4().hex[:8]}"
        doc_cache: dict[str, bytes] = {}

        initial_state: ClaimWorkflowState = {
            "claim_id": str(claim_id),
            "claim_number": "",
            "claim_ctx": {},
            "documents": [],
            "ocr_results": [],
            "passed_quality_gate": False,
            "missing_fields": [],
            "confidence_score": 0.0,
            "final_status": "",
            "risk_level": None,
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

        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        token_usage = _aggregate_tokens(final_state.get("token_usage_entries", []))
        trace = final_state.get("trace", [])

        with self.runtime.session_factory() as db:
            AuditService.record_event(
                db,
                event_type="workflow.completed",
                actor_type=ActorType.WORKER,
                claim_id=claim_id,
                payload={
                    "checkpoint_thread_id": resolved_thread_id,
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
            checkpoint_thread_id=resolved_thread_id,
            trace=trace,
        )
