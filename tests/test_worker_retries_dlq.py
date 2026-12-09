"""Tests for background worker bounded retries, dead-letter queue handling, and skipping."""

from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.exceptions import TransientProcessingError
from backend.app.worker.runner import ClaimWorker


def _submit_claim(client: TestClient, headers: dict[str, str]) -> str:
    resp = client.post(
        "/api/v1/claims",
        headers=headers,
        json={
            "vendor_name": "United Airlines",
            "invoice_number": "UA-555",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "300.00",
            "tax_amount": "30.00",
            "total_amount": "330.00",
            "category": "airfare",
            "enqueue_processing": True,
        },
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_worker_retries_transient_errors_then_succeeds(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    claim_id = _submit_claim(client, employee_headers)
    real_orchestrator = app.state.orchestrator
    attempts_seen = {"count": 0}

    class _FlakyOrchestrator:
        def run_claim(self, cid: UUID):
            attempts_seen["count"] += 1
            if attempts_seen["count"] < 3:
                raise TransientProcessingError("Temporary LLM rate limit")
            return real_orchestrator.run_claim(cid)

    worker = ClaimWorker(
        settings=app.state.settings,
        session_factory=app.state.session_factory,
        queue=app.state.queue,
        orchestrator=_FlakyOrchestrator(),  # type: ignore[arg-type]
    )

    assert worker.process_next_job()[0] == "requeued"
    assert worker.process_next_job()[0] == "requeued"
    outcome, result = worker.process_next_job()
    assert outcome == "processed"
    assert result is not None
    assert result.status.value == "compliant"
    assert app.state.queue.queue_depth(app.state.settings.dead_letter_queue) == 0

    retry_events = client.get(
        f"/api/v1/audit/events?claim_id={claim_id}&event_type=claim.processing_retry_scheduled",
        headers=reviewer_headers,
    ).json()
    assert len(retry_events) == 2


def test_worker_routes_exhausted_and_malformed_jobs_to_dlq(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    claim_id = _submit_claim(client, employee_headers)

    class _AlwaysFailingOrchestrator:
        def run_claim(self, cid: UUID):
            del cid
            raise TransientProcessingError("Downstream outage")

    worker = ClaimWorker(
        settings=app.state.settings,
        session_factory=app.state.session_factory,
        queue=app.state.queue,
        orchestrator=_AlwaysFailingOrchestrator(),  # type: ignore[arg-type]
    )

    # max_job_retries defaults to 3 -> 2 requeues + 3rd attempt moves to DLQ
    drain = worker.drain_queue(max_jobs=10)
    assert drain.requeued_count == 2
    assert drain.dlq_count == 1
    assert app.state.queue.queue_depth(app.state.settings.dead_letter_queue) == 1

    dlq_events = client.get(
        f"/api/v1/audit/events?claim_id={claim_id}&event_type=claim.processing_failed_dlq",
        headers=reviewer_headers,
    ).json()
    assert len(dlq_events) == 1

    # Malformed job payload goes straight to DLQ; missing claim is skipped
    app.state.queue.enqueue(app.state.settings.claim_processing_queue, {"claim_id": "not-a-uuid"})
    assert worker.process_next_job()[0] == "dlq"
    assert app.state.queue.queue_depth(app.state.settings.dead_letter_queue) == 2
