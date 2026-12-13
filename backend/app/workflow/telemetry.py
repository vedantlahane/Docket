"""Workflow event persistence (for SSE replay) and redacted AgentRun trace logging."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.logging import redact_value
from backend.app.core.metrics import (
    AGENT_DURATION_SECONDS,
    AGENT_FAILURES_TOTAL,
    AGENT_RETRIES_TOTAL,
    LLM_COST_INR_TOTAL,
    LLM_TOKENS_TOTAL,
)
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import AgentRun, Claim, WorkflowEvent
from backend.app.schemas.common import ClaimStatus
from backend.app.workflow.models import (
    AgentStage,
    ClaimTraceCamelOut,
    ProcessingAgentsStatusOut,
    ProcessingStatusEventOut,
    TraceStepCamelOut,
)

_WORKFLOW_EVENT_LOCK = threading.Lock()
_PG_WF_EVENT_LOCK_ID = 740119002


def _truncate_preview(raw: Any, *, max_len: int = 280) -> str | None:
    if raw is None:
        return None
    redacted = redact_value(raw, redact_sensitive=True)
    text_val = redacted if isinstance(redacted, str) else json.dumps(redacted, default=str)
    if len(text_val) > max_len:
        return text_val[: max_len - 3] + "..."
    return text_val


def emit_workflow_event(
    session_factory: sessionmaker[Session],
    *,
    claim_id: UUID,
    stage: AgentStage,
    agents: dict[str, str],
    message: str,
    retry_count: int = 0,
    max_retries: int = 3,
    claim_status: ClaimStatus | None = None,
    error: str | None = None,
) -> WorkflowEvent:
    """Persist an ordered SSE workflow event with monotonic per-claim seq."""
    event_model = ProcessingStatusEventOut(
        claimId=str(claim_id),
        stage=stage,
        agents=ProcessingAgentsStatusOut.model_validate(agents),
        retryCount=max(0, retry_count),
        maxRetries=max(1, max_retries),
        message=message,
        claimStatus=claim_status,
        error=error,
    )
    payload = event_model.model_dump(mode="json", exclude_none=True)
    if error is not None or "error" in payload:
        payload["error"] = error

    with _WORKFLOW_EVENT_LOCK, session_factory() as db:
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:lid)"), {"lid": _PG_WF_EVENT_LOCK_ID})
        max_seq = int(
            db.scalar(select(func.max(WorkflowEvent.seq)).where(WorkflowEvent.claim_id == claim_id)) or 0
        )
        ev = WorkflowEvent(
            id=uuid.uuid4(),
            seq=max_seq + 1,
            claim_id=claim_id,
            event_type=stage,
            payload=payload,
            created_at=utcnow(),
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)
        return ev


def record_agent_run(
    session_factory: sessionmaker[Session],
    *,
    claim_id: UUID,
    thread_id: str,
    agent: str,
    tool: str,
    started_at: datetime,
    duration_ms: float,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cost_inr: Decimal = Decimal("0.0000"),
    retries: int = 0,
    error: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    used_fallback: bool = False,
    injected_failure: bool = False,
    parallel_group: str | None = None,
    input_data: Any = None,
    output_data: Any = None,
) -> AgentRun:
    """Insert a persisted per-step trace row into `agent_runs` with secrets redacted."""
    row = AgentRun(
        id=uuid.uuid4(),
        claim_id=claim_id,
        thread_id=thread_id,
        agent=agent,
        tool=tool,
        started_at=ensure_utc(started_at),
        duration_ms=max(0.0, round(float(duration_ms), 2)),
        tokens_in=max(0, int(tokens_in)),
        tokens_out=max(0, int(tokens_out)),
        cost_inr=cost_inr,
        retries=max(0, int(retries)),
        error=_truncate_preview(error, max_len=500) if error else None,
        model=model,
        prompt_version=prompt_version,
        used_fallback=used_fallback,
        injected_failure=injected_failure,
        parallel_group=parallel_group,
        input_preview=_truncate_preview(input_data),
        output_preview=_truncate_preview(output_data),
    )
    with session_factory() as db:
        db.add(row)
        db.commit()
        db.refresh(row)

    status_label = "error" if error else ("fallback" if used_fallback else "success")
    AGENT_DURATION_SECONDS.labels(agent=agent, status=status_label).observe(
        max(0.0, float(duration_ms)) / 1000.0
    )
    if retries > 0:
        AGENT_RETRIES_TOTAL.labels(
            agent=agent,
            reason="fallback" if used_fallback else "transient",
        ).inc(int(retries))
    if error:
        AGENT_FAILURES_TOTAL.labels(
            agent=agent,
            error_type="injected" if injected_failure else "execution",
        ).inc()
    if tokens_in > 0 or tokens_out > 0 or float(cost_inr) > 0:
        model_label = model or "fallback"
        if tokens_in > 0:
            LLM_TOKENS_TOTAL.labels(model=model_label, direction="in").inc(int(tokens_in))
        if tokens_out > 0:
            LLM_TOKENS_TOTAL.labels(model=model_label, direction="out").inc(int(tokens_out))
        if float(cost_inr) > 0:
            LLM_COST_INR_TOTAL.labels(model=model_label).inc(float(cost_inr))

    return row


def get_claim_trace(
    db: Session,
    *,
    claim: Claim,
    include_previews: bool,
) -> ClaimTraceCamelOut:
    """Return structured ClaimTrace response from `agent_runs` for the claim's latest thread."""
    thread_id = claim.checkpoint_thread_id
    if not thread_id:
        latest = db.scalar(
            select(AgentRun.thread_id)
            .where(AgentRun.claim_id == claim.id)
            .order_by(AgentRun.started_at.desc())
            .limit(1)
        )
        thread_id = latest or f"thread-{str(claim.id)[:8]}"

    runs = list(
        db.scalars(
            select(AgentRun)
            .where(AgentRun.claim_id == claim.id, AgentRun.thread_id == thread_id)
            .order_by(AgentRun.started_at.asc(), AgentRun.created_at.asc())
        ).all()
    )

    steps = [
        TraceStepCamelOut(
            id=str(run.id),
            agent=run.agent,
            tool=run.tool,
            startedAt=ensure_utc(run.started_at).isoformat(),
            durationMs=float(run.duration_ms),
            tokensIn=int(run.tokens_in),
            tokensOut=int(run.tokens_out),
            retries=int(run.retries),
            error=run.error,
            model=run.model,
            usedFallback=bool(run.used_fallback),
            parallelGroup=run.parallel_group,
            inputPreview=run.input_preview if include_previews else None,
            outputPreview=run.output_preview if include_previews else None,
        )
        for run in runs
    ]

    total_duration_ms = round(sum(s.durationMs for s in steps), 2)
    total_tokens = sum(s.tokensIn + s.tokensOut for s in steps)
    total_cost_inr = round(float(sum((run.cost_inr for run in runs), Decimal("0.0000"))), 4)

    return ClaimTraceCamelOut(
        claimId=str(claim.id),
        threadId=thread_id,
        totalDurationMs=total_duration_ms,
        totalTokens=total_tokens,
        totalCostInr=total_cost_inr,
        steps=steps,
    )
