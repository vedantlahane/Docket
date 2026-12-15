"""Phase 5 tests: magic-byte upload security, deep PII scrubbing, and per-agent observability."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.adapters.llm import GeminiLLMProvider, OpenAICompatibleLLMProvider, VisionOcrOutput
from backend.app.adapters.llm_resilience import (
    ResilientLLMProvider,
    compute_llm_cost_inr,
    tokenize_claim_context_for_llm,
)
from backend.app.adapters.queue import InMemoryQueueBackend
from backend.app.core.config import Settings
from backend.app.core.logging import redact_value, scrub_pii_text
from backend.app.db.models import AgentRun, Claim
from backend.app.factory import _build_llm


def test_claim_upload_magic_bytes_and_dangerous_payload_rejection(
    client: TestClient,
    employee_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    claim = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Security Vendor",
            "invoice_number": "SEC-100",
            "invoice_date": "2026-12-01",
            "currency": "INR",
            "subtotal": "500.00",
            "tax_amount": "90.00",
            "total_amount": "590.00",
            "category": "meals",
            "enqueue_processing": False,
        },
    ).json()
    cid = claim["id"]

    # Disguised executable as PDF rejected
    exe_pdf = client.post(
        f"/api/v1/claims/{cid}/documents",
        headers=employee_headers,
        files={"file": ("spoofed.pdf", b"MZ\x90\x00\x03\x00not-a-pdf", "application/pdf")},
    )
    assert exe_pdf.status_code == 422

    # Non-PDF bytes uploaded as .pdf rejected
    bad_pdf = client.post(
        f"/api/v1/claims/{cid}/documents",
        headers=employee_headers,
        files={"file": ("broken.pdf", b"plain text pretending to be pdf", "application/pdf")},
    )
    assert bad_pdf.status_code == 422

    # Non-PNG bytes uploaded as .png rejected
    bad_png = client.post(
        f"/api/v1/claims/{cid}/documents",
        headers=employee_headers,
        files={"file": ("broken.png", b"JFIF-not-png", "image/png")},
    )
    assert bad_png.status_code == 422

    # HTML/XSS payload disguised as .txt or text/html rejected
    xss_txt = client.post(
        f"/api/v1/claims/{cid}/documents",
        headers=employee_headers,
        files={"file": ("payload.txt", b"<!DOCTYPE html><script>alert(1)</script>", "text/plain")},
    )
    assert xss_txt.status_code == 422

    # Valid PDF magic signature accepted
    good_pdf = client.post(
        f"/api/v1/claims/{cid}/documents",
        headers=employee_headers,
        files={"file": ("valid.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n", "application/pdf")},
    )
    assert good_pdf.status_code == 201

    # Policy uploads still block dangerous executables & scripts even with .pdf extension
    bad_policy = client.post(
        "/api/v1/policies",
        headers=admin_headers,
        files={"file": ("evil_policy.pdf", b"<script>fetch('http://evil')</script>", "application/pdf")},
        data={
            "title": "Evil Policy",
            "category": "general",
            "version": "v1.0",
            "effective_date": "2026-01-01",
        },
    )
    assert bad_policy.status_code == 422


def test_pii_scrubbing_masks_indian_identifiers_and_preserves_gstin() -> None:
    raw = (
        "Employee PAN ABCDE1234F, Aadhaar 1234 5678 9012, Phone +91 9876543210, "
        "UPI rahul.sharma@okaxis, A/C No: 987654321012, email rahul@acme.co.in, "
        "Vendor GSTIN 29ABCDE1234F1Z5, Bearer secret-jwt-token"
    )
    scrubbed = scrub_pii_text(raw)
    assert "[PAN_REDACTED]" in scrubbed
    assert "ABCDE1234F " not in scrubbed  # standalone PAN masked
    assert "29ABCDE1234F1Z5" in scrubbed  # corporate GSTIN preserved
    assert "[AADHAAR_REDACTED]" in scrubbed
    assert "1234 5678 9012" not in scrubbed
    assert "[PHONE_REDACTED]" in scrubbed
    assert "9876543210" not in scrubbed
    assert "[UPI_REDACTED]" in scrubbed
    assert "rahul.sharma@okaxis" not in scrubbed
    assert "[BANK_ACCT_REDACTED]" in scrubbed
    assert "[EMAIL_REDACTED]" in scrubbed
    assert "Bearer [REDACTED]" in scrubbed

    logged = redact_value(
        {
            "pan": "ABCDE1234F",
            "vendor_gstin": "29ABCDE1234F1Z5",
            "notes": raw,
        }
    )
    assert logged["pan"] == "[REDACTED]"
    assert logged["vendor_gstin"] == "29ABCDE1234F1Z5"
    assert "ABCDE1234F," not in logged["notes"]

    llm_ctx = tokenize_claim_context_for_llm(
        {
            "submitter_id": "emp-007",
            "submitter_name": "Rahul Sharma",
            "aadhaar": "1234-5678-9012",
            "vendor_gstin": "29ABCDE1234F1Z5",
            "description": "Dinner paid via rahul@ybl, contact +91 9811122233",
            "line_items": [{"description": "Guest PAN PQRST6789Z", "amount": "400.00"}],
        }
    )
    assert llm_ctx["submitter_token"].startswith("EMP-")
    assert "submitter_name" not in llm_ctx
    assert "aadhaar" not in llm_ctx
    assert llm_ctx["vendor_gstin"] == "29ABCDE1234F1Z5"
    assert "[UPI_REDACTED]" in llm_ctx["description"]
    assert "[PHONE_REDACTED]" in llm_ctx["description"]
    assert "[PAN_REDACTED]" in llm_ctx["line_items"][0]["description"]


def test_ops_agent_metrics_and_prometheus_observability(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    # Seed a normal non-duplicate claim and process end-to-end
    claim = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Obs Bistro",
            "invoice_number": "OBS-100",
            "invoice_date": "2026-12-01",
            "currency": "INR",
            "subtotal": "500.00",
            "tax_amount": "25.00",
            "total_amount": "525.00",
            "category": "meals",
            "enqueue_processing": False,
        },
    ).json()
    proc = client.post(f"/api/v1/claims/{claim['id']}/process", headers=employee_headers)
    assert proc.status_code == 200

    # Also seed one injected failure row and one precheck saved row directly to verify aggregation filtering
    with app.state.session_factory() as db:
        db_claim = db.get(Claim, uuid.UUID(claim["id"]))
        assert db_claim is not None
        now = datetime.now(UTC)
        db.add_all(
            [
                AgentRun(
                    claim_id=db_claim.id,
                    thread_id="t-precheck",
                    agent="precheck",
                    tool="precheck_short_circuit",
                    started_at=now,
                    duration_ms=4.5,
                    tokens_in=0,
                    tokens_out=0,
                    cost_inr=Decimal("0.0000"),
                    retries=0,
                    used_fallback=False,
                    injected_failure=False,
                ),
                AgentRun(
                    claim_id=db_claim.id,
                    thread_id="t-chaos",
                    agent="validation",
                    tool="run_validation_agent",
                    started_at=now,
                    duration_ms=999.0,
                    tokens_in=10,
                    tokens_out=10,
                    cost_inr=Decimal("1.0000"),
                    retries=2,
                    error="Injected chaos error",
                    used_fallback=True,
                    injected_failure=True,
                ),
            ]
        )
        db.commit()

    # RBAC check: non-admin rejected
    assert client.get("/api/v1/ops/agent-metrics", headers=employee_headers).status_code == 403
    assert client.get("/api/v1/ops/agent-metrics", headers=reviewer_headers).status_code == 403

    # Admin receives clean per-agent aggregation with injected runs excluded
    resp = client.get("/api/v1/ops/agent-metrics", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["totalRuns"] >= 4
    assert payload["precheckSavedRuns"] == 1
    assert payload["injectedRunsExcluded"] == 1
    by_agent = {bucket["agent"]: bucket for bucket in payload["agents"]}
    assert {"validation", "duplicate", "policy_rag", "synthesis", "precheck"}.issubset(by_agent.keys())
    assert by_agent["validation"]["errorCount"] == 0
    assert by_agent["precheck"]["runs"] == 2
    assert by_agent["precheck"]["p95DurationMs"] >= 4.5

    # Prometheus metrics endpoint includes workflow & per-agent series
    prom = client.get("/api/v1/metrics")
    assert prom.status_code == 200
    assert "docket_workflow_duration_seconds" in prom.text
    assert "docket_agent_duration_seconds" in prom.text


def test_groq_provider_wiring_cost_redaction_and_vision_non_poisoning() -> None:
    cfg = Settings(
        app_env="development",
        llm_provider="groq",
        llm_model="openai/gpt-oss-120b",
        llm_api_key="gsk_testGroqApiKey1234567890",
        llm_fallback_provider="gemini",
        llm_fallback_model="gemini-flash-latest",
        llm_fallback_api_key="AQ.testGeminiApiKey1234567890123456",
        llm_tertiary_provider="openai",
        llm_tertiary_model="gpt-4o-mini",
        llm_tertiary_api_key="sk-testOpenAiKey1234567890",
    )
    resilient = _build_llm(cfg)
    assert isinstance(resilient, ResilientLLMProvider)
    assert isinstance(resilient.primary, OpenAICompatibleLLMProvider)
    assert resilient.primary.base_url == "https://api.groq.com/openai/v1"
    assert resilient.primary.model == "openai/gpt-oss-120b"
    assert isinstance(resilient.fallback, GeminiLLMProvider)
    assert isinstance(resilient.tertiary, OpenAICompatibleLLMProvider)
    assert resilient.tertiary.base_url == "https://api.openai.com/v1"
    assert resilient.tertiary.model == "gpt-4o-mini"
    assert compute_llm_cost_inr("openai/gpt-oss-120b", 1000, 1000, cfg) == Decimal("0.0638")

    redacted = redact_value({"msg": "auth using gsk_testGroqApiKey1234567890 in header"})
    assert redacted["msg"] == "auth using [REDACTED_KEY] in header"

    class _TextOnlyPrimary:
        def analyze_policy_compliance(self, **kwargs):
            raise AssertionError("not used")

        def synthesize_audit(self, **kwargs):
            raise AssertionError("not used")

        def extract_receipt_vision(self, **kwargs):
            resp = httpx.Response(
                400,
                json={"error": {"message": "messages[1].content must be a string"}},
                request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
            )
            raise httpx.HTTPStatusError("400 Bad Request", request=resp.request, response=resp)

    class _VisionFallback:
        def analyze_policy_compliance(self, **kwargs):
            raise AssertionError("not used")

        def synthesize_audit(self, **kwargs):
            raise AssertionError("not used")

        def extract_receipt_vision(self, **kwargs):
            del kwargs
            return VisionOcrOutput(
                is_receipt=True,
                vendor_name="Multimodal Fallback Vendor",
                confidence=0.91,
                token_usage={"prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300},
            )

    vision_guard = ResilientLLMProvider(
        primary=_TextOnlyPrimary(),
        primary_model="openai/gpt-oss-120b",
        fallback=_VisionFallback(),
        fallback_model="gemini-flash-latest",
        settings=cfg,
        cache_backend=InMemoryQueueBackend(),
    )
    vis = vision_guard.extract_receipt_vision(images_png=[b"fake-png"], filename="scan.png")
    assert vis.used_fallback is True
    assert vis.vendor_name == "Multimodal Fallback Vendor"
    assert vision_guard.consecutive_failures == 0
    assert vision_guard.in_cooldown is False

    # Secondary failure falls cleanly through to tertiary before deterministic safe fallback
    tertiary_guard = ResilientLLMProvider(
        primary=_TextOnlyPrimary(),
        primary_model="openai/gpt-oss-120b",
        fallback=_TextOnlyPrimary(),
        fallback_model="gemini-flash-latest",
        tertiary=_VisionFallback(),
        tertiary_model="gpt-4o-mini",
        settings=cfg,
        cache_backend=InMemoryQueueBackend(),
    )
    vis3 = tertiary_guard.extract_receipt_vision(images_png=[b"fake-png-2"], filename="scan2.png")
    assert vis3.used_fallback is True
    assert vis3.model_used == "gpt-4o-mini"
    assert vis3.vendor_name == "Multimodal Fallback Vendor"
