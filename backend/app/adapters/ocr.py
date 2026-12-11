"""OCR and structured invoice/reimbursement field extraction adapters."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol

from pypdf import PdfReader

_FIELD_PATTERNS: dict[str, re.Pattern[str]] = {
    "vendor_name": re.compile(r"(?im)^\s*(?:vendor|merchant|supplier)\s*[:\-]\s*(.+)$"),
    "invoice_number": re.compile(
        r"(?im)^\s*(?:invoice\s*(?:number|no\.?|#)|receipt\s*#)\s*[:\-]\s*([A-Za-z0-9\-_/]+)"
    ),
    "invoice_date": re.compile(
        r"(?im)^\s*(?:invoice\s*date|date)\s*[:\-]\s*(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})"
    ),
    "currency": re.compile(r"(?im)^\s*currency\s*[:\-]\s*([A-Za-z]{3})\b"),
    "subtotal": re.compile(
        r"(?im)^\s*subtotal\s*[:\-]\s*(?:INR|USD|EUR|GBP|Rs\.?)?\s*[₹$€£]?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    ),
    "tax_amount": re.compile(
        r"(?im)^\s*(?:tax|vat|gst)(?:\s*amount)?\s*[:\-]\s*(?:INR|USD|EUR|GBP|Rs\.?)?\s*[₹$€£]?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    ),
    "total_amount": re.compile(
        r"(?im)^\s*(?:grand\s*total|total(?:\s*amount)?)\s*[:\-]\s*(?:INR|USD|EUR|GBP|Rs\.?)?\s*[₹$€£]?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    ),
    "category": re.compile(r"(?im)^\s*category\s*[:\-]\s*([A-Za-z0-9_ \-]+)$"),
}


def _parse_date(raw: str) -> date | None:
    cleaned = raw.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def parse_invoice_fields(text: str) -> dict[str, Any]:
    """Extract normalized invoice/reimbursement fields from OCR text."""
    extracted: dict[str, Any] = {}
    if not text.strip():
        return extracted

    for field_name, pattern in _FIELD_PATTERNS.items():
        match = pattern.search(text)
        if not match:
            continue
        raw_val = match.group(1).strip()
        if field_name == "invoice_date":
            parsed_date = _parse_date(raw_val)
            if parsed_date is not None:
                extracted[field_name] = parsed_date.isoformat()
        elif field_name in {"subtotal", "tax_amount", "total_amount"}:
            parsed_dec = _parse_decimal(raw_val)
            if parsed_dec is not None:
                extracted[field_name] = f"{parsed_dec:.2f}"
        elif field_name == "currency":
            extracted[field_name] = raw_val.upper()
        elif field_name == "category":
            extracted[field_name] = raw_val.lower().replace(" ", "_")
        else:
            extracted[field_name] = raw_val
    return extracted


@dataclass(frozen=True)
class OcrExtractionResult:
    """Output emitted by an OCR adapter for a single claim document."""

    raw_text: str
    confidence: float
    extracted_fields: dict[str, Any]
    engine: str
    warnings: list[str] = field(default_factory=list)


class OcrAdapter(Protocol):
    """Contract for extracting raw text and normalized fields from claim documents."""

    def extract_document(
        self,
        *,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> OcrExtractionResult:
        """Extract text and candidate fields from uploaded bytes."""


class HybridOcrAdapter:
    """Extracts text from text/PDF documents directly and images via Tesseract when present."""

    def __init__(self, mode: Literal["auto", "tesseract", "text_only"] = "auto") -> None:
        self.mode = mode

    def _run_tesseract_on_image(self, data: bytes) -> OcrExtractionResult:
        tesseract_bin = shutil.which("tesseract")
        if not tesseract_bin or self.mode == "text_only":
            return OcrExtractionResult(
                raw_text="",
                confidence=0.1,
                extracted_fields={},
                engine="unavailable_tesseract",
                warnings=[
                    "Tesseract binary is not installed; image OCR requires manual review or tesseract."
                ],
            )
        try:
            proc = subprocess.run(
                [tesseract_bin, "stdin", "stdout", "--psm", "6"],
                input=data,
                capture_output=True,
                timeout=20,
                check=False,
            )
        except Exception as exc:
            return OcrExtractionResult(
                raw_text="",
                confidence=0.1,
                extracted_fields={},
                engine="tesseract_error",
                warnings=[f"Tesseract execution failed: {exc}"],
            )

        if proc.returncode != 0:
            stderr_msg = proc.stderr.decode("utf-8", errors="replace").strip()
            return OcrExtractionResult(
                raw_text="",
                confidence=0.1,
                extracted_fields={},
                engine="tesseract_error",
                warnings=[f"Tesseract returned exit code {proc.returncode}: {stderr_msg}"],
            )

        text = proc.stdout.decode("utf-8", errors="replace").strip()
        fields = parse_invoice_fields(text)
        confidence = 0.85 if len(text) >= 20 else (0.45 if text else 0.1)
        return OcrExtractionResult(
            raw_text=text,
            confidence=confidence,
            extracted_fields=fields,
            engine="tesseract",
        )

    def extract_document(
        self,
        *,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> OcrExtractionResult:
        del content_type
        ext = Path(filename).suffix.lower()

        if ext in {".txt", ".md"}:
            text = data.decode("utf-8", errors="replace").strip()
            fields = parse_invoice_fields(text)
            conf = 0.98 if text else 0.1
            return OcrExtractionResult(
                raw_text=text,
                confidence=conf,
                extracted_fields=fields,
                engine="plain_text",
            )

        if ext == ".pdf":
            try:
                reader = PdfReader(io.BytesIO(data))
                page_texts = [(page.extract_text() or "").strip() for page in reader.pages]
                text = "\n".join(part for part in page_texts if part).strip()
                fields = parse_invoice_fields(text)
                if len(text) >= 10:
                    return OcrExtractionResult(
                        raw_text=text,
                        confidence=0.92,
                        extracted_fields=fields,
                        engine="pypdf",
                    )
                return OcrExtractionResult(
                    raw_text=text,
                    confidence=0.2,
                    extracted_fields=fields,
                    engine="pypdf_empty",
                    warnings=["PDF contains little or no selectable text (scanned PDF requires OCR)."],
                )
            except Exception as exc:
                return OcrExtractionResult(
                    raw_text="",
                    confidence=0.05,
                    extracted_fields={},
                    engine="pypdf_error",
                    warnings=[f"Failed to parse PDF document: {exc}"],
                )

        if ext in {".png", ".jpg", ".jpeg"}:
            return self._run_tesseract_on_image(data)

        # Fallback for .docx or other binary types until Part 3 adds full DOCX parser
        decoded = data.decode("utf-8", errors="ignore").strip()
        fields = parse_invoice_fields(decoded)
        return OcrExtractionResult(
            raw_text=decoded,
            confidence=0.6 if fields else 0.25,
            extracted_fields=fields,
            engine="fallback_bytes",
        )
