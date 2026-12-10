"""Offline test fakes implementing Docket LLM, OCR, and S3 storage ports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.app.adapters.llm import (
    AuditSynthesisOutput,
    DeterministicFallbackLLMProvider,
    PolicyAnalysisFinding,
    PolicyAnalysisOutput,
    PolicyCitation,
)
from backend.app.adapters.ocr import OcrExtractionResult, parse_invoice_fields
from backend.app.core.exceptions import DomainValidationError, NotFoundError, StorageBackendError
from backend.app.schemas.common import ClaimStatus, FindingSeverity, RiskLevel
from backend.app.schemas.policy import PolicySearchHitOut


@dataclass
class FakeLLMProvider:
    """Offline deterministic LLM fake recording calls and allowing scripted outcomes."""

    findings_override: list[PolicyAnalysisFinding] | None = None
    synthesis_override: AuditSynthesisOutput | None = None
    error_to_raise: Exception | None = None
    token_usage: dict[str, int] = field(
        default_factory=lambda: {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165}
    )
    analyze_calls: list[dict[str, Any]] = field(default_factory=list)
    synthesize_calls: list[dict[str, Any]] = field(default_factory=list)

    def analyze_policy_compliance(
        self,
        *,
        claim_context: dict[str, Any],
        retrieved_chunks: list[PolicySearchHitOut],
        active_rules: list[dict[str, Any]],
    ) -> PolicyAnalysisOutput:
        self.analyze_calls.append(
            {
                "claim_context": claim_context,
                "retrieved_chunks": retrieved_chunks,
                "active_rules": active_rules,
            }
        )
        if self.error_to_raise is not None:
            raise self.error_to_raise
        if self.findings_override is not None:
            return PolicyAnalysisOutput(
                findings=list(self.findings_override),
                token_usage=dict(self.token_usage),
            )

        fallback = DeterministicFallbackLLMProvider()
        base = fallback.analyze_policy_compliance(
            claim_context=claim_context,
            retrieved_chunks=retrieved_chunks,
            active_rules=active_rules,
        )
        if not base.findings and retrieved_chunks:
            hit = retrieved_chunks[0]
            base.findings.append(
                PolicyAnalysisFinding(
                    severity=FindingSeverity.INFO,
                    rule_code="FAKE_LLM_POLICY_OK",
                    title="Fake LLM policy check passed",
                    explanation="Offline fake LLM verified claim against retrieved policy.",
                    citations=[
                        PolicyCitation(
                            policy_id=str(hit.policy_id),
                            policy_title=hit.policy_title,
                            version=hit.version,
                            section=hit.section,
                            page_number=hit.page_number,
                            chunk_id=str(hit.chunk_id),
                        )
                    ],
                )
            )
        base.token_usage = dict(self.token_usage)
        return base

    def synthesize_audit(
        self,
        *,
        claim_context: dict[str, Any],
        agent_findings: list[dict[str, Any]],
    ) -> AuditSynthesisOutput:
        self.synthesize_calls.append({"claim_context": claim_context, "agent_findings": agent_findings})
        if self.error_to_raise is not None:
            raise self.error_to_raise
        if self.synthesis_override is not None:
            out = self.synthesis_override.model_copy(deep=True)
            out.token_usage = dict(self.token_usage)
            return out

        fallback = DeterministicFallbackLLMProvider()
        res = fallback.synthesize_audit(
            claim_context=claim_context,
            agent_findings=agent_findings,
        )
        if res.recommended_status == ClaimStatus.COMPLIANT:
            res.risk_level = RiskLevel.LOW
        res.token_usage = dict(self.token_usage)
        return res


@dataclass
class FakeOcrAdapter:
    """Offline fixture OCR adapter keyed by filename without requiring Tesseract."""

    fixtures: dict[str, OcrExtractionResult] = field(default_factory=dict)
    default_confidence: float = 0.94
    calls: list[dict[str, Any]] = field(default_factory=list)

    def extract_document(
        self,
        *,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> OcrExtractionResult:
        self.calls.append({"filename": filename, "content_type": content_type, "size": len(data)})
        if filename in self.fixtures:
            return self.fixtures[filename]

        decoded = data.decode("utf-8", errors="replace").strip()
        fields = parse_invoice_fields(decoded)
        return OcrExtractionResult(
            raw_text=decoded,
            confidence=self.default_confidence if fields or len(decoded) >= 10 else 0.25,
            extracted_fields=fields,
            engine="fake_ocr",
        )


@dataclass
class FakeObjectStorage:
    """In-memory ObjectStorageBackend fake emulating S3 without disk or AWS calls."""

    objects: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    healthy: bool = True
    fail_on_write: bool = False

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        clean_key = key.lstrip("/")
        if ".." in clean_key.split("/"):
            raise DomainValidationError("Invalid storage key path.")
        if self.fail_on_write:
            raise StorageBackendError("Simulated S3 write failure.")
        self.objects[clean_key] = (bytes(data), content_type)
        return clean_key

    def get_object(self, key: str) -> bytes:
        clean_key = key.lstrip("/")
        item = self.objects.get(clean_key)
        if item is None:
            raise NotFoundError(f"Stored object '{key}' not found.")
        return item[0]

    def delete_object(self, key: str) -> None:
        self.objects.pop(key.lstrip("/"), None)

    def healthcheck(self) -> bool:
        return self.healthy
