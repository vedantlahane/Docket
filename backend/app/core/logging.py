"""Structured JSON logging with structlog, request contextvars, and secret/OCR redaction."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable
from typing import Any, cast

import structlog
from structlog.typing import EventDict, WrappedLogger

_SECRET_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "secret",
        "secret_key",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "cookie",
        "set_cookie",
        "set-cookie",
        "api_key",
        "llama_cloud_api_key",
        "llamaparse_api_key",
        "llm_api_key",
        "llm_fallback_api_key",
        "llm_tertiary_api_key",
        "x-api-key",
        "x_api_key",
        "pan",
        "aadhaar",
        "aadhar",
        "upi_id",
        "bank_account",
        "phone",
        "phone_number",
        "mobile",
    }
)
_OCR_TEXT_KEYS = frozenset(
    {
        "raw_text",
        "ocr_text",
        "document_text",
        "document_bytes",
        "raw_bytes",
        "file_bytes",
    }
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_API_KEY_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|gsk_[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,})\b"
)
_EMAIL_PII_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Negative lookarounds preserve 15-char corporate GSTINs while masking standalone 10-char PANs.
_PAN_RE = re.compile(r"(?<![0-9A-Za-z])[A-Z]{5}[0-9]{4}[A-Z](?![0-9A-Za-z])")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]\d{4}[\s-]\d{4}(?!\d)")
_PHONE_PII_RE = re.compile(
    r"(?:\+91[\s-]?[6-9]\d{4}[\s-]?\d{5}|(?i:\b(?:phone|mob(?:ile)?|tel|contact)\b\s*[:\-]?\s*)\+?\d[\d\s-]{7,13}\d)"
)
_UPI_RE = re.compile(
    r"\b[A-Za-z0-9.\-_]{2,}@(?:okaxis|okhdfcbank|okicici|oksbi|ybl|paytm|upi|ibl|axl|apl|fbl|icici)\b",
    re.IGNORECASE,
)
_BANK_ACCT_RE = re.compile(r"(?i)\b(?:a/c|acct|account|card)(?:\s+(?:no\.?|number|#))?\s*[:\-]?\s*\d{9,18}\b")


def scrub_pii_text(value: str) -> str:
    """Mask bearer tokens, API keys, emails, PAN, Aadhaar, phones, UPI IDs, and account numbers in free text."""
    masked = _BEARER_RE.sub("Bearer [REDACTED]", value)
    masked = _API_KEY_RE.sub("[REDACTED_KEY]", masked)
    masked = _UPI_RE.sub("[UPI_REDACTED]", masked)
    masked = _EMAIL_PII_RE.sub("[EMAIL_REDACTED]", masked)
    masked = _PAN_RE.sub("[PAN_REDACTED]", masked)
    masked = _AADHAAR_RE.sub("[AADHAAR_REDACTED]", masked)
    masked = _PHONE_PII_RE.sub("[PHONE_REDACTED]", masked)
    masked = _BANK_ACCT_RE.sub("[BANK_ACCT_REDACTED]", masked)
    return masked


def redact_value(value: Any, *, redact_sensitive: bool = True) -> Any:
    """Recursively redact secrets, bearer tokens, PII, and raw OCR/document payloads."""
    if not redact_sensitive:
        return value
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if key_lower in _SECRET_KEYS:
                sanitized[str(k)] = "[REDACTED]"
            elif key_lower in _OCR_TEXT_KEYS:
                sanitized[str(k)] = "[REDACTED_OCR_TEXT]"
            else:
                sanitized[str(k)] = redact_value(v, redact_sensitive=redact_sensitive)
        return sanitized
    if isinstance(value, list):
        return [redact_value(item, redact_sensitive=redact_sensitive) for item in value]
    if isinstance(value, tuple):
        return [redact_value(item, redact_sensitive=redact_sensitive) for item in value]
    if isinstance(value, str):
        return scrub_pii_text(value)
    return value


def _make_redaction_processor(
    redact_sensitive: bool,
) -> Callable[[WrappedLogger, str, EventDict], EventDict]:
    def _processor(_logger: WrappedLogger, _method_name: str, event_dict: EventDict) -> EventDict:
        if not redact_sensitive:
            return event_dict
        return cast(EventDict, redact_value(event_dict, redact_sensitive=True))

    return _processor


def bind_log_context(**kwargs: Any) -> None:
    """Bind request/claim/run context fields to structlog contextvars."""
    clean = {k: v for k, v in kwargs.items() if v is not None}
    if clean:
        structlog.contextvars.bind_contextvars(**clean)


def clear_log_context() -> None:
    """Clear bound structlog contextvars at request/job boundary."""
    structlog.contextvars.clear_contextvars()


def get_logger(name: str = "docket") -> structlog.stdlib.BoundLogger:
    """Return a structlog bound logger."""
    return structlog.stdlib.get_logger(name)


def configure_logging(debug: bool = False, redact_sensitive: bool = True) -> None:
    """Configure stdlib + structlog single-line JSON logging."""
    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        _make_redaction_processor(redact_sensitive),
    ]

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.DEBUG if debug else logging.INFO)
