"""Configurable LLM provider adapters for Policy Intelligence and Audit Synthesis."""

from __future__ import annotations

import base64
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from backend.app.core.exceptions import TransientProcessingError
from backend.app.schemas.common import ClaimStatus, FindingSeverity, RiskLevel
from backend.app.schemas.policy import PolicySearchHitOut

_PROHIBITED_TERMS = {
    "alcohol": ("PROHIBITED_ALCOHOL", "Potential non-reimbursable alcohol expense detected."),
    "wine": ("PROHIBITED_ALCOHOL", "Potential non-reimbursable alcohol (wine) expense detected."),
    "spirits": ("PROHIBITED_ALCOHOL", "Potential non-reimbursable alcohol (spirits) expense detected."),
    "liquor": ("PROHIBITED_ALCOHOL", "Potential non-reimbursable alcohol (liquor) expense detected."),
    "beer": ("PROHIBITED_ALCOHOL", "Potential non-reimbursable alcohol (beer) expense detected."),
    "bar tab": ("PROHIBITED_ALCOHOL", "Potential non-reimbursable bar tab expense detected."),
    "personal": ("PROHIBITED_PERSONAL", "Potential personal non-business expense detected."),
    "first class": ("PROHIBITED_CABIN_CLASS", "First-class travel requires explicit executive approval."),
    "business class": ("CABIN_CLASS_CHECK", "Business-class travel may exceed standard cabin policy."),
    "casino": ("PROHIBITED_ENTERTAINMENT", "Potential prohibited entertainment charge detected."),
}

_CHUNK_CAP_RE = re.compile(
    r"(?:cap|limit|maximum|allowance)\s+(?:is|of|:)?\s*(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(INR|USD|EUR|GBP|Rs\.?|[₹$€£])?",
    re.IGNORECASE,
)
_CAP_CCY_MAP = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "INR": "INR",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
}


class PolicyCitation(BaseModel):
    """Source citation tracing an LLM finding back to a policy chunk."""

    policy_id: str
    policy_title: str
    version: str
    section: str
    page_number: int
    chunk_id: str
    cited_span: str | None = None
    excerpt: str = ""
    effective_date: str = ""
    in_force_on_claim_date: bool = True


class PolicyAnalysisFinding(BaseModel):
    """Single policy intelligence finding validated via Pydantic."""

    severity: FindingSeverity
    rule_code: str | None = None
    title: str = Field(..., min_length=1, max_length=200)
    explanation: str = Field(..., min_length=1)
    citations: list[PolicyCitation] = Field(default_factory=list)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class PolicyAnalysisOutput(BaseModel):
    """Structured output returned by Policy Intelligence LLM analysis."""

    findings: list[PolicyAnalysisFinding] = Field(default_factory=list)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    token_usage: dict[str, int] = Field(
        default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    )
    model_used: str = "fallback"
    prompt_version: str = "policy_rag/v1"
    cost_inr: float = 0.0
    used_fallback: bool = False
    cache_hit: bool = False
    retries: int = 0


class AuditSynthesisOutput(BaseModel):
    """Pydantic-validated synthesis and risk routing output (Section 9)."""

    recommended_status: Literal[
        ClaimStatus.COMPLIANT,
        ClaimStatus.NEEDS_INFORMATION,
        ClaimStatus.NON_COMPLIANT,
        ClaimStatus.ESCALATED,
    ]
    risk_level: RiskLevel
    summary: str = Field(..., min_length=1)
    has_rule_conflict: bool = False
    citations: list[PolicyCitation] = Field(default_factory=list)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    token_usage: dict[str, int] = Field(
        default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    )
    model_used: str = "fallback"
    prompt_version: str = "synthesis/v1"
    cost_inr: float = 0.0
    used_fallback: bool = False
    cache_hit: bool = False
    retries: int = 0


class VisionOcrLineItem(BaseModel):
    """Structured line item returned by multimodal Vision OCR."""

    description: str = Field(..., min_length=1, max_length=300)
    quantity: float | None = Field(default=None, ge=0.0)
    unit_price: float | None = Field(default=None, ge=0.0)
    amount: float | None = Field(default=None, ge=0.0)
    category: str | None = None


