"""Policy management service backed by object storage, relational DB, and FAISS."""

from __future__ import annotations

import contextlib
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
from backend.app.db.models import Policy, PolicyChunk, PolicyRule, PolicyVersion, User
from backend.app.schemas.common import ActorType, PolicyStatus
from backend.app.schemas.policy import (
    PolicyChunkIn,
    PolicySearchHitOut,
    PolicySearchIn,
)
from backend.app.services.audit_service import AuditService
from backend.app.services.ops_service import OpsService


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
            select(Policy).where(
                Policy.tenant_id == admin.tenant_id,
                Policy.title == clean_title,
                Policy.version == clean_version,
            )
        )
        if existing is not None:
            if existing.deleted_at is not None:
                db.delete(existing)
                db.flush()
            elif not existing.is_active:
                raise ConflictError(
                    f"Policy '{clean_title}' version '{clean_version}' already exists (inactive). "
                    "Reactivate or delete it before re-uploading."
                )
            else:
                raise ConflictError(f"Policy '{clean_title}' version '{clean_version}' already exists.")

        safe_name, resolved_type, checksum = validate_and_prepare_upload(
            filename=filename,
            content_type=content_type,
            data=data,
            max_size_bytes=settings.max_upload_size_bytes,
        )

        policy_id = uuid.uuid4()
        storage_key = f"tenants/{admin.tenant_id}/policies/{policy_id}/{clean_version}/{safe_name}"
        canonical_key = storage.put_object(storage_key, data, content_type=resolved_type)

        policy = Policy(
            id=policy_id,
            tenant_id=admin.tenant_id,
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

        job_record_id = uuid.uuid4()
        OpsService.create_queued_job(
            db,
            tenant_id=admin.tenant_id,
            job_id=job_record_id,
            job_type="policy_ingestion",
            target_id=str(policy_id),
            target_label=f"{clean_title} {clean_version}",
            max_retries=settings.max_job_retries,
            idempotency_key=f"policy:{policy_id}",
        )
        db.flush()
        job_id = queue.enqueue(
            settings.policy_ingestion_queue,
            {
                "tenant_id": str(admin.tenant_id),
                "policy_id": str(policy_id),
                "storage_key": canonical_key,
                "version": clean_version,
                "category": clean_category,
                "job_record_id": str(job_record_id),
            },
        )
        AuditService.record_event(
            db,
            tenant_id=admin.tenant_id,
            event_type="policy.uploaded",
            actor_type=ActorType.USER,
            actor_id=admin.id,
            payload={
                "policy_id": str(policy_id),
                "title": clean_title,
                "version": clean_version,
                "category": clean_category,
                "job_id": job_id,
                "job_record_id": str(job_record_id),
            },
        )

        db.commit()
        db.refresh(policy)
        return policy

    @staticmethod
    def list_policies(
        db: Session,
        *,
        tenant_id: UUID | None = None,
        category: str | None = None,
        active_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Policy]:
        """List stored policy metadata records."""
        stmt = (
            select(Policy)
            .where(Policy.deleted_at.is_(None))
            .order_by(Policy.effective_date.desc(), Policy.created_at.desc())
        )
        if tenant_id is not None:
            stmt = stmt.where(Policy.tenant_id == tenant_id)
        if active_only:
            stmt = stmt.where(Policy.is_active.is_(True))
        if category is not None:
            stmt = stmt.where(Policy.category == category.strip().lower())
        return list(db.scalars(stmt.offset(offset).limit(limit)).all())

    @staticmethod
    def get_policy(db: Session, *, policy_id: UUID, tenant_id: UUID | None = None) -> Policy:
        """Retrieve a single policy metadata record."""
        policy = db.get(Policy, policy_id)
        if policy is None or policy.deleted_at is not None:
            raise NotFoundError(f"Policy '{policy_id}' not found.")
        if tenant_id is not None and policy.tenant_id != tenant_id:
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
        if actor is not None and policy.tenant_id != actor.tenant_id:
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

        import hashlib

        embed_model_name = str(getattr(embedder, "model_name", "unknown"))
        for idx, chunk_in in enumerate(chunks_in):
            chunk_id = uuid.uuid4()
            faiss_id = chunk_uuid_to_faiss_id(chunk_id)
            clean_content = chunk_in.content.strip()
            chunk_hash = hashlib.sha256(clean_content.encode("utf-8")).hexdigest()
            chunk = PolicyChunk(
                id=chunk_id,
                tenant_id=policy.tenant_id,
                policy_id=policy.id,
                faiss_index_id=faiss_id,
                version=policy.version,
                category=policy.category,
                effective_date=policy.effective_date,
                section=chunk_in.section.strip(),
                page_number=chunk_in.page_number,
                chunk_index=idx,
                content=clean_content,
                content_hash=chunk_hash,
                embedding_model=embed_model_name,
                metadata_json=chunk_in.metadata_json,
            )
            db.add(chunk)
            new_chunks.append(chunk)
            clause_label = str((chunk_in.metadata_json or {}).get("clause") or "").strip()
            prefix = f"{chunk.section} (Clause {clause_label})" if clause_label else chunk.section
            texts_to_embed.append(f"{prefix}\n{chunk.content}")
            faiss_ids.append(faiss_id)

        embeddings = embedder.embed_texts(texts_to_embed)
        vector_store.add_vectors(faiss_ids, embeddings)

        pv = db.scalar(
            select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
                PolicyVersion.version == policy.version,
            )
        )
        if pv is None:
            db.add(
                PolicyVersion(
                    policy_id=policy.id,
                    version=policy.version,
                    effective_from=policy.effective_date,
                    effective_to=None,
                    storage_key=policy.storage_key,
                    sha256_checksum=policy.sha256_checksum,
                    embedding_model=embed_model_name,
                    is_active=policy.is_active,
                )
            )
        else:
            pv.embedding_model = embed_model_name
            pv.is_active = policy.is_active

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
    def ensure_vector_index_synced(
        db: Session,
        *,
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
    ) -> int:
        """Rebuild FAISS vectors from persisted PolicyChunk rows if index is missing or empty."""
        from sqlalchemy import func

        if vector_store.count() > 0:
            return 0
        total_chunks = int(
            db.scalar(
                select(func.count(PolicyChunk.id))
                .join(Policy, PolicyChunk.policy_id == Policy.id)
                .where(Policy.deleted_at.is_(None))
            )
            or 0
        )
        if total_chunks == 0:
            return 0

        chunks = list(
            db.scalars(
                select(PolicyChunk)
                .join(Policy, PolicyChunk.policy_id == Policy.id)
                .where(Policy.deleted_at.is_(None))
                .order_by(PolicyChunk.created_at.asc(), PolicyChunk.chunk_index.asc())
            ).all()
        )
        if not chunks:
            return 0

        batch_size = 64
        rebuilt = 0
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            texts = [f"{chunk.section}\n{chunk.content}" for chunk in batch]
            faiss_ids = [chunk.faiss_index_id for chunk in batch]
            vectors = embedder.embed_texts(texts)
            vector_store.add_vectors(faiss_ids, vectors)
            rebuilt += len(batch)
        return rebuilt

    @staticmethod
    def search_policies(
        db: Session,
        *,
        payload: PolicySearchIn,
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
        overfetch_multiplier: int = 4,
    ) -> list[PolicySearchHitOut]:
        """Run 4x over-fetched FAISS similarity search with version/date post-filtering."""
        PolicyService.ensure_vector_index_synced(db, embedder=embedder, vector_store=vector_store)
        if vector_store.count() == 0:
            return []

        stmt = (
            select(PolicyChunk, Policy)
            .join(Policy, PolicyChunk.policy_id == Policy.id)
            .where(Policy.deleted_at.is_(None))
        )
        if payload.tenant_id is not None:
            stmt = stmt.where(
                Policy.tenant_id == payload.tenant_id,
                PolicyChunk.tenant_id == payload.tenant_id,
            )
        if payload.version is not None:
            stmt = stmt.where(PolicyChunk.version == payload.version.strip())
        elif payload.effective_on is not None:
            # Keep retired/superseded versions queryable when evaluating historical claim dates.
            stmt = stmt.where(PolicyChunk.effective_date <= payload.effective_on)
        else:
            stmt = stmt.where(Policy.is_active.is_(True))

        if payload.category is not None:
            stmt = stmt.where(PolicyChunk.category == payload.category.strip().lower())

        pair_rows: list[tuple[PolicyChunk, Policy]] = [
            (chunk, policy) for chunk, policy in db.execute(stmt).all()
        ]
        if not pair_rows:
            return []

        # When resolving policies in force on `effective_on` without an explicit version pin,
        # keep only the latest version per policy title whose effective_date <= effective_on.
        if payload.version is None and payload.effective_on is not None:
            best_policy_by_title: dict[str, Policy] = {}
            for _chunk, policy in pair_rows:
                existing = best_policy_by_title.get(policy.title)
                if existing is None or (
                    policy.effective_date,
                    policy.is_active,
                    policy.created_at,
                ) > (
                    existing.effective_date,
                    existing.is_active,
                    existing.created_at,
                ):
                    best_policy_by_title[policy.title] = policy
            allowed_policy_ids = {p.id for p in best_policy_by_title.values()}
            pair_rows = [(chunk, policy) for chunk, policy in pair_rows if policy.id in allowed_policy_ids]
            if not pair_rows:
                return []

        row_by_faiss_id = {chunk.faiss_index_id: (chunk, policy) for chunk, policy in pair_rows}
        query_vec = embedder.embed_texts([payload.query])

        fetch_k = min(
            max(payload.top_k * max(1, overfetch_multiplier), 30),
            vector_store.count(),
        )
        raw_hits = vector_store.search(
            query_vec,
            top_k=fetch_k,
            allowed_ids=list(row_by_faiss_id.keys()),
        )

        # Hybrid score fusion: dense FAISS cosine similarity + lexical term & clause metadata overlap
        import re

        stopwords = {"the", "and", "for", "with", "that", "this", "from", "are", "per", "limit"}
        query_terms = {
            tok
            for tok in re.findall(r"[a-z0-9]+", payload.query.lower())
            if len(tok) >= 2 and tok not in stopwords
        }
        query_clauses = set(re.findall(r"\b\d{1,2}\.\d{1,2}\b", payload.query))

        score_by_faiss_id: dict[int, float] = {h.faiss_index_id: float(h.score) for h in raw_hits}
        ranked: list[tuple[float, PolicyChunk, Policy]] = []
        for faiss_id, (chunk, policy) in row_by_faiss_id.items():
            cos_score = max(0.0, score_by_faiss_id.get(faiss_id, 0.0))
            meta_clause = str((chunk.metadata_json or {}).get("clause") or "")
            searchable = f"{chunk.section} {meta_clause} {chunk.content}".lower()
            chunk_terms = set(re.findall(r"[a-z0-9]+", searchable))
            lexical = (len(query_terms & chunk_terms) / max(1, len(query_terms))) if query_terms else 0.0
            clause_bonus = (
                0.2
                if (
                    query_clauses
                    and (meta_clause in query_clauses or any(c in searchable for c in query_clauses))
                )
                else 0.0
            )

            if faiss_id not in score_by_faiss_id and lexical == 0.0 and clause_bonus == 0.0:
                continue

            fused = min(1.0, round((0.72 * cos_score) + (0.28 * lexical) + clause_bonus, 6))
            ranked.append((fused, chunk, policy))

        ranked.sort(key=lambda item: item[0], reverse=True)
        matched: list[PolicySearchHitOut] = []
        for fused_score, chunk, policy in ranked[: payload.top_k]:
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
                    score=fused_score,
                    content=chunk.content,
                )
            )
        return matched

    @staticmethod
    def deactivate_policy(db: Session, *, policy_id: UUID, actor: User) -> Policy:
        """Mark a policy version inactive so new default RAG queries exclude it."""
        policy = db.get(Policy, policy_id)
        if policy is None or policy.tenant_id != actor.tenant_id:
            raise NotFoundError(f"Policy '{policy_id}' not found.")
        policy.is_active = False
        pv = db.scalar(
            select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
                PolicyVersion.version == policy.version,
            )
        )
        if pv is not None:
            pv.is_active = False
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

    @staticmethod
    def activate_policy(db: Session, *, policy_id: UUID, actor: User) -> Policy:
        """Reactivate a previously deactivated policy version."""
        policy = db.get(Policy, policy_id)
        if policy is None or policy.deleted_at is not None or policy.tenant_id != actor.tenant_id:
            raise NotFoundError(f"Policy '{policy_id}' not found.")
        policy.is_active = True
        pv = db.scalar(
            select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
                PolicyVersion.version == policy.version,
            )
        )
        if pv is not None:
            pv.is_active = True
        AuditService.record_event(
            db,
            event_type="policy.activated",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={"policy_id": str(policy.id), "version": policy.version},
        )
        db.commit()
        db.refresh(policy)
        return policy

    @staticmethod
    def delete_policy(
        db: Session,
        *,
        policy_id: UUID,
        actor: User,
        storage: ObjectStorageBackend,
        vector_store: FaissPolicyVectorStore,
    ) -> None:
        """Delete a policy document, its chunks/FAISS vectors, unverified draft rules, and stored file."""
        policy = db.get(Policy, policy_id)
        if policy is None or policy.deleted_at is not None or policy.tenant_id != actor.tenant_id:
            raise NotFoundError(f"Policy '{policy_id}' not found.")

        storage_key = policy.storage_key
        chunk_rows = list(db.scalars(select(PolicyChunk).where(PolicyChunk.policy_id == policy.id)).all())
        faiss_ids = [c.faiss_index_id for c in chunk_rows]
        if faiss_ids:
            vector_store.remove_ids(faiss_ids)

        draft_rules = list(
            db.scalars(
                select(PolicyRule).where(
                    PolicyRule.policy_id == policy.id,
                    PolicyRule.is_verified.is_(False),
                )
            ).all()
        )
        for rule in draft_rules:
            db.delete(rule)

        AuditService.record_event(
            db,
            event_type="policy.deleted",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "policy_id": str(policy.id),
                "title": policy.title,
                "version": policy.version,
                "filename": policy.filename,
                "removed_chunks": len(chunk_rows),
                "removed_draft_rules": len(draft_rules),
            },
        )
        db.delete(policy)
        db.commit()

        with contextlib.suppress(NotFoundError):
            storage.delete_object(storage_key)
