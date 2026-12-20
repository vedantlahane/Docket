"""Conversational intake & mutable claim draft API endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.llm import LLMProvider
from backend.app.adapters.ocr import OcrAdapter
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_embedder,
    get_llm,
    get_ocr,
    get_queue,
    get_storage,
    get_vector_store,
)
from backend.app.core.config import Settings
from backend.app.db.models import ClaimDraft, User
from backend.app.schemas.intake import (
    ClaimDraftOut,
    ClaimDraftSummaryOut,
    DraftCreateIn,
    DraftMessageIn,
    DraftMessageTurnOut,
    DraftPatchIn,
    DraftSubmitIn,
    DraftSubmitOut,
)
from backend.app.services.intake_service import IntakeService

router = APIRouter(prefix="/intake", tags=["Conversational Intake"])


@router.post("/drafts", response_model=ClaimDraftOut, status_code=status.HTTP_201_CREATED)
def create_draft(
    payload: DraftCreateIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimDraftOut:
    """Create a new mutable conversational/form expense draft."""
    return IntakeService.create_draft(db, actor=current_user, payload=payload)


@router.get("/drafts", response_model=list[ClaimDraftSummaryOut])
def list_drafts(
    status_filter: str | None = Query(default="active", alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ClaimDraft]:
    """List the caller's tenant-scoped drafts."""
    return IntakeService.list_drafts(db, actor=current_user, status=status_filter)


@router.get("/drafts/{draft_id}", response_model=ClaimDraftOut)
def get_draft(
    draft_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimDraftOut:
    """Fetch a draft with its live derived SubmissionContract, docs, and messages."""
    return IntakeService.get_draft(db, draft_id=draft_id, actor=current_user)


@router.patch("/drafts/{draft_id}", response_model=ClaimDraftOut)
def patch_draft(
    draft_id: UUID,
    payload: DraftPatchIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimDraftOut:
    """Deterministically patch draft fields or resolve discrepancies (zero LLM calls)."""
    return IntakeService.patch_draft(db, draft_id=draft_id, actor=current_user, payload=payload)


@router.delete("/drafts/{draft_id}", status_code=status.HTTP_200_OK)
def discard_draft(
    draft_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
) -> dict[str, Any]:
    """Discard an active draft and clean up its temporary documents."""
    IntakeService.discard_draft(db, draft_id=draft_id, actor=current_user, storage=storage)
    return {"discarded": True, "id": str(draft_id)}


@router.post("/drafts/{draft_id}/documents", response_model=ClaimDraftOut)
async def upload_draft_document(
    draft_id: UUID,
    file: UploadFile = File(...),
    document_type: str = Form("invoice"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
    ocr: OcrAdapter = Depends(get_ocr),
    settings: Settings = Depends(get_app_settings),
) -> ClaimDraftOut:
    """Upload a receipt or supporting doc to a draft, run pre-submit OCR, and flag conflicts/duplicates."""
    data = await file.read()
    return IntakeService.upload_draft_document(
        db,
        draft_id=draft_id,
        actor=current_user,
        filename=file.filename,
        content_type=file.content_type,
        data=data,
        document_type=document_type,
        storage=storage,
        ocr=ocr,
        settings=settings,
    )


@router.delete("/drafts/{draft_id}/documents/{doc_id}", response_model=ClaimDraftOut)
def delete_draft_document(
    draft_id: UUID,
    doc_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
) -> ClaimDraftOut:
    """Remove an uploaded document from an active draft."""
    return IntakeService.delete_draft_document(
        db, draft_id=draft_id, doc_id=doc_id, actor=current_user, storage=storage
    )


@router.post("/drafts/{draft_id}/messages", response_model=DraftMessageTurnOut)
def post_draft_message(
    draft_id: UUID,
    payload: DraftMessageIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    embedder: EmbeddingProvider = Depends(get_embedder),
    vector_store: FaissPolicyVectorStore = Depends(get_vector_store),
    llm: LLMProvider = Depends(get_llm),
    settings: Settings = Depends(get_app_settings),
) -> DraftMessageTurnOut:
    """Process one conversational intake turn with bounded slot extraction and grounded policy coaching."""
    return IntakeService.send_message(
        db,
        draft_id=draft_id,
        actor=current_user,
        content=payload.content,
        embedder=embedder,
        vector_store=vector_store,
        llm=llm,
        settings=settings,
    )


@router.post("/drafts/{draft_id}/submit", response_model=DraftSubmitOut)
def submit_draft(
    draft_id: UUID,
    payload: DraftSubmitIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
    queue: QueueBackend = Depends(get_queue),
    settings: Settings = Depends(get_app_settings),
) -> DraftSubmitOut:
    """Explicitly confirm and materialize a draft into an immutable audited claim."""
    return IntakeService.confirm_and_submit_draft(
        db,
        draft_id=draft_id,
        actor=current_user,
        payload=payload,
        storage=storage,
        queue=queue,
        settings=settings,
    )
