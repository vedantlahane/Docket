"""Comprehensive tests for Milestone B6: Evaluation harness, baselines, chaos, DLQ jobs & /insights."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import select

from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthorizationError, TransientProcessingError
from backend.app.db.models import AgentRun, EvaluationCase, EvaluationRun, FailedJob, User
from backend.app.schemas.ops import FailureSimulationConfigIn
from backend.app.services.chaos_service import ChaosService
from eval.run import main as eval_cli_main
from eval.runner import check_ci_regression_gate, run_benchmark_evaluation

_CONTRACTS_PATH = Path(__file__).resolve().parent.parent / "contracts" / "frontend-schemas.json"


def _contracts() -> dict[str, Any]:
    return dict(json.loads(_CONTRACTS_PATH.read_text(encoding="utf-8")))


def test_chaos_failure_simulation_retries_fallback_and_excludes_injected_metrics(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    contracts = _contracts()
    sim_ep = contracts["gapEndpoints"]["PUT /api/v1/ops/failure-simulation"]

    # Default state is disabled
    init_sim = client.get("/api/v1/ops/failure-simulation", headers=admin_headers)
    assert init_sim.status_code == 200
    assert init_sim.json()["enabled"] is False

    # Enable transient failure injection on policy_rag agent
    enable_payload = {"enabled": True, "agent": "policy_rag", "mode": "transient"}
    Draft202012Validator(sim_ep["requestSchema"]).validate(enable_payload)
    upd = client.put("/api/v1/ops/failure-simulation", headers=admin_headers, json=enable_payload)
    assert upd.status_code == 200
    assert upd.json() == enable_payload
    Draft202012Validator(sim_ep["responseSchema"]).validate(upd.json())

    # Process claim while chaos is active: must retry cleanly, complete in degraded state, and tag trace
    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Chaos Bistro",
            "invoice_number": "CH-100",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "30.00",
            "tax_amount": "3.00",
            "total_amount": "33.00",
            "category": "meals",
            "enqueue_processing": False,
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["id"]

    proc = client.post(f"/api/v1/claims/{claim_id}/process", headers=employee_headers)
    assert proc.status_code == 200, proc.text
    # Parallel failure degraded routes to escalated/human review rather than crashing or hanging
    assert proc.json()["status"] in {"escalated", "needs_information"}

    trace = client.get(f"/api/v1/claims/{claim_id}/trace", headers=reviewer_headers)
    assert trace.status_code == 200
    rag_steps = [s for s in trace.json()["steps"] if s["agent"] == "policy_rag"]
    assert rag_steps
    assert rag_steps[0]["usedFallback"] is True
    assert rag_steps[0]["retries"] >= 1
    assert rag_steps[0]["error"] is not None
    with app.state.session_factory() as db:
        rag_runs = list(
            db.scalars(
                select(AgentRun).where(
                    AgentRun.claim_id == UUID(claim_id),
                    AgentRun.agent == "policy_rag",
                )
            ).all()
        )
        assert rag_runs and all(r.injected_failure is True for r in rag_runs)

    # Inject http_500 on synthesis agent -> safe deterministic router fallback completes cleanly
    assert (
        client.put(
            "/api/v1/ops/failure-simulation",
            headers=admin_headers,
            json={"enabled": True, "agent": "synthesis", "mode": "http_500"},
        ).status_code
        == 200
    )
    claim2_id = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Synthesis Chaos Cafe",
            "invoice_number": "CH-101",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "25.00",
            "tax_amount": "2.50",
            "total_amount": "27.50",
            "category": "meals",
            "enqueue_processing": False,
        },
    ).json()["id"]
    proc2 = client.post(f"/api/v1/claims/{claim2_id}/process", headers=employee_headers)
    assert proc2.status_code == 200
    trace2 = client.get(f"/api/v1/claims/{claim2_id}/trace", headers=reviewer_headers).json()
    syn_steps = [s for s in trace2["steps"] if s["agent"] == "synthesis"]
    assert syn_steps and syn_steps[-1]["usedFallback"] is True
    with app.state.session_factory() as db:
        syn_runs = list(
            db.scalars(
                select(AgentRun).where(
                    AgentRun.claim_id == UUID(claim2_id),
                    AgentRun.agent == "synthesis",
                )
            ).all()
        )
        assert syn_runs and all(r.injected_failure is True for r in syn_runs)

    # Insights excludes injected_failure=True runs from latency/cost calculations
    snap_chaos = client.get("/api/v1/insights", headers=reviewer_headers).json()
    assert snap_chaos["metrics"]["medianLatencySec"] == 0.0
    assert snap_chaos["metrics"]["costPerClaimInr"] == 0.0

    # Disable chaos cleanly
    assert (
        client.put(
            "/api/v1/ops/failure-simulation",
            headers=admin_headers,
            json={"enabled": False, "agent": "policy_rag", "mode": "transient"},
        ).status_code
        == 200
    )

    # Production environment rejects enabling failure simulation
    prod_settings = Settings(
        app_env="production",
        debug=False,
        secret_key="a" * 32,
        database_url="postgresql+psycopg://u:p@localhost:5432/docket",
        cors_origins=["https://docket.example.com"],
        allow_chaos_in_production=False,
    )
    with app.state.session_factory() as db:
        admin_user = db.scalar(select(User).where(User.email == "admin@example.com"))
        assert admin_user is not None
        with pytest.raises(AuthorizationError):
            ChaosService.set_config(
                db,
                actor=admin_user,
                payload=FailureSimulationConfigIn(enabled=True, agent="policy_rag", mode="transient"),
                queue=app.state.queue,
                settings=prod_settings,
            )


def test_worker_job_records_dlq_failure_and_manual_retry(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    contracts = _contracts()
    jobs_ep = contracts["gapEndpoints"]["GET /api/v1/ops/jobs"]
    retry_ep = contracts["gapEndpoints"]["POST /api/v1/ops/jobs/{job_id}/retry"]

    # 1. Enqueued clean claim finishes via worker drain and populates completed JobRecord metrics
    c_ok = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Worker Metrics Cafe",
            "invoice_number": "WM-201",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "20.00",
            "tax_amount": "2.00",
            "total_amount": "22.00",
            "category": "meals",
            "enqueue_processing": True,
        },
    ).json()
    drain_ok = client.post("/api/v1/worker/drain", headers=admin_headers)
    assert drain_ok.status_code == 200
    assert drain_ok.json()["processed_count"] >= 1

    jobs_resp = client.get("/api/v1/ops/jobs", headers=admin_headers)
    assert jobs_resp.status_code == 200
    Draft202012Validator(jobs_ep["responseSchema"]).validate(jobs_resp.json())
    ok_job = next(item for item in jobs_resp.json()["items"] if item["targetId"] == c_ok["id"])
    assert ok_job["status"] == "completed"
    assert ok_job["jobType"] == "claim_processing"

    # Retrying a completed job returns 409 Conflict
    assert client.post(f"/api/v1/ops/jobs/{ok_job['id']}/retry", headers=admin_headers).status_code == 409

    # 2. Exhausted transient failures send job to DLQ and populate FailedJob + JobRecord(status='failed')
    c_fail = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "DLQ Retry Inn",
            "invoice_number": "DLQ-202",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "50.00",
            "tax_amount": "5.00",
            "total_amount": "55.00",
            "category": "lodging",
            "enqueue_processing": True,
        },
    ).json()

    worker = app.state.worker
    original_run_claim = worker.orchestrator.run_claim

    def _always_transient(_cid: UUID) -> Any:
        raise TransientProcessingError("Simulated upstream LLM outage")

    worker.orchestrator.run_claim = _always_transient  # type: ignore[method-assign]
    try:
        for _ in range(app.state.settings.max_job_retries):
            worker.process_next_job()
    finally:
        worker.orchestrator.run_claim = original_run_claim  # type: ignore[method-assign]

    jobs_after_fail = client.get("/api/v1/ops/jobs", headers=admin_headers).json()["items"]
    failed_job = next(item for item in jobs_after_fail if item["targetId"] == c_fail["id"])
    assert failed_job["status"] == "failed"
    assert failed_job["error"] and "Simulated upstream LLM outage" in failed_job["error"]

    with app.state.session_factory() as db:
        dlq_row = db.scalar(
            select(FailedJob).where(
                FailedJob.job_id == UUID(failed_job["id"]), FailedJob.resolved_at.is_(None)
            )
        )
        assert dlq_row is not None

    # 3. Admin retries failed job -> resolves FailedJob, re-enqueues, and draining recovers claim
    retried = client.post(f"/api/v1/ops/jobs/{failed_job['id']}/retry", headers=admin_headers)
    assert retried.status_code == 200, retried.text
    Draft202012Validator(retry_ep["responseSchema"]).validate(retried.json())
    assert retried.json()["status"] == "queued"
    assert retried.json()["error"] is None

    assert client.post("/api/v1/worker/drain", headers=admin_headers).json()["processed_count"] == 1
    recovered_job = next(
        item
        for item in client.get("/api/v1/ops/jobs", headers=admin_headers).json()["items"]
        if item["id"] == failed_job["id"]
    )
    assert recovered_job["status"] == "completed"
    with app.state.session_factory() as db:
        dlq_resolved = db.scalar(select(FailedJob).where(FailedJob.job_id == UUID(failed_job["id"])))
        assert dlq_resolved is not None and dlq_resolved.resolved_at is not None


def test_insights_snapshot_evaluation_runner_and_ci_regression_gate(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
    tmp_path: Path,
) -> None:
    contracts = _contracts()
    insights_ep = contracts["gapEndpoints"]["GET /api/v1/insights"]
    run_eval_ep = contracts["gapEndpoints"]["POST /api/v1/insights/evaluations/run"]

    # Process one normal claim + reviewer approval so live KPIs reflect real activity
    c1 = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "KPI Bistro",
            "invoice_number": "KPI-1",
            "invoice_date": "2026-12-01",
            "currency": "USD",
            "subtotal": "20.00",
            "tax_amount": "2.00",
            "total_amount": "22.00",
            "category": "meals",
            "enqueue_processing": False,
        },
    ).json()
    assert client.post(f"/api/v1/claims/{c1['id']}/process", headers=employee_headers).status_code == 200
    assert (
        client.post(
            f"/api/v1/reviews/claims/{c1['id']}/decision",
            headers=reviewer_headers,
            json={"action": "approve"},
        ).status_code
        == 200
    )

    # Initial Insights snapshot (idle eval before trigger)
    snap1 = client.get("/api/v1/insights", headers=reviewer_headers)
    assert snap1.status_code == 200, snap1.text
    Draft202012Validator(insights_ep["responseSchema"]).validate(snap1.json())
    assert snap1.json()["metrics"]["claimsAudited"] >= 1
    assert snap1.json()["metrics"]["humanAgreementRate"] == 1.0
    assert snap1.json()["latestEval"]["status"] == "idle"

    # Admin triggers real evaluation benchmark -> persists EvaluationRun + EvaluationCase
    req_body = {"datasetName": "docket_synthetic_v1_ci"}
    Draft202012Validator(run_eval_ep["requestSchema"]).validate(req_body)
    ev_resp = client.post("/api/v1/insights/evaluations/run", headers=admin_headers, json=req_body)
    assert ev_resp.status_code == 200, ev_resp.text
    Draft202012Validator(run_eval_ep["responseSchema"]).validate(ev_resp.json())
    ev_json = ev_resp.json()
    assert ev_json["status"] == "completed"
    assert ev_json["progressPercent"] == 100.0
    assert ev_json["duplicatePrecision"] >= 0.90
    assert ev_json["duplicateRecall"] >= 0.90
    assert ev_json["routingAccuracy"] >= 0.85

    with app.state.session_factory() as db:
        run_db = db.get(EvaluationRun, UUID(ev_json["id"]))
        assert run_db is not None
        assert run_db.metrics_json["citation_validity_rate"] >= 0.95
        assert run_db.metrics_json["injection_resistance_rate"] == 1.0
        assert len(run_db.metrics_json["baselines"]) == 3
        case_rows = list(db.scalars(select(EvaluationCase).where(EvaluationCase.run_id == run_db.id)).all())
        assert len(case_rows) == 24

    snap2 = client.get("/api/v1/insights", headers=admin_headers)
    assert snap2.status_code == 200
    Draft202012Validator(insights_ep["responseSchema"]).validate(snap2.json())
    assert snap2.json()["latestEval"]["id"] == ev_json["id"]
    assert snap2.json()["latestEval"]["status"] == "completed"

    # CLI & CI regression gate: passes against baseline, fails when metric drops > 2pp
    baseline_path = Path(__file__).resolve().parent.parent / "eval" / "baseline_ci_small.json"
    out_json = tmp_path / "cli_eval.json"
    out_md = tmp_path / "cli_eval.md"
    assert (
        eval_cli_main(
            [
                "--ci-small",
                "--out",
                str(out_json),
                "--md-out",
                str(out_md),
                "--baseline-json",
                str(baseline_path),
            ]
        )
        == 0
    )
    assert out_json.is_file() and out_md.is_file()

    report = run_benchmark_evaluation(count=12, seed=7, include_chaos_probe=False)
    assert len(report.baselines) == 3
    degraded = report.model_copy(update={"routing_accuracy": 0.50})
    regressions = check_ci_regression_gate(degraded, baseline_path=baseline_path, max_drop=0.02)
    assert regressions and any("routing_accuracy" in msg for msg in regressions)

    # Audit log chain intact
    verify = client.get("/api/v1/audit/verify", headers=reviewer_headers)
    assert verify.status_code == 200
    assert verify.json()["intact"] is True
