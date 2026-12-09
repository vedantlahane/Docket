"""Policy management service backed by object storage, relational DB, and FAISS."""

from __future__ import annotations

import uuid
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.queue import QueueBackend
from backend.app.adapters.storage import ObjectStorageBackend, validate_and_prepare_upload
from backend.app.adapters.vector_store import FaissPolicyVectorStore, chunk_uuid_to_faiss_id
from backend.app.core.config import Settings
from backend.app.core.exceptions import ConflictError, NotFoundError
from backend.app.db.models import Policy, PolicyChunk, User
from backend.app.schemas.common import ActorType, PolicyStatus
from backend.app.schemas.policy import (
    PolicyChunkIn,
    PolicySearchHitOut,
    PolicySearchIn,
)
from backend.app.services.audit_service import AuditService


class PolicyService:
    """Manages versioned policy documents, chunk indexing in FAISS, and filtered retrieval."""

    @staticmethod
    def upload_policy(
        db: Session,
        *,
        admin: User,
        title: str,
        category: str,
        version: str,
        effective_date: date,
        filename: str | None,
        content_type: str | None,
        data: bytes,
        storage: ObjectStorageBackend,
        queue: QueueBackend,
        settings: Settings,
    ) -> Policy:
        """Persist original policy document in S3/local storage and enqueue ingestion."""
        clean_title = title.strip()
        clean_version = version.strip()
        clean_category = category.strip().lower()

        existing = db.scalar(
            select(Policy).where(Policy.title == clean_title, Policy.version == clean_version)
        )
        if existing is not None:
            raise ConflictError(
                f"Policy '{clean_title}' version '{clean_version}' already exists."
            )

        safe_name, resolved_type, checksum = validate_and_prepare_upload(
            filename=filename,
            content_type=content_type,
            data=data,
            max_size_bytes=settings.max_upload_size_bytes,
        )

        policy_id = uuid.uuid4()
        storage_key = f"policies/{policy_id}/{clean_version}/{safe_name}"
        canonical_key = storage.put_object(storage_key, data, content_type=resolved_type)

        policy = Policy(
            id=policy_id,
            title=clean_title,
            category=clean_category,
            version=clean_version,
            effective_date=effective_date,
            is_active=True,
            status=PolicyStatus.UPLOADED,
            storage_key=canonical_key,
            filename=safe_name,
            sha256_checksum=checksum,
            uploaded_by=admin.id,
        )
        db.add(policy)

        job_id = queue.enqueue(
            settings.policy_ingestion_queue,
            {
                "policy_id": str(policy_id),
                "storage_key": canonical_key,
                "version": clean_version,
                "category": clean_category,
            },
        )
        AuditService.record_event(
            db,
            event_type="policy.uploaded",
            actor_type=ActorType.USER,
            actor_id=admin.id,
            payload={
                "policy_id": str(policy_id),
                "title": clean_title,
                "version": clean_version,
                "category": clean_category,
                "job_id": job_id,
            },
        )

        db.commit()
        db.refresh(policy)
        return policy

    @staticmethod
    def list_policies(
        db: Session,
        *,
        category: str | None = None,
        active_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Policy]:
        """List stored policy metadata records."""
        stmt = select(Policy).order_by(Policy.effective_date.desc(), Policy.created_at.desc())
        if active_only:
            stmt = stmt.where(Policy.is_active.is_(True))
        if category is not None:
            stmt = stmt.where(Policy.category == category.strip().lower())
        return list(db.scalars(stmt.offset(offset).limit(limit)).all())

    @staticmethod
    def get_policy(db: Session, *, policy_id: UUID) -> Policy:
        """Retrieve a single policy metadata record."""
        policy = db.get(Policy, policy_id)
        if policy is None:
            raise NotFoundError(f"Policy '{policy_id}' not found.")
        return policy

    @staticmethod
    def index_policy_chunks(
        db: Session,
        *,
        policy_id: UUID,
        actor: User | None = None,
        chunks_in: list[PolicyChunkIn],
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
    ) -> list[PolicyChunk]:
        """Embed section-aware policy chunks and index them in FAISS + relational DB."""
        policy = db.get(Policy, policy_id)
        if policy is None:
            raise NotFoundError(f"Policy '{policy_id}' not found.")

        existing_chunks = list(
            db.scalars(select(PolicyChunk).where(PolicyChunk.policy_id == policy.id)).all()
        )
        if existing_chunks:
            old_ids = [chunk.faiss_index_id for chunk in existing_chunks]
            vector_store.remove_ids(old_ids)
            for existing_chunk in existing_chunks:
                db.delete(existing_chunk)
            db.flush()

        new_chunks: list[PolicyChunk] = []
        texts_to_embed: list[str] = []
        faiss_ids: list[int] = []

        for idx, chunk_in in enumerate(chunks_in):
            chunk_id = uuid.uuid4()
            faiss_id = chunk_uuid_to_faiss_id(chunk_id)
            chunk = PolicyChunk(
                id=chunk_id,
                policy_id=policy.id,
                faiss_index_id=faiss_id,
                version=policy.version,
                category=policy.category,
                effective_date=policy.effective_date,
                section=chunk_in.section.strip(),
                page_number=chunk_in.page_number,
                chunk_index=idx,
                content=chunk_in.content.strip(),
                metadata_json=chunk_in.metadata_json,
            )
            db.add(chunk)
            new_chunks.append(chunk)
            texts_to_embed.append(f"{chunk.section}\n{chunk.content}")
            faiss_ids.append(faiss_id)

        embeddings = embedder.embed_texts(texts_to_embed)
        vector_store.add_vectors(faiss_ids, embeddings)

        policy.status = PolicyStatus.INDEXED
        AuditService.record_event(
            db,
            event_type="policy.chunks_indexed",
            actor_type=ActorType.USER if actor is not None else ActorType.WORKER,
            actor_id=actor.id if actor is not None else None,
            payload={
                "policy_id": str(policy.id),
                "version": policy.version,
                "chunk_count": len(new_chunks),
            },
        )
        db.commit()
        for chunk in new_chunks:
            db.refresh(chunk)
        return new_chunks

    @staticmethod
    def search_policies(
        db: Session,
        *,
        payload: PolicySearchIn,
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
    ) -> list[PolicySearchHitOut]:
        """Run FAISS similarity search constrained by SQL metadata filters."""
        if vector_store.count() == 0:
            return []

        stmt = select(PolicyChunk, Policy).join(Policy, PolicyChunk.policy_id == Policy.id)
        if payload.version is not None:
            stmt = stmt.where(PolicyChunk.version == payload.version.strip())
        else:
            stmt = stmt.where(Policy.is_active.is_(True))

        if payload.category is not None:
            stmt = stmt.where(PolicyChunk.category == payload.category.strip().lower())
        if payload.effective_on is not None:
            stmt = stmt.where(PolicyChunk.effective_date <= payload.effective_on)

        rows = db.execute(stmt).all()
        if not rows:
            return []

        row_by_faiss_id = {chunk.faiss_index_id: (chunk, policy) for chunk, policy in rows}
        query_vec = embedder.embed_texts([payload.query])
        faiss_hits = vector_store.search(
            query_vec,
            top_k=payload.top_k,
            allowed_ids=list(row_by_faiss_id.keys()),
        )

        matched: list[PolicySearchHitOut] = []
        for hit in faiss_hits:
            pair = row_by_faiss_id.get(hit.faiss_index_id)
            if pair is None:
                continue
            chunk, policy = pair
            matched.append(
                PolicySearchHitOut(
                    chunk_id=chunk.id,
                    policy_id=policy.id,
                    policy_title=policy.title,
                    version=chunk.version,
                    category=chunk.category,
                    effective_date=chunk.effective_date,
                    section=chunk.section,
                    page_number=chunk.page_number,
                    score=hit.score,
                    content=chunk.content,
                )
            )
        return matched

    @staticmethod
    def deactivate_policy(db: Session, *, policy_id: UUID, actor: User) -> Policy:
        """Mark a policy version inactive so new default RAG queries exclude it."""
        policy = db.get(Policy, policy_id)
        if policy is None:
            raise NotFoundError(f"Policy '{policy_id}' not found.")
        policy.is_active = False
        AuditService.record_event(
            db,
            event_type="policy.deactivated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"policy_id": str(policy.id), "version": policy.version},
        )
        db.commit()
        db.refresh(policy)
        return policy
