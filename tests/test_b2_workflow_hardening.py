"""Comprehensive tests for B2 workflow hardening: router, interrupt/resume, barrier, trace, SSE, and crash recovery."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from backend.app.adapters.ocr import OcrExtractionResult
from backend.app.core.config import Settings
from backend.app.core.exceptions import TransientProcessingError
from backend.app.db.base import utcnow
from backend.app.db.models import Claim, ExtractedField
from backend.app.factory import create_app
from backend.app.schemas.common import AgentType, ClaimStatus, FindingSeverity, RiskLevel
from backend.app.workflow.models import AgentFailure, RoutingContext
from backend.app.workflow.router import evaluate_routing_table


def _parse_sse_frames(raw_text: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    cur_id: str | None = None
    data_lines: list[str] = []
    for line in raw_text.splitlines():
        if line == "":
            if data_lines:
                frames.append({"id": cur_id, "data": json.loads("\n".join(data_lines))})
                cur_id = None
                data_lines = []
        elif line.startswith("id:"):
            cur_id = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].strip())
    if data_lines:
        frames.append({"id": cur_id, "data": json.loads("\n".join(data_lines))})
    return frames


@pytest.mark.parametrize(
    (
        "name",
        "ctx",
        "expected_status",
        "expected_risk",
        "expected_action",
        "expected_rule",
        "expected_degraded",
    ),
    [
        (
            "critical_duplicate_beats_all",
            RoutingContext(
                total_amount=Decimal("50.00"),
                currency="USD",
                confidence_score=0.95,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                findings=[{"severity": FindingSeverity.CRITICAL.value, "rule_code": "EXACT_DUPLICATE_CLAIM"}],
                llm_recommended_status=ClaimStatus.COMPLIANT,
            ),
            ClaimStatus.ESCALATED,
            RiskLevel.CRITICAL,
            "escalate",
            "R1_CRITICAL_OR_EXACT_DUPLICATE",
            False,
        ),
        (
            "deterministic_rule_conflict_escalates",
            RoutingContext(
                total_amount=Decimal("200.00"),
                currency="USD",
                confidence_score=0.95,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                has_rule_conflict=True,
                llm_recommended_status=ClaimStatus.COMPLIANT,
            ),
            ClaimStatus.ESCALATED,
            RiskLevel.HIGH,
            "escalate",
            "R2_RULE_CONFLICT",
            False,
        ),
        (
            "agent_failure_routes_degraded_escalation",
            RoutingContext(
                total_amount=Decimal("100.00"),
                currency="USD",
                confidence_score=0.95,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                agent_failures=[
                    AgentFailure(agent=AgentType.POLICY_RAG, error_type="RuntimeError", message="boom")
                ],
                llm_recommended_status=ClaimStatus.COMPLIANT,
            ),
            ClaimStatus.ESCALATED,
            RiskLevel.HIGH,
            "escalate",
            "R3_AGENT_FAILURE_DEGRADED",
            True,
        ),
        (
            "high_amount_approval_matrix_escalates",
            RoutingContext(
                total_amount=Decimal("7500.00"),
                currency="USD",
                confidence_score=0.95,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                llm_recommended_status=ClaimStatus.COMPLIANT,
            ),
            ClaimStatus.ESCALATED,
            RiskLevel.HIGH,
            "escalate",
            "R4_HIGH_AMOUNT_APPROVAL_MATRIX",
            False,
        ),
        (
            "admin_approval_rule_violation_escalates",
            RoutingContext(
                total_amount=Decimal("400.00"),
                currency="USD",
                confidence_score=0.95,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                findings=[
                    {
                        "severity": FindingSeverity.VIOLATION.value,
                        "rule_code": "EXEC_ONLY",
                        "structured_output": {"approval_role_required": "admin"},
                    }
                ],
            ),
            ClaimStatus.ESCALATED,
            RiskLevel.HIGH,
            "escalate",
            "R4_HIGH_AMOUNT_APPROVAL_MATRIX",
            False,
        ),
        (
            "violation_routes_non_compliant",
            RoutingContext(
                total_amount=Decimal("450.00"),
                currency="USD",
                confidence_score=0.95,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                findings=[{"severity": FindingSeverity.VIOLATION.value, "rule_code": "LODGING_MAX_300"}],
                llm_recommended_status=ClaimStatus.COMPLIANT,
            ),
            ClaimStatus.NON_COMPLIANT,
            RiskLevel.MEDIUM,
            "reject",
            "R5_POLICY_OR_MATH_VIOLATION",
            False,
        ),
        (
            "low_confidence_routes_needs_information",
            RoutingContext(
                total_amount=Decimal("90.00"),
                currency="USD",
                confidence_score=0.42,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                findings=[],
            ),
            ClaimStatus.NEEDS_INFORMATION,
            RiskLevel.MEDIUM,
            "request_clarification",
            "R6_LOW_CONFIDENCE_OR_WARNING",
            False,
        ),
        (
            "clean_claim_routes_compliant",
            RoutingContext(
                total_amount=Decimal("90.00"),
                currency="USD",
                confidence_score=0.92,
                min_ocr_confidence=0.5,
                escalation_amount_threshold=Decimal("5000.00"),
                findings=[{"severity": FindingSeverity.INFO.value, "rule_code": "POLICY_RAG_COMPLIANT"}],
            ),
            ClaimStatus.COMPLIANT,
            RiskLevel.LOW,
            "approve",
            "R7_ALL_CHECKS_PASSED",
            False,
        ),
    ],
)
def test_deterministic_routing_table_rules(
    name: str,
    ctx: RoutingContext,
    expected_status: ClaimStatus,
    expected_risk: RiskLevel,
    expected_action: str,
    expected_rule: str,
    expected_degraded: bool,
) -> None:
    decision = evaluate_routing_table(ctx)
    assert decision.status == expected_status, name
    assert decision.risk_level == expected_risk, name
    assert decision.recommended_action == expected_action, name
    assert decision.matched_rule_id == expected_rule, name
    assert decision.degraded is expected_degraded, name


def test_quality_gate_interrupt_and_resume_skips_ocr_reexecution(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    ocr_calls = 0
    orig_ocr = app.state.orchestrator.runtime.ocr

    class _CountingOcr:
        def extract_document(self, *, filename: str, content_type: str, data: bytes) -> OcrExtractionResult:
            nonlocal ocr_calls
            ocr_calls += 1
            return OcrExtractionResult(
                raw_text="unreadable scan",
                confidence=0.25,
                extracted_fields={},
                engine="counting-fake-ocr",
            )

    app.state.orchestrator.runtime.ocr = _CountingOcr()
    try:
        claim_resp = client.post(
            "/api/v1/claims",
            headers=employee_headers,
            json={
                "currency": "USD",
                "total_amount": "0.00",
                "category": "lodging",
                "enqueue_processing": False,
            },
        )
        assert claim_resp.status_code == 201
        claim_id = claim_resp.json()["id"]

        upload = client.post(
            f"/api/v1/claims/{claim_id}/documents",
            headers=employee_headers,
            files={"file": ("scan.png", b"\x89PNG\r\n\x1a\nbad", "image/png")},
        )
        assert upload.status_code == 201

        proc1 = client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers)
        assert proc1.status_code == 200
        assert proc1.json()["status"] == "needs_manual_correction"
        assert proc1.json()["passed_quality_gate"] is False
        assert ocr_calls == 1
        assert app.state.orchestrator.has_pending_interrupt(proc1.json()["checkpoint_thread_id"]) is True

        # Empty resume rejected cleanly
        bad_resume = client.post(
            f"/api/v1/claims/{claim_id}/resume",
            headers=employee_headers,
            json={"requeueProcessing": True},
        )
        assert bad_resume.status_code == 422

        # Manual field correction & immediate resume must NOT re-run OCR
        resumed = client.post(
            f"/api/v1/claims/{claim_id}/resume",
            headers=employee_headers,
            json={
                "vendorName": "Hilton Garden Inn",
                "invoiceNumber": "HGI-500",
                "invoiceDate": "2026-12-05",
                "subtotal": "150.00",
                "taxAmount": "15.00",
                "totalAmount": "165.00",
                "notes": "Filled missing invoice details",
                "requeueProcessing": True,
            },
        )
        assert resumed.status_code == 200, resumed.text
        detail = resumed.json()
        assert ocr_calls == 1
        assert detail["passedQualityGate"] is True
        assert detail["status"] == "compliant"
        assert detail["vendorName"] == "Hilton Garden Inn"

        with app.state.session_factory() as db:
            ef = db.scalar(
                select(ExtractedField).where(
                    ExtractedField.claim_id == UUID(claim_id),
                    ExtractedField.field_key == "vendor_name",
                )
            )
            assert ef is not None
            assert ef.source == "manual"
            assert ef.confidence == 1.0

        # Reviewer trace includes full steps from initial run + resumed continuation
        trace_resp = client.get(f"/api/v1/claims/{claim_id}/trace", headers=reviewer_headers)
        assert trace_resp.status_code == 200
        tools = [s["tool"] for s in trace_resp.json()["steps"]]
        assert tools.count("ocr_extract") == 1
        assert "parallel_barrier" in tools
        assert "deterministic_router" in tools
    finally:
        app.state.orchestrator.runtime.ocr = orig_ocr


def test_parallel_agent_retry_and_failure_degrades_gracefully_without_losing_siblings(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dup_calls = 0

    def _flaky_duplicate(db, *, claim_ctx):
        nonlocal dup_calls
        dup_calls += 1
        if dup_calls == 1:
            raise TransientProcessingError("Transient fingerprint lookup glitch")
        return []

    def _failing_policy_rag(*args, **kwargs):
        raise RuntimeError("Simulated permanent policy RAG crash")

    monkeypatch.setattr("backend.app.workflow.graph.run_duplicate_agent", _flaky_duplicate)
    monkeypatch.setattr("backend.app.workflow.graph.run_policy_rag_agent", _failing_policy_rag)

    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Delta Airlines",
            "invoice_number": "DL-990",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "200.00",
            "tax_amount": "50.00",  # 200 + 50 != 300 -> validation agent catches math mismatch!
            "total_amount": "300.00",
            "category": "travel",
            "enqueue_processing": False,
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    proc = client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers)
    assert proc.status_code == 200, proc.text
    assert proc.json()["status"] == "escalated"
    assert proc.json()["risk_level"] == "high"
    assert dup_calls == 2

    findings = client.get(f"/api/v1/claims/{claim_id}/findings", headers=reviewer_headers).json()
    rule_codes = {f["rule_code"] for f in findings}
    assert "TOTAL_RECALCULATION_MISMATCH" in rule_codes
    assert "AGENT_EXECUTION_DEGRADED" in rule_codes

    # Employee sees trace without raw input/output previews; Reviewer sees redacted previews
    emp_trace = client.get(f"/api/v1/claims/{claim_id}/trace", headers=employee_headers).json()
    rev_trace = client.get(f"/api/v1/claims/{claim_id}/trace", headers=reviewer_headers).json()

    assert all(step["inputPreview"] is None and step["outputPreview"] is None for step in emp_trace["steps"])
    steps_by_agent = {s["agent"]: s for s in rev_trace["steps"]}
    assert steps_by_agent["duplicate"]["retries"] == 1
    assert steps_by_agent["duplicate"]["parallelGroup"] == "parallel_checks"
    assert steps_by_agent["policy_rag"]["usedFallback"] is True
    assert "Simulated permanent policy RAG crash" in (steps_by_agent["policy_rag"]["error"] or "")
    assert steps_by_agent["policy_rag"]["inputPreview"] is not None


def test_sse_stream_emits_ordered_events_and_supports_last_event_id_replay(
    client: TestClient,
    employee_headers: dict[str, str],
) -> None:
    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "SSE Cafe",
            "invoice_number": "SSE-1",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "20.00",
            "tax_amount": "2.00",
            "total_amount": "22.00",
            "category": "meals",
            "enqueue_processing": False,
        },
    )
    claim_id = claim_resp.json()["id"]
    assert client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers).status_code == 200

    # Full stream replay from beginning
    stream_resp = client.get(f"/api/v1/claims/{claim_id}/stream", headers=employee_headers)
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]

    frames = _parse_sse_frames(stream_resp.text)
    assert len(frames) >= 4
    stages = [f["data"]["stage"] for f in frames]
    assert stages[0] == "reading"
    assert "checking" in stages
    assert "deciding" in stages
    assert stages[-1] == "done"
    assert frames[-1]["data"]["claimStatus"] == "compliant"

    # Incremental replay via Last-Event-ID returns strictly higher event IDs
    mid_id = frames[1]["id"]
    assert mid_id is not None
    replay_resp = client.get(
        f"/api/v1/claims/{claim_id}/stream",
        headers={**employee_headers, "Last-Event-ID": str(mid_id)},
    )
    assert replay_resp.status_code == 200
    replay_frames = _parse_sse_frames(replay_resp.text)
    assert len(replay_frames) == len(frames) - 2
    assert all(int(f["id"]) > int(mid_id) for f in replay_frames)


def test_worker_crash_recovery_requeues_stale_processing_claims(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            app_env="test",
            database_url=f"sqlite:///{(tmp_path / 'crash_recovery.db').as_posix()}",
            local_storage_dir=tmp_path / "s3",
            faiss_index_path=tmp_path / "faiss" / "policies.index",
            llm_provider="fallback",
            stuck_claim_timeout_seconds=60,
        )
    )
    with TestClient(app) as tc:
        tc.post(
            "/api/v1/auth/register",
            json={"email": "crash@example.com", "full_name": "Crash User", "password": "Password123!"},
        )
        token = tc.post(
            "/api/v1/auth/login",
            json={"email": "crash@example.com", "password": "Password123!"},
        ).json()["access_token"]
        hdrs = {"Authorization": f"Bearer {token}"}
        created = tc.post(
            "/api/v1/claims",
            headers=hdrs,
            json={
                "vendor_name": "Recovery Inn",
                "invoice_number": "REC-1",
                "invoice_date": "2026-12-01",
                "currency": "USD",
                "subtotal": "80.00",
                "tax_amount": "8.00",
                "total_amount": "88.00",
                "category": "lodging",
                "enqueue_processing": False,
            },
        ).json()
        claim_id = UUID(created["id"])

        # Simulate mid-flight worker crash leaving claim stuck in `processing` 10 minutes ago
        stale_ts = utcnow() - timedelta(minutes=10)
        with app.state.session_factory() as db:
            db.execute(
                update(Claim)
                .where(Claim.id == claim_id)
                .values(status=ClaimStatus.PROCESSING, updated_at=stale_ts)
            )
            db.commit()

        recovered = app.state.worker.recover_stuck_claims()
        assert recovered == 1

        drain = app.state.worker.drain_queue()
        assert drain.processed_count == 1
        assert drain.results[0].status == ClaimStatus.COMPLIANT
