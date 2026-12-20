"""Insights KPI aggregation and benchmark evaluation runner service."""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config_engine.constants import DEFAULT_TENANT_ID
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import (
    AgentFinding,
    AgentRun,
    Claim,
    DuplicateMatch,
    EvaluationCase,
    EvaluationRun,
    ReviewDecision,
    User,
)
from backend.app.schemas.common import ActorType, ClaimStatus, ReviewAction
from backend.app.schemas.insights import (
    EvalRunCamelOut,
    EvalRunStatus,
    FlaggedSeriesPointOut,
    InsightsMetricsOut,
    InsightsSnapshotCamelOut,
)
from backend.app.services.audit_service import AuditService
from eval.runner import run_benchmark_evaluation

_FLAGGED_STATUSES: frozenset[ClaimStatus] = frozenset(
    {
        ClaimStatus.NEEDS_INFORMATION,
        ClaimStatus.NON_COMPLIANT,
        ClaimStatus.ESCALATED,
        ClaimStatus.REJECTED,
        ClaimStatus.NEEDS_MANUAL_CORRECTION,
        ClaimStatus.CLARIFICATION_REQUESTED,
    }
)
_VALID_EVAL_STATUSES: frozenset[str] = frozenset({"idle", "running", "completed", "failed"})


def _clamp_rate(val: float) -> float:
    return round(min(1.0, max(0.0, float(val))), 4)


def _eval_to_camel(row: EvaluationRun) -> EvalRunCamelOut:
    raw_status = row.status if row.status in _VALID_EVAL_STATUSES else "failed"
    eval_status: EvalRunStatus = raw_status  # type: ignore[assignment]
    return EvalRunCamelOut(
        id=str(row.id),
        datasetName=row.dataset_name,
        runDate=ensure_utc(row.run_date).isoformat(),
        duplicatePrecision=_clamp_rate(row.duplicate_precision),
        duplicateRecall=_clamp_rate(row.duplicate_recall),
        routingAccuracy=_clamp_rate(row.routing_accuracy),
        medianLatencySec=max(0.0, round(float(row.median_latency_sec or 0.0), 4)),
        costPerClaimInr=max(0.0, round(float(row.cost_per_claim_inr or 0.0), 4)),
        status=eval_status,
        progressPercent=min(100.0, max(0.0, round(float(row.progress_percent or 0.0), 2))),
    )