class VisionOcrTaxBreakup(BaseModel):
    """Granular GST / indirect tax breakup returned by Vision OCR."""

    cgst: float | None = Field(default=None, ge=0.0)
    sgst: float | None = Field(default=None, ge=0.0)
    igst: float | None = Field(default=None, ge=0.0)
    cess: float | None = Field(default=None, ge=0.0)
    other_tax: float | None = Field(default=None, ge=0.0)

    @property
    def total(self) -> float:
        return round(
            sum(v or 0.0 for v in (self.cgst, self.sgst, self.igst, self.cess, self.other_tax)),
            2,
        )


class VisionOcrOutput(BaseModel):
    """Structured invoice/receipt payload returned by Vision OCR fallback."""

    is_receipt: bool = True
    document_status: Literal["original", "sample", "void", "cancelled", "proforma", "duplicate_copy"] = (
        "original"
    )
    document_status_evidence: str | None = None
    vendor_name: str | None = None
    vendor_address: str | None = None
    vendor_gstin: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    currency: str = "INR"
    line_items: list[VisionOcrLineItem] = Field(default_factory=list)
    discount: float | None = Field(default=None, ge=0.0)
    round_off: float | None = None
    subtotal: float | None = Field(default=None, ge=0.0)
    tax: VisionOcrTaxBreakup = Field(default_factory=VisionOcrTaxBreakup)
    total_amount: float | None = Field(default=None, ge=0.0)
    expense_category: str | None = None
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    notes: str | None = None
    raw_text: str = ""
    limitations: list[str] = Field(default_factory=list)
    token_usage: dict[str, int] = Field(
        default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    )
    model_used: str = "fallback"
    prompt_version: str = "ocr_vision/v1"
    cost_inr: float = 0.0
    used_fallback: bool = False
    cache_hit: bool = False
    retries: int = 0

    @field_validator("document_status", mode="before")
    @classmethod
    def _normalize_document_status(cls, value: Any) -> str:
        if not isinstance(value, str):
            return "original"
        cleaned = re.sub(r"[\s\-]+", "_", value.strip().lower())
        aliases = {
            "canceled": "cancelled",
            "duplicate": "duplicate_copy",
            "pro_forma": "proforma",
            "proforma_invoice": "proforma",
            "specimen": "sample",
            "voided": "void",
        }
        mapped = aliases.get(cleaned, cleaned)
        allowed = {"original", "sample", "void", "cancelled", "proforma", "duplicate_copy"}
        return mapped if mapped in allowed else "original"

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            return "INR"
        cleaned = value.strip().upper()
        return _CAP_CCY_MAP.get(cleaned, cleaned[:3])

    @field_validator("raw_text", mode="before")
    @classmethod
    def _normalize_raw_text(cls, value: Any) -> str:
        return "" if value is None else str(value)


_VISION_OCR_SYSTEM_PROMPT = (
    "You are an expert invoice and Indian GST receipt extractor. Read all attached page images carefully. "
    "Check for faint watermarks/stamps (SAMPLE, SPECIMEN, NOT VALID FOR PAYMENT, VOID, CANCELLED, "
    "PROFORMA, QUOTATION, DUPLICATE COPY) and report lowercase document_status + document_status_evidence. "
    "Convert Indian DD/MM/YYYY dates to YYYY-MM-DD and normalize Rs./₹ to INR. "
    "Return strict JSON matching VisionOcrOutput fields: is_receipt, document_status, "
    "document_status_evidence, vendor_name, vendor_gstin, buyer_gstin, invoice_number, invoice_date, "
    "currency, line_items[{description,quantity,unit_price,amount,category}], discount, round_off, "
    "subtotal, tax{cgst,sgst,igst,cess,other_tax}, total_amount, expense_category, confidence, raw_text, notes."
)


class LLMProvider(Protocol):
    """Contract for Policy Intelligence and Audit Synthesis LLM adapters."""

    def analyze_policy_compliance(
        self,
        *,
        claim_context: dict[str, Any],
        retrieved_chunks: list[PolicySearchHitOut],
        active_rules: list[dict[str, Any]],
    ) -> PolicyAnalysisOutput:
        """Interpret retrieved FAISS policy chunks against claim details."""

    def synthesize_audit(
        self,
        *,
        claim_context: dict[str, Any],
        agent_findings: list[dict[str, Any]],
    ) -> AuditSynthesisOutput:
        """Combine parallel agent findings into a schema-validated routing decision."""


