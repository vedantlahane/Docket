"""End-to-end policy ingestion pipeline: extract, chunk, FAISS-index, and extract candidate rules."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.embeddings import EmbeddingProvider
from backend.app.adapters.storage import ObjectStorageBackend
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.core.exceptions import DomainValidationError, NotFoundError
from backend.app.db.models import Policy, PolicyRule, User
from backend.app.ingestion.chunker import chunk_policy_pages
from backend.app.ingestion.extractor import extract_policy_pages
from backend.app.ingestion.rule_extractor import extract_policy_rules
from backend.app.schemas.common import ActorType, PolicyStatus
from backend.app.schemas.policy import PolicyIngestionResultOut
from backend.app.schemas.rule import PolicyRuleOut
from backend.app.services.audit_service import AuditService
from backend.app.services.policy_service import PolicyService


class PolicyIngestionPipeline:
    """Executes Section 12 policy knowledge base ingestion and FAISS vector indexing."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        storage: ObjectStorageBackend,
        embedder: EmbeddingProvider,
        vector_store: FaissPolicyVectorStore,
    ) -> None:
        self.session_factory = session_factory
        self.storage = storage
        self.embedder = embedder
        self.vector_store = vector_store

    def ingest_policy(self, policy_id: UUID, *, actor: User | None = None) -> PolicyIngestionResultOut:
        """Extract text, build section-aware chunks, index in FAISS, and draft structured rules."""
        with self.session_factory() as db:
            policy = db.get(Policy, policy_id)
            if policy is None:
                raise NotFoundError(f"Policy '{policy_id}' not found.")
            if policy.deleted_at is not None:
                raise DomainValidationError(
                    f"Policy '{policy_id}' has been retired and cannot be re-ingested."
                )

            policy.status = PolicyStatus.INGESTING
            policy.ingestion_stage = "extracting"
            policy.ingestion_error = None
            db.commit()
            storage_key = policy.storage_key
            filename = policy.filename
            title = policy.title
            default_category = policy.category
            effective_date = policy.effective_date
            version = policy.version
            tenant_id = policy.tenant_id

        try:
            raw_bytes = self.storage.get_object(storage_key)
            pages = extract_policy_pages(filename=filename, data=raw_bytes)
            with self.session_factory() as db:
                pol = db.get(Policy, policy_id)
                if pol is not None:
                    pol.ingestion_stage = "chunking"
                    db.commit()
            chunks = chunk_policy_pages(pages)
            if not chunks:
                raise DomainValidationError("Policy extraction produced zero chunks.")
            with self.session_factory() as db:
                pol = db.get(Policy, policy_id)
                if pol is not None:
                    pol.ingestion_stage = "embedding"
                    db.commit()
            rule_candidates = extract_policy_rules(
                policy_id=policy_id,
                policy_title=title,
                default_category=default_category,
                chunks=chunks,
            )

            with self.session_factory() as db:
                indexed_chunks = PolicyService.index_policy_chunks(
                    db,
                    policy_id=policy_id,
                    actor=actor,
                    chunks_in=chunks,
                    embedder=self.embedder,
                    vector_store=self.vector_store,
                )

                # Replace unverified auto-extracted rules on re-ingestion while preserving verified rules
                existing_rules = list(
                    db.scalars(select(PolicyRule).where(PolicyRule.policy_id == policy_id)).all()
                )
                preserved_codes: set[str] = set()
                for existing in existing_rules:
                    if not existing.is_verified and existing.conditions_json.get("auto_extracted"):
                        db.delete(existing)
                    else:
                        preserved_codes.add(existing.rule_code)
                db.flush()

                created_rules: list[PolicyRule] = []
                for candidate in rule_candidates:
                    if candidate.rule_code in preserved_codes:
                        continue
                    if (
                        db.scalar(
                            select(PolicyRule).where(
                                PolicyRule.tenant_id == tenant_id,
                                PolicyRule.rule_code == candidate.rule_code,
                                PolicyRule.is_active.is_(True),
                            )
                        )
                        is not None
                    ):
                        continue
                    rule = PolicyRule(
                        tenant_id=tenant_id,
                        policy_id=policy_id,
                        rule_code=candidate.rule_code,
                        name=candidate.name,
                        category=candidate.category,
                        max_amount=candidate.max_amount,
                        currency=candidate.currency,
                        per_unit=candidate.per_unit,
                        requires_receipt_over=candidate.requires_receipt_over,
                        approval_role_required=candidate.approval_role_required,
                        effective_date=effective_date,
                        is_verified=False,
                        is_active=True,
                        scope_predicate=candidate.scope_predicate,
                        source_excerpt=candidate.source_excerpt,
                        conditions_json=candidate.conditions_json,
                    )
                    db.add(rule)
                    created_rules.append(rule)

                indexed_policy = db.get(Policy, policy_id)
                if indexed_policy is not None:
                    indexed_policy.ingestion_stage = "ready"
                    indexed_policy.ingestion_error = None

                AuditService.record_event(
                    db,
                    tenant_id=tenant_id,
                    event_type="policy.ingested",
                    actor_type=ActorType.USER if actor is not None else ActorType.WORKER,
                    actor_id=actor.id if actor is not None else None,
                    payload={
                        "policy_id": str(policy_id),
                        "version": version,
                        "pages_extracted": len(pages),
                        "chunks_indexed": len(indexed_chunks),
                        "extracted_rules_count": len(created_rules),
                    },
                )
                db.commit()
                for rule in created_rules:
                    db.refresh(rule)

                return PolicyIngestionResultOut(
                    policy_id=policy_id,
                    title=title,
                    version=version,
                    status=PolicyStatus.INDEXED,
                    pages_extracted=len(pages),
                    chunks_indexed=len(indexed_chunks),
                    extracted_rules=[PolicyRuleOut.model_validate(r) for r in created_rules],
                )
        except Exception as exc:
            with self.session_factory() as db:
                failed_policy = db.get(Policy, policy_id)
                if failed_policy is not None:
                    failed_policy.status = PolicyStatus.FAILED
                    failed_policy.ingestion_stage = "failed"
                    failed_policy.ingestion_error = str(exc)[:1000]
                    db.commit()
            raise
