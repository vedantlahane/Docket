"""Document upload, validation, and retrieval backed by S3/local storage."""

from __future__ import annotations

import contextlib
import uuid
from uuid import UUID

from sqlalchemy.orm import Session

from backend.app.adapters.storage import ObjectStorageBackend, validate_and_prepare_upload
from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthorizationError, InvalidStateTransitionError, NotFoundError
from backend.app.db.models import Claim, ClaimDocument, User
from backend.app.schemas.common import ActorType, ClaimStatus, DocumentType, UserRole
from backend.app.services.audit_service import AuditService
from backend.app.utils.image_hash import compute_image_dhash


class DocumentService:
    """Manages original invoice and reimbursement form storage in S3/local storage."""

    @staticmethod
    def upload_claim_document(
        db: Session,
        *,
        claim: Claim,
        actor: User,
        filename: str | None,
        content_type: str | None,
        data: bytes,
        document_type: DocumentType,
        storage: ObjectStorageBackend,
        settings: Settings,
    ) -> ClaimDocument:
        """Validate, store, and record a document attached to an expense claim."""
        if claim.tenant_id != actor.tenant_id:
            raise AuthorizationError("Cannot upload documents to a claim in another organization.")
        if claim.submitter_id != actor.id and actor.role != UserRole.ADMIN:
            raise AuthorizationError("Only the claim submitter or an admin may upload documents.")

        safe_name, resolved_type, checksum = validate_and_prepare_upload(
            filename=filename,
            content_type=content_type,
            data=data,
            max_size_bytes=settings.max_upload_size_bytes,
            verify_magic_bytes=True,
        )
        image_dhash = compute_image_dhash(data, safe_name)

        doc_id = uuid.uuid4()
        storage_key = f"tenants/{claim.tenant_id}/claims/{claim.id}/{doc_id}_{safe_name}"
        canonical_key = storage.put_object(storage_key, data, content_type=resolved_type)

        document = ClaimDocument(
            id=doc_id,
            claim_id=claim.id,
            filename=safe_name,
            content_type=resolved_type,
            size_bytes=len(data),
            sha256_checksum=checksum,
            image_dhash=image_dhash,
            storage_key=canonical_key,
            document_type=document_type,
        )
        db.add(document)
        AuditService.record_event(
            db,
            event_type="claim.document_uploaded",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            claim_id=claim.id,
            payload={
                "document_id": str(doc_id),
                "filename": safe_name,
                "document_type": document_type.value,
                "size_bytes": len(data),
                "sha256_checksum": checksum,
                "image_dhash": image_dhash,
            },
        )
        db.commit()
        db.refresh(document)
        return document

    @staticmethod
    def download_claim_document(
        db: Session,
        *,
        document_id: UUID,
        actor: User,
        storage: ObjectStorageBackend,
    ) -> tuple[ClaimDocument, bytes]:
        """Fetch raw document bytes after verifying claim read permissions."""
        document = db.get(ClaimDocument, document_id)
        if document is None:
            raise NotFoundError(f"Document '{document_id}' not found.")

        claim = db.get(Claim, document.claim_id)
        if claim is None:
            raise NotFoundError(f"Claim '{document.claim_id}' not found.")

        if claim.tenant_id != actor.tenant_id:
            raise AuthorizationError("You do not have permission to access this document.")
        if claim.submitter_id != actor.id and actor.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise AuthorizationError("You do not have permission to access this document.")

        content = storage.get_object(document.storage_key)
        return document, content

    @staticmethod
    def delete_claim_document(
        db: Session,
        *,
        claim: Claim,
        document_id: UUID,
        actor: User,
        storage: ObjectStorageBackend,
    ) -> None:
        """Delete an uploaded attachment from a claim prior to final decision."""
        if claim.tenant_id != actor.tenant_id:
            raise AuthorizationError("Cannot remove documents from a claim in another organization.")
        if claim.submitter_id != actor.id and actor.role != UserRole.ADMIN:
            raise AuthorizationError("Only the claim submitter or an admin may remove documents.")
        if claim.status not in {
            ClaimStatus.SUBMITTED,
            ClaimStatus.NEEDS_MANUAL_CORRECTION,
            ClaimStatus.CLARIFICATION_REQUESTED,
        }:
            raise InvalidStateTransitionError(
                f"Cannot remove documents while claim is in '{claim.status.value}' status."
            )

        document = db.get(ClaimDocument, document_id)
        if document is None or document.claim_id != claim.id:
            raise NotFoundError(f"Document '{document_id}' not found on claim '{claim.id}'.")

        storage_key = document.storage_key
        AuditService.record_event(
            db,
            event_type="claim.document_deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            claim_id=claim.id,
            payload={
                "document_id": str(document.id),
                "filename": document.filename,
                "document_type": document.document_type.value,
            },
        )
        db.delete(document)
        db.commit()

        with contextlib.suppress(NotFoundError):
            storage.delete_object(storage_key)