class InsightsService:
    """Computes live audit KPIs (excluding injected chaos traces) and executes evaluations."""

    @staticmethod
    def get_snapshot(db: Session, *, tenant_id: UUID | None = None) -> InsightsSnapshotCamelOut:
        """Return live audit metrics, daily flagged time series, and latest evaluation run."""
        claim_stmt = select(Claim).order_by(Claim.created_at.asc())
        if tenant_id is not None:
            claim_stmt = claim_stmt.where(Claim.tenant_id == tenant_id)
        all_claims = list(db.scalars(claim_stmt).all())
        claim_ids_set = {c.id for c in all_claims}
        audited_claims = [c for c in all_claims if c.status != ClaimStatus.SUBMITTED]
        claims_audited = len(audited_claims)
        flagged_count = sum(1 for c in audited_claims if c.status in _FLAGGED_STATUSES)
        flagged_rate = _clamp_rate(flagged_count / claims_audited) if claims_audited > 0 else 0.0

        # Duplicates caught (unique claim IDs flagged via DuplicateMatch or duplicate AgentFinding)
        if tenant_id is not None and not claim_ids_set:
            dup_claim_ids: set[UUID] = set()
        else:
            dup_match_stmt = select(DuplicateMatch.claim_id)
            dup_find_stmt = select(AgentFinding.claim_id).where(
                AgentFinding.rule_code.in_(["EXACT_DUPLICATE_CLAIM", "FUZZY_DUPLICATE_CANDIDATE"])
            )
            if tenant_id is not None:
                dup_match_stmt = dup_match_stmt.where(DuplicateMatch.claim_id.in_(claim_ids_set))
                dup_find_stmt = dup_find_stmt.where(AgentFinding.claim_id.in_(claim_ids_set))
            dup_claim_ids = set(db.scalars(dup_match_stmt).all())
            dup_claim_ids.update(db.scalars(dup_find_stmt).all())
        duplicates_caught = len(dup_claim_ids)

        # Human agreement with AI route on terminal Approve/Reject decisions
        dec_stmt = (
            select(ReviewDecision)
            .where(ReviewDecision.action.in_([ReviewAction.APPROVE, ReviewAction.REJECT]))
            .order_by(ReviewDecision.created_at.desc())
        )
        if tenant_id is not None:
            dec_stmt = (
                dec_stmt.where(ReviewDecision.claim_id.in_(claim_ids_set))
                if claim_ids_set
                else dec_stmt.where(ReviewDecision.id.is_(None))
            )
        decisions = list(db.scalars(dec_stmt).all())
        seen_decided_claims: set[UUID] = set()
        decided_total = 0
        agreed_total = 0
        for dec in decisions:
            if dec.claim_id in seen_decided_claims:
                continue
            seen_decided_claims.add(dec.claim_id)
            decided_total += 1
            if (
                dec.action == ReviewAction.APPROVE
                and dec.previous_status
                in {
                    ClaimStatus.COMPLIANT,
                    ClaimStatus.NEEDS_INFORMATION,
                    ClaimStatus.CLARIFICATION_REQUESTED,
                }
                or dec.action == ReviewAction.REJECT
                and dec.previous_status
                in {
                    ClaimStatus.NON_COMPLIANT,
                    ClaimStatus.ESCALATED,
                    ClaimStatus.NEEDS_INFORMATION,
                }
            ):
                agreed_total += 1
        human_agreement_rate = _clamp_rate(agreed_total / decided_total) if decided_total > 0 else 0.0

        # Per-claim latency & cost strictly excluding claims touched by injected chaos traces
        inj_stmt = select(AgentRun.claim_id).where(AgentRun.injected_failure.is_(True))
        run_stmt = select(AgentRun).where(AgentRun.injected_failure.is_(False))
        if tenant_id is not None:
            if claim_ids_set:
                inj_stmt = inj_stmt.where(AgentRun.claim_id.in_(claim_ids_set))
                run_stmt = run_stmt.where(AgentRun.claim_id.in_(claim_ids_set))
            else:
                inj_stmt = inj_stmt.where(AgentRun.id.is_(None))
                run_stmt = run_stmt.where(AgentRun.id.is_(None))
        injected_claim_ids = set(db.scalars(inj_stmt).all())
        runs = [r for r in db.scalars(run_stmt).all() if r.claim_id not in injected_claim_ids]
        latency_by_claim: dict[UUID, float] = defaultdict(float)
        cost_by_claim: dict[UUID, float] = defaultdict(float)
        for r in runs:
            latency_by_claim[r.claim_id] += float(r.duration_ms or 0.0)
            cost_by_claim[r.claim_id] += float(r.cost_inr or 0.0)

        median_latency_sec = (
            round(statistics.median(latency_by_claim.values()) / 1000.0, 4) if latency_by_claim else 0.0
        )
        cost_per_claim_inr = round(statistics.fmean(cost_by_claim.values()), 4) if cost_by_claim else 0.0

        # Flagged time series grouped by UTC creation date
        daily_totals: dict[str, int] = defaultdict(int)
        daily_flagged: dict[str, int] = defaultdict(int)
        for c in all_claims:
            day_str = ensure_utc(c.created_at).date().isoformat()
            daily_totals[day_str] += 1
            if c.status in _FLAGGED_STATUSES:
                daily_flagged[day_str] += 1

        flagged_series = [
            FlaggedSeriesPointOut(
                date=day_str,
                flaggedRate=_clamp_rate(daily_flagged[day_str] / daily_totals[day_str]),
                totalClaims=daily_totals[day_str],
            )
            for day_str in sorted(daily_totals.keys())
        ]

        eval_stmt = (
            select(EvaluationRun)
            .order_by(EvaluationRun.run_date.desc(), EvaluationRun.created_at.desc())
            .limit(1)
        )
        if tenant_id is not None:
            eval_stmt = eval_stmt.where(EvaluationRun.tenant_id == tenant_id)
        latest_row = db.scalar(eval_stmt)
        if latest_row is not None:
            latest_eval = _eval_to_camel(latest_row)
        else:
            latest_eval = EvalRunCamelOut(
                id="none",
                datasetName="docket_synthetic_v1",
                runDate=utcnow().isoformat(),
                duplicatePrecision=0.0,
                duplicateRecall=0.0,
                routingAccuracy=0.0,
                medianLatencySec=0.0,
                costPerClaimInr=0.0,
                status="idle",
                progressPercent=0.0,
            )

        return InsightsSnapshotCamelOut(
            metrics=InsightsMetricsOut(
                claimsAudited=claims_audited,
                flaggedRate=flagged_rate,
                duplicatesCaught=duplicates_caught,
                humanAgreementRate=human_agreement_rate,
                medianLatencySec=max(0.0, median_latency_sec),
                costPerClaimInr=max(0.0, cost_per_claim_inr),
                flaggedSeries=flagged_series,
            ),
            latestEval=latest_eval,
        )

    @staticmethod
    def trigger_evaluation_run(
        db: Session,
        *,
        actor: User,
        dataset_name: str | None = None,
    ) -> EvalRunCamelOut:
        """Execute labeled benchmark evaluation and persist EvaluationRun + EvaluationCase rows."""
        resolved_name = (dataset_name or "docket_synthetic_v1_ci").strip() or "docket_synthetic_v1_ci"
        is_full = resolved_name.lower() in {"v1", "dataset_v1", "full"} or "200" in resolved_name
        case_count = 204 if is_full else 24

        run_row = EvaluationRun(
            id=uuid.uuid4(),
            tenant_id=actor.tenant_id or DEFAULT_TENANT_ID,
            dataset_name=resolved_name,
            dataset_version="v1",
            status="running",
            progress_percent=10.0,
            run_date=utcnow(),
        )
        db.add(run_row)
        db.commit()
        db.refresh(run_row)

        try:
            report = run_benchmark_evaluation(
                count=case_count,
                seed=42,
                dataset_name=resolved_name,
                include_chaos_probe=True,
            )
            run_row.git_sha = report.git_sha
            run_row.status = "completed"
            run_row.progress_percent = 100.0
            run_row.duplicate_precision = report.duplicate_precision
            run_row.duplicate_recall = report.duplicate_recall
            run_row.routing_accuracy = report.routing_accuracy
            run_row.median_latency_sec = report.median_latency_sec
            run_row.p95_latency_sec = report.p95_latency_sec
            run_row.cost_per_claim_inr = report.cost_per_claim_inr
            metrics_payload: dict[str, Any] = {
                "case_count": report.case_count,
                "duplicate_f1": report.duplicate_f1,
                "validation_precision": report.validation_precision,
                "validation_recall": report.validation_recall,
                "validation_f1": report.validation_f1,
                "policy_violation_f1": report.policy_violation_f1,
                "ocr_exact_accuracy": report.ocr_exact_accuracy,
                "ocr_fuzzy_accuracy": report.ocr_fuzzy_accuracy,
                "retrieval_hit_at_5": report.retrieval_hit_at_5,
                "retrieval_mrr": report.retrieval_mrr,
                "citation_validity_rate": report.citation_validity_rate,
                "hallucination_rate": report.hallucination_rate,
                "injection_resistance_rate": report.injection_resistance_rate,
                "fallback_rate": report.fallback_rate,
                "retry_rate": report.retry_rate,
                "transient_failure_recovery_rate": report.transient_failure_recovery_rate,
                "confusion_matrix": report.confusion_matrix,
                "targets_vs_achieved": [t.model_dump(mode="json") for t in report.targets_vs_achieved],
                "baselines": [b.model_dump(mode="json") for b in report.baselines],
            }
            run_row.metrics_json = metrics_payload
            run_row.run_date = utcnow()

            for c_detail in report.case_results:
                db.add(
                    EvaluationCase(
                        run_id=run_row.id,
                        case_key=c_detail.case_id,
                        expected_route=c_detail.expected_route,
                        predicted_route=c_detail.predicted_route,
                        passed=c_detail.passed,
                        latency_ms=c_detail.latency_ms,
                        cost_inr=Decimal(str(c_detail.cost_inr)).quantize(Decimal("0.0001")),
                        details_json=c_detail.model_dump(mode="json"),
                    )
                )

            AuditService.record_event(
                db,
                event_type="evaluation.run_completed",
                actor_type=ActorType.USER,
                actor_id=actor.id,
                payload={
                    "evaluation_run_id": str(run_row.id),
                    "dataset_name": resolved_name,
                    "case_count": report.case_count,
                    "routing_accuracy": report.routing_accuracy,
                    "duplicate_precision": report.duplicate_precision,
                    "duplicate_recall": report.duplicate_recall,
                },
            )
            db.commit()
            db.refresh(run_row)
            return _eval_to_camel(run_row)
        except Exception as exc:
            run_row.status = "failed"
            run_row.progress_percent = 100.0
            run_row.metrics_json = {"error": str(exc)[:500]}
            db.commit()
            raise
