"""Document upload and download endpoints (Document Service)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.api.deps import get_app_settings, get_current_user, get_db, get_storage
from backend.app.core.config import Settings
from backend.app.db.models import ClaimDocument, User
from backend.app.schemas.claim import ClaimDocumentDeleteOut, ClaimDocumentOut
from backend.app.schemas.common import DocumentType
from backend.app.services.claim_service import ClaimService
from backend.app.services.document_service import DocumentService

router = APIRouter(tags=["Documents"])


@router.post(
    "/claims/{claim_id}/documents",
    response_model=ClaimDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_claim_document(
    claim_id: UUID,
    file: UploadFile = File(...),
    document_type: DocumentType = Form(DocumentType.INVOICE),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
    settings: Settings = Depends(get_app_settings),
) -> ClaimDocument:
    """Upload and validate an original invoice or reimbursement document to S3/local storage."""
    claim = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    data = await file.read()
    return DocumentService.upload_claim_document(
        db,
        claim=claim,
        actor=current_user,
        filename=file.filename,
        content_type=file.content_type,
        data=data,
        document_type=document_type,
        storage=storage,
        settings=settings,
    )


@router.get("/documents/{document_id}")
def download_document(
    document_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
) -> Response:
    """Download an uploaded claim document with RBAC enforcement."""
    document, content = DocumentService.download_claim_document(
        db,
        document_id=document_id,
        actor=current_user,
        storage=storage,
    )
    return Response(
        content=content,
        media_type=document.content_type,
        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'},
    )


@router.delete(
    "/claims/{claim_id}/documents/{document_id}",
    response_model=ClaimDocumentDeleteOut,
)
def delete_claim_document(
    claim_id: UUID,
    document_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    storage: ObjectStorageBackend = Depends(get_storage),
) -> ClaimDocumentDeleteOut:
    """Remove an uploaded attachment from a claim before final decision."""
    claim = ClaimService.get_claim_for_actor(db, claim_id=claim_id, actor=current_user)
    DocumentService.delete_claim_document(
        db,
        claim=claim,
        document_id=document_id,
        actor=current_user,
        storage=storage,
    )
    return ClaimDocumentDeleteOut(deleted=True, id=document_id, claim_id=claim_id)
