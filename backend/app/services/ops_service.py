"""Operations service for worker job telemetry listing and DLQ manual retries."""

from __future__ import annotations

import uuid
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.core.config import Settings
from backend.app.core.exceptions import ConflictError, NotFoundError
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import FailedJob, JobRecord, User
from backend.app.schemas.common import ActorType
from backend.app.schemas.ops import JobCamelOut, JobsListCamelOut, JobStatus, JobType
from backend.app.services.audit_service import AuditService

_VALID_JOB_TYPES: frozenset[str] = frozenset({"claim_processing", "policy_ingestion"})
_VALID_JOB_STATUSES: frozenset[str] = frozenset({"queued", "running", "completed", "retrying", "failed"})


def job_to_camel(job: JobRecord) -> JobCamelOut:
    """Serialize a `JobRecord` ORM entity into the frontend `JobSchema` contract."""
    j_type: JobType = "policy_ingestion" if job.job_type == "policy_ingestion" else "claim_processing"
    raw_status = job.status if job.status in _VALID_JOB_STATUSES else "failed"
    j_status: JobStatus = raw_status  # type: ignore[assignment]
    return JobCamelOut(
        id=str(job.id),
        jobType=j_type,
        targetId=job.target_id,
        targetLabel=job.target_label,
        status=j_status,
        attempts=max(0, int(job.attempts)),
        maxRetries=max(1, int(job.max_retries)),
        error=job.error,
        agent=job.agent,
        latencyMs=max(0.0, round(float(job.latency_ms or 0.0), 2)),
        tokens=max(0, int(job.tokens or 0)),
        costInr=max(0.0, round(float(job.cost_inr or 0.0), 4)),
        usedFallback=bool(job.used_fallback),
        createdAt=ensure_utc(job.created_at).isoformat(),
        updatedAt=ensure_utc(job.updated_at).isoformat(),
    )


class OpsService:
    """Service methods backing Admin Ops job monitoring and failed-job retries."""

    @staticmethod
    def create_queued_job(
        db: Session,
        *,
        job_id: UUID | None = None,
        job_type: JobType,
        target_id: str,
        target_label: str,
        max_retries: int,
        idempotency_key: str | None = None,
    ) -> JobRecord:
        """Create a persisted `JobRecord` in `queued` state."""
        resolved_id = job_id or uuid.uuid4()
        row = JobRecord(
            id=resolved_id,
            job_type=job_type if job_type in _VALID_JOB_TYPES else "claim_processing",
            target_id=target_id,
            target_label=target_label[:120],
            status="queued",
            attempts=0,
            max_retries=max(1, max_retries),
            idempotency_key=idempotency_key,
        )
        db.add(row)
        return row

    @staticmethod
    def list_jobs(db: Session, *, limit: int = 100) -> JobsListCamelOut:
        """Return recent background worker and DLQ job records sorted newest first."""
        rows = list(
            db.scalars(
                select(JobRecord)
                .order_by(JobRecord.updated_at.desc(), JobRecord.created_at.desc())
                .limit(limit)
            ).all()
        )
        return JobsListCamelOut(items=[job_to_camel(row) for row in rows])

    @staticmethod
    def retry_job(
        db: Session,
        *,
        job_id: UUID,
        actor: User,
        queue: QueueBackend,
        settings: Settings,
    ) -> JobCamelOut:
        """Reset a failed/retrying job, resolve open DLQ records, and re-enqueue work."""
        job = db.get(JobRecord, job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' not found.")

        if job.status not in {"failed", "retrying"}:
            raise ConflictError(
                f"Job '{job_id}' is currently '{job.status}'; only failed or retrying jobs can be retried."
            )

        now = utcnow()
        unresolved_dlq = list(
            db.scalars(
                select(FailedJob).where(
                    FailedJob.job_id == job.id,
                    FailedJob.resolved_at.is_(None),
                )
            ).all()
        )
        for dlq_row in unresolved_dlq:
            dlq_row.resolved_at = now

        if job.job_type == "policy_ingestion":
            target_queue = settings.policy_ingestion_queue
            payload = {
                "policy_id": job.target_id,
                "job_record_id": str(job.id),
                "manual_retry": True,
            }
        else:
            target_queue = settings.claim_processing_queue
            payload = {
                "claim_id": job.target_id,
                "job_record_id": str(job.id),
                "manual_retry": True,
            }

        queue_msg_id = queue.enqueue(target_queue, payload)
        job.status = "queued"
        job.error = None
        job.updated_at = now

        AuditService.record_event(
            db,
            event_type="ops.job_retried",
            actor_type=ActorType.USER,
            actor_id=actor.id,
            payload={
                "job_id": str(job.id),
                "job_type": job.job_type,
                "target_id": job.target_id,
                "queue": target_queue,
                "queue_message_id": queue_msg_id,
            },
        )
        db.commit()
        db.refresh(job)
        return job_to_camel(job)
