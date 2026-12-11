"""Claim submission, retrieval, findings, workflow trace, SSE stream, and resume endpoints."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from typing import Any
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from sse_starlette.sse import EventSourceResponse

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.deps import (
    authenticate_bearer_token,
    get_app_settings,
    get_current_user,
    get_db,
    get_embedder,
    get_orchestrator,
    get_queue,
    get_session_factory,
    get_vector_store,
)
from backend.app.core.config import Settings
from backend.app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    DomainValidationError,
)
from backend.app.db.models import AgentFinding, Claim, User, WorkflowEvent
from backend.app.schemas.audit import AgentFindingOut
from backend.app.schemas.chat import (
    AskWhyIn,
    AskWhyResponseCamelOut,
    ChatHistoryCamelOut,
)
from backend.app.schemas.claim import ClaimCreateIn, ClaimDetailOut, ClaimListOut, ClaimSummaryOut
from backend.app.schemas.common import ClaimStatus, UserRole
from backend.app.schemas.review import ClarificationReplyIn, ManualCorrectionIn
from backend.app.schemas.workflow import ClaimProcessingResultOut
from backend.app.services.chat_service import ChatService
from backend.app.services.claim_service import ClaimService
from backend.app.services.review_service import ReviewService
from backend.app.workflow.graph import ClaimWorkflowOrchestrator
from backend.app.workflow.models import (
    AgentStage,
    ClaimDetailCamelOut,
    ClaimResumeIn,
    ClaimTraceCamelOut,
    ProcessingAgentsStatusOut,
    ProcessingStatusEventOut,
    build_claim_detail_camel,
)
from backend.app.workflow.telemetry import get_claim_trace

router = APIRouter(prefix="/claims", tags=["Claims"])


@router.post("", response_model=ClaimDetailOut, status_code=status.HTTP_201_CREATED)
def submit_claim(
    payload: ClaimCreateIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> Claim:
    """Submit a new expense claim idempotently and dispatch processing."""
    claim, created = ClaimService.create_claim(
        db,
        submitter=current_user,
        payload=payload,
        idempotency_key=idempotency_key,
        queue=queue,
        settings=settings,
    )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return claim


@router.get("", response_model=ClaimListOut)
def list_claims(
    status_filter: ClaimStatus | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    cursor: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimListOut:
    """List claims scoped by RBAC (submitters see own claims; reviewers/admins see all)."""
    items, total, next_cursor = ClaimService.list_claims_for_actor(
        db,
        actor=current_user,
        status=status_filter,
        category=category,
        limit=limit,
        offset=offset,
        cursor=cursor,
    )
    return ClaimListOut(
        items=[ClaimSummaryOut.model_validate(c) for c in items],
        total=total,
        limit=limit,
        offset=offset,
        next_cursor=next_cursor,
    )


@router.get("/{claim_id}", response_model=ClaimDetailOut)
def get_claim(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Claim:
    """Fetch full claim detail including line items, documents, and OCR extractions."""
    return ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)


@router.get("/{claim_id}/findings", response_model=list[AgentFindingOut])
def get_claim_findings(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[AgentFinding]:
    """Retrieve structured audit agent findings for a claim."""
    ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    stmt = (
        select(AgentFinding).where(AgentFinding.claim_id == claim_id).order_by(AgentFinding.created_at.asc())
    )
    return list(db.scalars(stmt).all())


@router.get("/{claim_id}/trace", response_model=ClaimTraceCamelOut)
def get_claim_workflow_trace(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimTraceCamelOut:
    """Return structured per-step execution trace (redacted raw previews restricted to Reviewer/Admin)."""
    claim = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    include_previews = current_user.role in {UserRole.REVIEWER, UserRole.ADMIN}
    return get_claim_trace(db, claim=claim, include_previews=include_previews)


@router.get("/{claim_id}/stream")
async def stream_claim_events(
    claim_id: UUID,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    after_seq: int | None = Query(default=None, ge=0),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    settings: Settings = Depends(get_app_settings),
) -> EventSourceResponse:
    """Stream ordered workflow SSE events from DB in short polling sessions with Last-Event-ID replay."""
    auth_header = (request.headers.get("Authorization") or "").strip()
    if not auth_header.lower().startswith("bearer "):
        raise AuthenticationError("Missing or invalid Bearer authorization header.")
    token = auth_header[7:].strip()

    initial_seq = 0
    if last_event_id is not None and last_event_id.strip():
        try:
            parsed_seq = int(last_event_id.strip())
        except ValueError as exc:
            raise DomainValidationError("Invalid Last-Event-ID header.") from exc
        if parsed_seq < 0:
            raise DomainValidationError("Invalid Last-Event-ID header.")
        initial_seq = parsed_seq
    elif after_seq is not None:
        initial_seq = after_seq

    with session_factory() as db:
        actor = authenticate_bearer_token(db, token=token, settings=settings)
        ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=actor)

    def _poll_events(after: int) -> tuple[list[tuple[int, dict[str, Any]]], ClaimStatus | None]:
        with session_factory() as poll_db:
            rows = list(
                poll_db.scalars(
                    select(WorkflowEvent)
                    .where(WorkflowEvent.claim_id == claim_id, WorkflowEvent.seq > after)
                    .order_by(WorkflowEvent.seq.asc())
                ).all()
            )
            cur_status = poll_db.scalar(select(Claim.status).where(Claim.id == claim_id))
            return [(row.seq, dict(row.payload)) for row in rows], cur_status

    async def _event_generator() -> AsyncGenerator[dict[str, str], None]:
        cursor_seq = initial_seq
        started_at = time.monotonic()
        max_duration_s = 120.0

        while True:
            if await request.is_disconnected():
                break

            events, cur_status = await anyio.to_thread.run_sync(_poll_events, cursor_seq)
            terminal_emitted = False
            for seq, payload in events:
                cursor_seq = seq
                yield {"id": str(seq), "data": json.dumps(payload)}
                if (
                    payload.get("stage") in {"done", "quality_gate", "error"}
                    and cur_status != ClaimStatus.PROCESSING
                ):
                    terminal_emitted = True

            if terminal_emitted:
                break

            if (
                not events
                and cur_status is not None
                and cur_status not in {ClaimStatus.SUBMITTED, ClaimStatus.PROCESSING}
            ):
                if cursor_seq == 0:
                    stage: AgentStage = (
                        "quality_gate" if cur_status == ClaimStatus.NEEDS_MANUAL_CORRECTION else "done"
                    )
                    snapshot = ProcessingStatusEventOut(
                        claimId=str(claim_id),
                        stage=stage,
                        agents=ProcessingAgentsStatusOut(
                            validation="pending" if stage == "quality_gate" else "done",
                            duplicate="pending" if stage == "quality_gate" else "done",
                            policy_rag="pending" if stage == "quality_gate" else "done",
                        ),
                        retryCount=0,
                        maxRetries=max(1, settings.max_job_retries),
                        message=f"Claim is in '{cur_status.value}' status.",
                        claimStatus=cur_status,
                    ).model_dump(mode="json", exclude_none=True)
                    yield {"id": "0", "data": json.dumps(snapshot)}
                break

            if (time.monotonic() - started_at) >= max_duration_s:
                break

            await asyncio.sleep(0.2)

    return EventSourceResponse(_event_generator(), ping=15)


@router.post("/{claim_id}/process", response_model=ClaimProcessingResultOut)
def process_claim_now(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    orchestrator: ClaimWorkflowOrchestrator = Depends(get_orchestrator),
) -> ClaimProcessingResultOut:
    """Run the LangGraph OCR, Quality Gate, Parallel Agents, and Synthesis pipeline on a claim."""
    claim = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    if current_user.role == UserRole.EMPLOYEE and claim.status != ClaimStatus.SUBMITTED:
        raise AuthorizationError("Only reviewers or admins may reprocess claims outside 'submitted' status.")
    return orchestrator.run_claim(claim_id)


@router.post("/{claim_id}/resume", response_model=ClaimDetailCamelOut)
def resume_claim_after_correction(
    claim_id: UUID,
    payload: ClaimResumeIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
    orchestrator: ClaimWorkflowOrchestrator = Depends(get_orchestrator),
) -> ClaimDetailCamelOut:
    """Persist manual field corrections and resume the paused LangGraph workflow from checkpoint."""
    correction = ManualCorrectionIn(
        vendor_name=payload.vendorName,
        invoice_number=payload.invoiceNumber,
        invoice_date=payload.invoiceDate,
        currency=payload.currency,
        subtotal=payload.subtotal,
        tax_amount=payload.taxAmount,
        total_amount=payload.totalAmount,
        category=payload.category,
        notes=payload.notes,
        requeue_processing=False,
    )
    ReviewService.submit_manual_correction(
        db,
        claim_id=claim_id,
        actor=current_user,
        payload=correction,
        queue=queue,
        settings=settings,
    )

    if payload.requeueProcessing:
        orchestrator.resume_after_correction(claim_id)

    db.expire_all()
    refreshed = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    return build_claim_detail_camel(refreshed)


@router.post("/{claim_id}/clarification-reply", response_model=ClaimDetailCamelOut)
def submit_clarification_reply(
    claim_id: UUID,
    payload: ClarificationReplyIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimDetailCamelOut:
    """Persist employee clarification response & document refs and return claim to review queue."""
    return ReviewService.submit_clarification_reply(
        db,
        claim_id=claim_id,
        actor=current_user,
        payload=payload,
    )


@router.get(
    "/{claim_id}/chat",
    response_model=ChatHistoryCamelOut,
    response_model_exclude_none=True,
)
def get_claim_chat_history(
    claim_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ChatHistoryCamelOut:
    """Return claim-scoped Ask-Why chat messages for the authenticated user."""
    return ChatService.list_messages(db, claim_id=claim_id, actor=current_user)


@router.post(
    "/{claim_id}/chat",
    response_model=None,
    responses={200: {"model": AskWhyResponseCamelOut}},
)
def post_claim_chat_message(
    claim_id: UUID,
    payload: AskWhyIn,
    request: Request,
    stream: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    embedder: EmbeddingProvider = Depends(get_embedder),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
    orchestrator: ClaimWorkflowOrchestrator = Depends(get_orchestrator),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Answer an Ask-Why question with verified policy citations, optional SSE streaming, and refusal fallback."""
    result = ChatService.ask_question(
        db,
        claim_id=claim_id,
        actor=current_user,
        question=payload.question,
        embedder=embedder,
        vector_store=vector_store,
        llm=orchestrator.runtime.llm,
        settings=settings,
    )
    payload_dict = result.model_dump(mode="json", exclude_none=True)

    accept_header = (request.headers.get("Accept") or "").lower()
    if stream or "text/event-stream" in accept_header:
        words = result.message.content.split(" ")

        async def _stream_chat() -> AsyncGenerator[dict[str, str], None]:
            chunk_size = 4
            for idx in range(0, len(words), chunk_size):
                piece = " ".join(words[idx : idx + chunk_size])
                if idx + chunk_size < len(words):
                    piece += " "
                yield {"event": "delta", "data": json.dumps({"delta": piece})}
                await asyncio.sleep(0)
            yield {"event": "done", "data": json.dumps(payload_dict)}

        return EventSourceResponse(_stream_chat())

    return JSONResponse(content=payload_dict)
