"""Background worker for claim processing and policy ingestion with bounded retries and DLQ."""

from __future__ import annotations

import logging
import signal
import threading
import time
import uuid
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.queue import QueueBackend
from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import (
    InvalidStateTransitionError,
    NotFoundError,
    TransientProcessingError,
)
from backend.app.db.base import utcnow
from backend.app.db.models import AgentRun, Claim, FailedJob, JobRecord, Policy
from backend.app.ingestion.pipeline import PolicyIngestionPipeline
from backend.app.schemas.common import ActorType, ClaimStatus
from backend.app.schemas.policy import PolicyIngestionResultOut, PolicyWorkerDrainResultOut
from backend.app.schemas.workflow import ClaimProcessingResultOut, WorkerDrainResultOut
from backend.app.services.audit_service import AuditService
from backend.app.workflow.graph import ClaimWorkflowOrchestrator
from backend.app.workflow.telemetry import emit_workflow_event

logger = logging.getLogger(__name__)
TResult = TypeVar("TResult")


class ClaimWorker:
    """Consumes claim and policy queues from Redis/in-memory backend with bounded retries & DLQ."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        queue: QueueBackend,
        orchestrator: ClaimWorkflowOrchestrator,
        ingestion_pipeline: PolicyIngestionPipeline | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.queue = queue
        self.orchestrator = orchestrator
        self.ingestion_pipeline = ingestion_pipeline

    def _record_worker_event(
        self,
        *,
        claim_id: UUID | None,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        with self.session_factory() as db:
            AuditService.record_event(
                db,
                event_type=event_type,
                actor_type=ActorType.WORKER,
                claim_id=claim_id,
                payload=payload,
            )
            db.commit()

    def _ensure_job_record(
        self,
        *,
        envelope: dict[str, Any],
        payload: dict[str, Any],
        job_type: str,
        target_id: UUID,
    ) -> UUID:
        raw_rec = payload.get("job_record_id") or envelope.get("job_id")
        try:
            job_uuid = UUID(str(raw_rec))
        except (TypeError, ValueError):
            job_uuid = uuid.uuid4()

        with self.session_factory() as db:
            row = db.get(JobRecord, job_uuid)
            if row is None:
                label = str(target_id)
                if job_type == "claim_processing":
                    cl = db.get(Claim, target_id)
                    if cl is not None:
                        label = f"{cl.claim_number} ({cl.vendor_name or 'Pending'})"
                elif job_type == "policy_ingestion":
                    pol = db.get(Policy, target_id)
                    if pol is not None:
                        label = f"{pol.title} {pol.version}"
                row = JobRecord(
                    id=job_uuid,
                    job_type=job_type,
                    target_id=str(target_id),
                    target_label=label[:120],
                    status="running",
                    attempts=1,
                    max_retries=max(1, self.settings.max_job_retries),
                )
                db.add(row)
            else:
                row.status = "running"
                row.attempts = max(int(row.attempts) + 1, 1)
                row.error = None
            db.commit()
        return job_uuid

    def _finish_job_record(
        self,
        *,
        job_uuid: UUID,
        status: str,
        latency_ms: float,
        job_type: str,
        target_id: UUID,
        error: str | None = None,
        create_dlq_row: bool = False,
        attempts: int = 1,
    ) -> None:
        with self.session_factory() as db:
            row = db.get(JobRecord, job_uuid)
            if row is None:
                return
            row.status = status
            row.latency_ms = max(0.0, round(float(latency_ms), 2))
            row.error = error
            if job_type == "claim_processing":
                runs = list(db.scalars(select(AgentRun).where(AgentRun.claim_id == target_id)).all())
                if runs:
                    row.tokens = sum(int(r.tokens_in) + int(r.tokens_out) for r in runs)
                    row.cost_inr = sum(
                        (r.cost_inr for r in runs),
                        Decimal("0.0000"),
                    ).quantize(Decimal("0.0001"))
                    row.used_fallback = any(bool(r.used_fallback) for r in runs)
                    errored_agents = [r.agent for r in runs if r.error]
                    row.agent = errored_agents[-1] if errored_agents else runs[-1].agent
            elif job_type == "policy_ingestion":
                row.agent = "policy_ingestion"
            if create_dlq_row:
                db.add(
                    FailedJob(
                        job_id=row.id,
                        job_type=job_type,
                        target_id=str(target_id),
                        payload_ref=f"{job_type}:{target_id}",
                        error_summary=(error or "Job exhausted retries.")[:1000],
                        attempts=max(1, attempts),
                    )
                )
            db.commit()

    def _process_queue_job(
        self,
        *,
        queue_name: str,
        id_field: str,
        event_prefix: str,
        run_fn: Callable[[UUID], TResult],
        attach_claim_id: bool,
    ) -> tuple[str, TResult | None]:
        """Dequeue and process one job with bounded retries and DLQ routing."""
        envelope = self.queue.dequeue(queue_name)
        if envelope is None:
            return "empty", None

        payload = dict(envelope.get("payload") or {})
        attempts = max(int(envelope.get("attempts", 0)), int(payload.get("_retry_attempt", 0)))
        raw_id = payload.get(id_field)

        try:
            target_id = UUID(str(raw_id))
        except (TypeError, ValueError):
            self.queue.send_to_dlq(
                self.settings.dead_letter_queue,
                envelope,
                error=f"Malformed {id_field} in queued job payload.",
            )
            self._record_worker_event(
                claim_id=None,
                event_type=f"{event_prefix}.processing_failed_dlq",
                payload={"raw_payload": payload, "error": f"Malformed {id_field}"},
            )
            return "dlq", None

        job_type = "claim_processing" if attach_claim_id else "policy_ingestion"
        job_uuid = self._ensure_job_record(
            envelope=envelope,
            payload=payload,
            job_type=job_type,
            target_id=target_id,
        )
        t0 = time.perf_counter()
        audit_claim_id = target_id if attach_claim_id else None
        try:
            res = run_fn(target_id)
            self._finish_job_record(
                job_uuid=job_uuid,
                status="completed",
                latency_ms=(time.perf_counter() - t0) * 1000,
                job_type=job_type,
                target_id=target_id,
            )
            return "processed", res
        except (InvalidStateTransitionError, NotFoundError) as exc:
            logger.info("Skipping %s job %s: %s", event_prefix, target_id, exc.message)
            self._finish_job_record(
                job_uuid=job_uuid,
                status="completed",
                latency_ms=(time.perf_counter() - t0) * 1000,
                job_type=job_type,
                target_id=target_id,
                error=exc.message,
            )
            return "skipped", None
        except TransientProcessingError as exc:
            elapsed = (time.perf_counter() - t0) * 1000
            next_attempt = attempts + 1
            if next_attempt < self.settings.max_job_retries:
                payload["_retry_attempt"] = next_attempt
                payload["job_record_id"] = str(job_uuid)
                retry_job_id = self.queue.enqueue(queue_name, payload)
                self._finish_job_record(
                    job_uuid=job_uuid,
                    status="retrying",
                    latency_ms=elapsed,
                    job_type=job_type,
                    target_id=target_id,
                    error=exc.message,
                )
                self._record_worker_event(
                    claim_id=audit_claim_id,
                    event_type=f"{event_prefix}.processing_retry_scheduled",
                    payload={
                        id_field: str(target_id),
                        "attempt": next_attempt,
                        "max_retries": self.settings.max_job_retries,
                        "retry_job_id": retry_job_id,
                        "job_record_id": str(job_uuid),
                        "error": exc.message,
                    },
                )
                return "requeued", None

            self.queue.send_to_dlq(self.settings.dead_letter_queue, envelope, error=exc.message)
            self._finish_job_record(
                job_uuid=job_uuid,
                status="failed",
                latency_ms=elapsed,
                job_type=job_type,
                target_id=target_id,
                error=exc.message,
                create_dlq_row=True,
                attempts=next_attempt,
            )
            self._record_worker_event(
                claim_id=audit_claim_id,
                event_type=f"{event_prefix}.processing_failed_dlq",
                payload={
                    id_field: str(target_id),
                    "attempts": next_attempt,
                    "job_record_id": str(job_uuid),
                    "error": exc.message,
                },
            )
            return "dlq", None
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000
            logger.exception("Unhandled error processing %s %s", event_prefix, target_id)
            self.queue.send_to_dlq(self.settings.dead_letter_queue, envelope, error=str(exc))
            self._finish_job_record(
                job_uuid=job_uuid,
                status="failed",
                latency_ms=elapsed,
                job_type=job_type,
                target_id=target_id,
                error=str(exc),
                create_dlq_row=True,
                attempts=attempts + 1,
            )
            self._record_worker_event(
                claim_id=audit_claim_id,
                event_type=f"{event_prefix}.processing_failed_dlq",
                payload={
                    id_field: str(target_id),
                    "attempts": attempts + 1,
                    "job_record_id": str(job_uuid),
                    "error": str(exc),
                },
            )
            return "dlq", None

    @staticmethod
    def _drain_with(step_fn: Callable[[], tuple[str, TResult | None]], max_jobs: int) -> dict[str, Any]:
        counts = {"processed": 0, "requeued": 0, "dlq": 0, "skipped": 0}
        results: list[TResult] = []
        for _ in range(max_jobs):
            outcome, result = step_fn()
            if outcome == "empty":
                break
            if outcome == "processed" and result is not None:
                counts["processed"] += 1
                results.append(result)
            elif outcome in counts:
                counts[outcome] += 1
        return {**counts, "results": results}

    def process_next_job(self) -> tuple[str, ClaimProcessingResultOut | None]:
        """Pop and process a single queued claim processing job."""
        return self._process_queue_job(
            queue_name=self.settings.claim_processing_queue,
            id_field="claim_id",
            event_prefix="claim",
            run_fn=self.orchestrator.run_claim,
            attach_claim_id=True,
        )

    def drain_queue(self, max_jobs: int = 50) -> WorkerDrainResultOut:
        """Process up to `max_jobs` queued claim jobs and summarize outcomes."""
        summary = self._drain_with(self.process_next_job, max_jobs)
        return WorkerDrainResultOut(
            processed_count=summary["processed"],
            requeued_count=summary["requeued"],
            dlq_count=summary["dlq"],
            skipped_count=summary["skipped"],
            results=summary["results"],
        )

    def process_next_policy_job(self) -> tuple[str, PolicyIngestionResultOut | None]:
        """Pop and process a single queued policy ingestion job."""
        if self.ingestion_pipeline is None:
            raise RuntimeError("PolicyIngestionPipeline is not configured on ClaimWorker.")
        return self._process_queue_job(
            queue_name=self.settings.policy_ingestion_queue,
            id_field="policy_id",
            event_prefix="policy",
            run_fn=self.ingestion_pipeline.ingest_policy,
            attach_claim_id=False,
        )

    def drain_policy_queue(self, max_jobs: int = 50) -> PolicyWorkerDrainResultOut:
        """Process up to `max_jobs` queued policy ingestion jobs."""
        summary = self._drain_with(self.process_next_policy_job, max_jobs)
        return PolicyWorkerDrainResultOut(
            processed_count=summary["processed"],
            requeued_count=summary["requeued"],
            dlq_count=summary["dlq"],
            skipped_count=summary["skipped"],
            results=summary["results"],
        )

    def recover_stuck_claims(self, *, stale_seconds: int | None = None) -> int:
        """Re-enqueue claims left in `processing` beyond timeout (crash recovery on worker start)."""
        timeout_s = stale_seconds if stale_seconds is not None else self.settings.stuck_claim_timeout_seconds
        cutoff = utcnow() - timedelta(seconds=timeout_s)
        recovered_ids: list[UUID] = []
        with self.session_factory() as db:
            stuck_claims = list(
                db.scalars(
                    select(Claim).where(
                        Claim.status == ClaimStatus.PROCESSING,
                        Claim.updated_at < cutoff,
                    )
                ).all()
            )
            for claim in stuck_claims:
                claim.status = ClaimStatus.SUBMITTED
                rec_job_id = uuid.uuid4()
                db.add(
                    JobRecord(
                        id=rec_job_id,
                        job_type="claim_processing",
                        target_id=str(claim.id),
                        target_label=f"{claim.claim_number} ({claim.vendor_name or 'Pending'})"[:120],
                        status="queued",
                        attempts=0,
                        max_retries=max(1, self.settings.max_job_retries),
                    )
                )
                job_id = self.queue.enqueue(
                    self.settings.claim_processing_queue,
                    {
                        "claim_id": str(claim.id),
                        "submitter_id": str(claim.submitter_id),
                        "crash_recovery": True,
                        "job_record_id": str(rec_job_id),
                    },
                )
                AuditService.record_event(
                    db,
                    event_type="claim.crash_recovery_requeued",
                    actor_type=ActorType.WORKER,
                    claim_id=claim.id,
                    payload={"job_id": job_id, "stale_seconds": timeout_s},
                )
                recovered_ids.append(claim.id)
            if recovered_ids:
                db.commit()

        for cid in recovered_ids:
            emit_workflow_event(
                self.session_factory,
                claim_id=cid,
                stage="reading",
                agents={"validation": "pending", "duplicate": "pending", "policy_rag": "pending"},
                max_retries=max(1, self.settings.max_job_retries),
                message="Recovered stuck processing claim after worker restart.",
            )
        return len(recovered_ids)


def run_worker_forever(poll_interval_seconds: float = 1.0) -> None:
    """CLI polling loop servicing claim processing and policy ingestion queues with crash recovery."""
    from backend.app.factory import build_worker_components

    stop_event = threading.Event()

    def _request_stop(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _request_stop)

    settings = get_settings()
    worker = build_worker_components(settings)
    recovered = worker.recover_stuck_claims()
    logger.info(
        "Docket worker started on queues %s and %s (recovered=%d)",
        settings.claim_processing_queue,
        settings.policy_ingestion_queue,
        recovered,
    )
    try:
        while not stop_event.is_set():
            claim_outcome, _ = worker.process_next_job()
            policy_outcome, _ = worker.process_next_policy_job()
            if claim_outcome == "empty" and policy_outcome == "empty":
                stop_event.wait(poll_interval_seconds)
    finally:
        worker.orchestrator.close()
        logger.info("Docket worker shut down cleanly.")


if __name__ == "__main__":
    run_worker_forever()