def _chunk_to_citation(hit: PolicySearchHitOut) -> PolicyCitation:
    excerpt = hit.content.strip()[:220]
    eff_date = (
        hit.effective_date.isoformat()
        if hasattr(hit.effective_date, "isoformat")
        else str(hit.effective_date)
    )
    return PolicyCitation(
        policy_id=str(hit.policy_id),
        policy_title=hit.policy_title,
        version=hit.version,
        section=hit.section,
        page_number=hit.page_number,
        chunk_id=str(hit.chunk_id),
        cited_span=excerpt or None,
        excerpt=excerpt,
        effective_date=eff_date,
        in_force_on_claim_date=True,
    )


class DeterministicFallbackLLMProvider:
    """Grounded deterministic policy and synthesis adapter for local execution and tests."""

    def analyze_policy_compliance(
        self,
        *,
        claim_context: dict[str, Any],
        retrieved_chunks: list[PolicySearchHitOut],
        active_rules: list[dict[str, Any]],
    ) -> PolicyAnalysisOutput:
        findings: list[PolicyAnalysisFinding] = []
        citations = [_chunk_to_citation(hit) for hit in retrieved_chunks[:3]]

        try:
            total_amount = Decimal(str(claim_context.get("total_amount", "0")))
        except (InvalidOperation, ValueError):
            total_amount = Decimal(0)

        text_parts = [str(claim_context.get("description") or "")]
        for item in claim_context.get("line_items", []):
            text_parts.append(str(item.get("description") or ""))
        combined_text = " ".join(text_parts).lower()

        for term, (rule_code, message) in _PROHIBITED_TERMS.items():
            if term in combined_text:
                findings.append(
                    PolicyAnalysisFinding(
                        severity=FindingSeverity.VIOLATION,
                        rule_code=rule_code,
                        title=f"Policy keyword flag: {term}",
                        explanation=message,
                        citations=citations,
                    )
                )

        # Check textual numeric limits in matching-category retrieved FAISS policy chunks
        claim_category = str(claim_context.get("category") or "").strip().lower()
        claim_currency = str(claim_context.get("currency") or "USD").strip().upper()
        for hit in retrieved_chunks:
            if claim_category and hit.category.strip().lower() != claim_category:
                continue
            match = _CHUNK_CAP_RE.search(hit.content)
            if not match:
                continue
            try:
                chunk_cap = Decimal(match.group(2).replace(",", ""))
            except (InvalidOperation, ValueError):
                continue
            raw_ccy = (match.group(1) or match.group(3) or "USD").strip().upper()
            chunk_ccy = _CAP_CCY_MAP.get(raw_ccy, "USD")
            from backend.app.agents.fx import convert_currency

            comparable_cap = chunk_cap
            if claim_currency != chunk_ccy:
                conv = convert_currency(chunk_cap, chunk_ccy, claim_currency)
                if conv is not None:
                    comparable_cap = conv.target_amount
            if total_amount > comparable_cap:
                findings.append(
                    PolicyAnalysisFinding(
                        severity=FindingSeverity.VIOLATION,
                        rule_code="POLICY_TEXT_CAP_EXCEEDED",
                        title="Claim exceeds policy document threshold",
                        explanation=(
                            f"Claim total {total_amount:.2f} {claim_currency} exceeds policy limit "
                            f"{comparable_cap:.2f} {claim_currency} cited in {hit.policy_title} ({hit.section})."
                        ),
                        citations=[_chunk_to_citation(hit)],
                    )
                )
                break

        if not retrieved_chunks and not active_rules:
            findings.append(
                PolicyAnalysisFinding(
                    severity=FindingSeverity.INFO,
                    rule_code="NO_ACTIVE_POLICY_MATCH",
                    title="No category policy documents indexed",
                    explanation="No matching policy chunks or structured rules were found for this category.",
                    citations=[],
                )
            )
        elif not findings:
            findings.append(
                PolicyAnalysisFinding(
                    severity=FindingSeverity.INFO,
                    rule_code="POLICY_RAG_COMPLIANT",
                    title="Consistent with retrieved policy guidance",
                    explanation="Claim details align with retrieved policy sections.",
                    citations=citations,
                )
            )

        return PolicyAnalysisOutput(
            findings=findings,
            token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )

    def synthesize_audit(
        self,
        *,
        claim_context: dict[str, Any],
        agent_findings: list[dict[str, Any]],
    ) -> AuditSynthesisOutput:
        del claim_context
        severities = {str(f.get("severity", "info")) for f in agent_findings}
        rule_codes = {str(f.get("rule_code") or "") for f in agent_findings}

        all_citations: list[PolicyCitation] = []
        seen_chunk_ids: set[str] = set()
        for finding in agent_findings:
            for cit in finding.get("citations") or []:
                cid = str(cit.get("chunk_id", ""))
                if cid and cid not in seen_chunk_ids:
                    seen_chunk_ids.add(cid)
                    all_citations.append(PolicyCitation.model_validate(cit))

        recommended: Literal[
            ClaimStatus.COMPLIANT,
            ClaimStatus.NEEDS_INFORMATION,
            ClaimStatus.NON_COMPLIANT,
            ClaimStatus.ESCALATED,
        ]
        if FindingSeverity.CRITICAL.value in severities or "EXACT_DUPLICATE_CLAIM" in rule_codes:
            recommended = ClaimStatus.ESCALATED
            risk = RiskLevel.CRITICAL
            summary = "Critical audit finding or duplicate claim detected; escalated for investigation."
        elif FindingSeverity.VIOLATION.value in severities:
            recommended = ClaimStatus.NON_COMPLIANT
            risk = RiskLevel.HIGH if len(agent_findings) > 2 else RiskLevel.MEDIUM
            summary = "One or more deterministic or policy violations require finance reviewer assessment."
        elif FindingSeverity.WARNING.value in severities or "MISSING_RECEIPT" in rule_codes:
            recommended = ClaimStatus.NEEDS_INFORMATION
            risk = RiskLevel.MEDIUM
            summary = "Potential duplicate or missing supporting documentation requires clarification."
        else:
            recommended = ClaimStatus.COMPLIANT
            risk = RiskLevel.LOW
            summary = "All deterministic checks, duplicate screening, and policy checks passed."

        return AuditSynthesisOutput(
            recommended_status=recommended,
            risk_level=risk,
            summary=summary,
            has_rule_conflict=False,
            citations=all_citations,
            token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )

    def extract_receipt_vision(
        self,
        *,
        images_png: list[bytes],
        filename: str,
        repair_hint: str | None = None,
    ) -> VisionOcrOutput:
        del images_png, filename, repair_hint
        return VisionOcrOutput(
            is_receipt=True,
            confidence=0.1,
            notes="Deterministic offline mode: Vision OCR unavailable without API key.",
            used_fallback=True,
            model_used="fallback",
            limitations=["Vision OCR requires an active OpenAI or Gemini API key."],
        )


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


