"""Operations service for worker job telemetry listing and DLQ manual retries."""

from __future__ import annotations

import math
import statistics
import uuid
from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.queue import QueueBackend
from backend.app.config_engine.constants import DEFAULT_TENANT_ID
from backend.app.core.config import Settings
from backend.app.core.exceptions import ConflictError, NotFoundError
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import AgentRun, Claim, FailedJob, JobRecord, User
from backend.app.schemas.common import ActorType
from backend.app.schemas.ops import (
    AgentMetricBucketOut,
    AgentMetricsSummaryOut,
    JobCamelOut,
    JobsListCamelOut,
    JobStatus,
    JobType,
)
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
        tenant_id: UUID | None = None,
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
            tenant_id=tenant_id or DEFAULT_TENANT_ID,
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
    def list_jobs(db: Session, *, tenant_id: UUID | None = None, limit: int = 100) -> JobsListCamelOut:
        """Return recent background worker and DLQ job records sorted newest first."""
        stmt = (
            select(JobRecord).order_by(JobRecord.updated_at.desc(), JobRecord.created_at.desc()).limit(limit)
        )
        if tenant_id is not None:
            stmt = stmt.where(JobRecord.tenant_id == tenant_id)
        rows = list(db.scalars(stmt).all())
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
        if job is None or job.tenant_id != actor.tenant_id:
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

    @staticmethod
    def get_agent_metrics(db: Session, *, tenant_id: UUID | None = None) -> AgentMetricsSummaryOut:
        """Aggregate per-agent runtime telemetry, token consumption, errors, and cost from `AgentRun`."""
        stmt = select(AgentRun)
        if tenant_id is not None:
            stmt = stmt.join(Claim, AgentRun.claim_id == Claim.id).where(Claim.tenant_id == tenant_id)
        rows = list(db.scalars(stmt).all())
        by_agent: dict[str, list[AgentRun]] = defaultdict(list)
        injected_excluded = 0

        for row in rows:
            if row.injected_failure:
                injected_excluded += 1
                continue
            by_agent[row.agent].append(row)

        buckets: list[AgentMetricBucketOut] = []
        total_runs = 0
        total_tokens = 0
        total_cost = 0.0
        precheck_saved = 0

        for agent_name in sorted(by_agent):
            agent_rows = by_agent[agent_name]
            durations = sorted(max(0.0, float(r.duration_ms or 0.0)) for r in agent_rows)
            p95_idx = (
                max(0, min(len(durations) - 1, math.ceil(0.95 * len(durations)) - 1)) if durations else 0
            )
            avg_ms = round(statistics.fmean(durations), 2) if durations else 0.0
            p95_ms = round(durations[p95_idx], 2) if durations else 0.0

            err_count = sum(1 for r in agent_rows if r.error and r.error.strip())
            fb_count = sum(1 for r in agent_rows if r.used_fallback)
            retries_sum = sum(max(0, int(r.retries or 0)) for r in agent_rows)
            tok_in = sum(max(0, int(r.tokens_in or 0)) for r in agent_rows)
            tok_out = sum(max(0, int(r.tokens_out or 0)) for r in agent_rows)
            cost_sum = round(sum(max(0.0, float(r.cost_inr or 0.0)) for r in agent_rows), 4)

            if agent_name == "precheck":
                precheck_saved += sum(1 for r in agent_rows if r.tool == "precheck_short_circuit")

            total_runs += len(agent_rows)
            total_tokens += tok_in + tok_out
            total_cost += cost_sum

            buckets.append(
                AgentMetricBucketOut(
                    agent=agent_name,
                    runs=len(agent_rows),
                    avgDurationMs=avg_ms,
                    p95DurationMs=p95_ms,
                    errorCount=err_count,
                    fallbackCount=fb_count,
                    retriesTotal=retries_sum,
                    tokensIn=tok_in,
                    tokensOut=tok_out,
                    costInr=cost_sum,
                )
            )

        return AgentMetricsSummaryOut(
            totalRuns=total_runs,
            totalTokens=total_tokens,
            totalCostInr=round(total_cost, 4),
            precheckSavedRuns=precheck_saved,
            injectedRunsExcluded=injected_excluded,
            agents=buckets,
        )