class OpenAICompatibleLLMProvider:
    """OpenAI-compatible `/chat/completions` JSON adapter."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 30.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def _chat_json(
        self, system_prompt: str, user_payload: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, int]]:
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": json.dumps(user_payload, default=str)},
                        ],
                    },
                )
        except httpx.RequestError as exc:
            raise TransientProcessingError(f"LLM request failed: {exc}") from exc

        if resp.status_code in {429, 500, 502, 503, 504}:
            raise TransientProcessingError(f"Transient LLM HTTP {resp.status_code}: {resp.text}")
        resp.raise_for_status()

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        token_usage = {
            "prompt_tokens": int(usage.get("prompt_tokens", 0)),
            "completion_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0)),
        }
        return json.loads(_strip_json_fences(content)), token_usage

    def analyze_policy_compliance(
        self,
        *,
        claim_context: dict[str, Any],
        retrieved_chunks: list[PolicySearchHitOut],
        active_rules: list[dict[str, Any]],
    ) -> PolicyAnalysisOutput:
        system_prompt = (
            "You are Docket Policy Intelligence Agent. Return strict JSON matching "
            "{'findings': [{'severity': 'info|warning|violation|critical', 'rule_code': str|null, "
            "'title': str, 'explanation': str, 'citations': [{'policy_id': str, 'policy_title': str, "
            "'version': str, 'section': str, 'page_number': int, 'chunk_id': str}]}]}."
        )
        raw_json, token_usage = self._chat_json(
            system_prompt,
            {
                "claim": claim_context,
                "retrieved_chunks": [hit.model_dump(mode="json") for hit in retrieved_chunks],
                "active_rules": active_rules,
            },
        )
        raw_json["token_usage"] = token_usage
        try:
            return PolicyAnalysisOutput.model_validate(raw_json)
        except ValidationError as exc:
            raise TransientProcessingError(f"Invalid LLM policy analysis JSON: {exc}") from exc

    def synthesize_audit(
        self,
        *,
        claim_context: dict[str, Any],
        agent_findings: list[dict[str, Any]],
    ) -> AuditSynthesisOutput:
        system_prompt = (
            "You are Docket Audit Synthesis Agent. Return strict JSON matching "
            "{'recommended_status': 'compliant|needs_information|non_compliant|escalated', "
            "'risk_level': 'low|medium|high|critical', 'summary': str, "
            "'has_rule_conflict': bool, 'citations': [{'policy_id': str, 'policy_title': str, "
            "'version': str, 'section': str, 'page_number': int, 'chunk_id': str}]}."
        )
        raw_json, token_usage = self._chat_json(
            system_prompt,
            {"claim": claim_context, "agent_findings": agent_findings},
        )
        raw_json["token_usage"] = token_usage
        try:
            return AuditSynthesisOutput.model_validate(raw_json)
        except ValidationError as exc:
            raise TransientProcessingError(f"Invalid LLM audit synthesis JSON: {exc}") from exc

    def extract_receipt_vision(
        self,
        *,
        images_png: list[bytes],
        filename: str,
        repair_hint: str | None = None,
    ) -> VisionOcrOutput:
        user_content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"Extract structured bill fields from '{filename}' ({len(images_png)} page(s))."
                    + (f" Repair hint: {repair_hint}" if repair_hint else "")
                ),
            }
        ]
        for img_bytes in images_png:
            b64 = base64.b64encode(img_bytes).decode("ascii")
            user_content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": _VISION_OCR_SYSTEM_PROMPT},
                            {"role": "user", "content": user_content},
                        ],
                    },
                )
        except httpx.RequestError as exc:
            raise TransientProcessingError(f"Vision OCR LLM request failed: {exc}") from exc

        if resp.status_code in {429, 500, 502, 503, 504}:
            raise TransientProcessingError(f"Transient Vision OCR HTTP {resp.status_code}: {resp.text}")
        resp.raise_for_status()

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        raw_json = json.loads(_strip_json_fences(content))
        raw_json["token_usage"] = {
            "prompt_tokens": int(usage.get("prompt_tokens", 0)),
            "completion_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0)),
        }
        try:
            return VisionOcrOutput.model_validate(raw_json)
        except ValidationError as exc:
            raise TransientProcessingError(f"Invalid Vision OCR JSON: {exc}") from exc


class GeminiLLMProvider:
    """Google Gemini REST `generateContent` JSON adapter."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds

    def _generate_json(
        self, prompt: str, user_payload: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, int]]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "X-goog-api-key": self.api_key,
                    },
                    json={
                        "contents": [
                            {
                                "parts": [
                                    {"text": f"{prompt}\n\nINPUT:\n{json.dumps(user_payload, default=str)}"}
                                ]
                            }
                        ],
                        "generationConfig": {
                            "temperature": 0.0,
                            "responseMimeType": "application/json",
                        },
                    },
                )
        except httpx.RequestError as exc:
            raise TransientProcessingError(f"Gemini request failed: {exc}") from exc

        if resp.status_code in {429, 500, 502, 503, 504}:
            raise TransientProcessingError(f"Transient Gemini HTTP {resp.status_code}: {resp.text}")
        resp.raise_for_status()

        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        usage = data.get("usageMetadata") or {}
        token_usage = {
            "prompt_tokens": int(usage.get("promptTokenCount", 0)),
            "completion_tokens": int(usage.get("candidatesTokenCount", 0)),
            "total_tokens": int(usage.get("totalTokenCount", 0)),
        }
        return json.loads(_strip_json_fences(text)), token_usage

    def analyze_policy_compliance(
        self,
        *,
        claim_context: dict[str, Any],
        retrieved_chunks: list[PolicySearchHitOut],
        active_rules: list[dict[str, Any]],
    ) -> PolicyAnalysisOutput:
        prompt = (
            "You are Docket Policy Intelligence Agent. Return strict JSON matching "
            "{'findings': [{'severity': 'info|warning|violation|critical', 'rule_code': str|null, "
            "'title': str, 'explanation': str, 'citations': [{'policy_id': str, 'policy_title': str, "
            "'version': str, 'section': str, 'page_number': int, 'chunk_id': str}]}]}."
        )
        raw_json, token_usage = self._generate_json(
            prompt,
            {
                "claim": claim_context,
                "retrieved_chunks": [hit.model_dump(mode="json") for hit in retrieved_chunks],
                "active_rules": active_rules,
            },
        )
        raw_json["token_usage"] = token_usage
        try:
            return PolicyAnalysisOutput.model_validate(raw_json)
        except ValidationError as exc:
            raise TransientProcessingError(f"Invalid Gemini policy analysis JSON: {exc}") from exc

    def synthesize_audit(
        self,
        *,
        claim_context: dict[str, Any],
        agent_findings: list[dict[str, Any]],
    ) -> AuditSynthesisOutput:
        prompt = (
            "You are Docket Audit Synthesis Agent. Return strict JSON matching "
            "{'recommended_status': 'compliant|needs_information|non_compliant|escalated', "
            "'risk_level': 'low|medium|high|critical', 'summary': str, "
            "'has_rule_conflict': bool, 'citations': [{'policy_id': str, 'policy_title': str, "
            "'version': str, 'section': str, 'page_number': int, 'chunk_id': str}]}."
        )
        raw_json, token_usage = self._generate_json(
            prompt,
            {"claim": claim_context, "agent_findings": agent_findings},
        )
        raw_json["token_usage"] = token_usage
        try:
            return AuditSynthesisOutput.model_validate(raw_json)
        except ValidationError as exc:
            raise TransientProcessingError(f"Invalid Gemini synthesis JSON: {exc}") from exc

    def extract_receipt_vision(
        self,
        *,
        images_png: list[bytes],
        filename: str,
        repair_hint: str | None = None,
    ) -> VisionOcrOutput:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        parts: list[dict[str, Any]] = [
            {
                "text": (
                    f"{_VISION_OCR_SYSTEM_PROMPT}\n\n"
                    f"Extract structured bill fields from '{filename}' ({len(images_png)} page(s))."
                    + (f"\nRepair hint: {repair_hint}" if repair_hint else "")
                )
            }
        ]
        for img_bytes in images_png:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": base64.b64encode(img_bytes).decode("ascii"),
                    }
                }
            )
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "X-goog-api-key": self.api_key,
                    },
                    json={
                        "contents": [{"parts": parts}],
                        "generationConfig": {
                            "temperature": 0.0,
                            "responseMimeType": "application/json",
                        },
                    },
                )
        except httpx.RequestError as exc:
            raise TransientProcessingError(f"Gemini Vision OCR request failed: {exc}") from exc

        if resp.status_code in {429, 500, 502, 503, 504}:
            raise TransientProcessingError(f"Transient Gemini Vision HTTP {resp.status_code}: {resp.text}")
        resp.raise_for_status()

        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        usage = data.get("usageMetadata") or {}
        raw_json = json.loads(_strip_json_fences(text))
        raw_json["token_usage"] = {
            "prompt_tokens": int(usage.get("promptTokenCount", 0)),
            "completion_tokens": int(usage.get("candidatesTokenCount", 0)),
            "total_tokens": int(usage.get("totalTokenCount", 0)),
        }
        try:
            return VisionOcrOutput.model_validate(raw_json)
        except ValidationError as exc:
            raise TransientProcessingError(f"Invalid Gemini Vision OCR JSON: {exc}") from exc
