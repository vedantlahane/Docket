"""OCR and structured invoice/reimbursement field extraction adapters."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
from PIL import Image, ImageOps
from pypdf import PdfReader

_FIELD_PATTERNS: dict[str, re.Pattern[str]] = {
    "vendor_name": re.compile(r"(?im)^\s*(?:vendor|merchant|supplier)\s*[:\-]\s*(.+)$"),
    "vendor_gstin": re.compile(r"(?im)^\s*(?:seller\s+)?gstin\s*[:\-]\s*([0-9A-Za-z\-\s]{15,18})\b"),
    "buyer_gstin": re.compile(r"(?im)^\s*buyer\s+gstin\s*[:\-]\s*([0-9A-Za-z\-\s]{15,18})\b"),
    "invoice_number": re.compile(
        r"(?im)^\s*(?:invoice\s*(?:number|no\.?|#)|receipt\s*#)\s*[:\-]\s*([A-Za-z0-9\-_/]+)"
    ),
    "invoice_date": re.compile(
        r"(?im)^\s*(?:invoice\s*date|date)\s*[:\-]\s*(\d{4}-\d{2}-\d{2}|\d{2}[/\-.]\d{2}[/\-.]\d{2,4})"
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

_WATERMARK_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("void", re.compile(r"(?i)\bvoid(?:ed)?\b")),
    ("cancelled", re.compile(r"(?i)\b(cancelled|canceled|refunded)\b")),
    ("proforma", re.compile(r"(?i)\b(proforma(?:\s+invoice)?|quotation|estimate)\b")),
    (
        "duplicate_copy",
        re.compile(r"(?i)\b(duplicate\s+copy|customer\s+copy\s*-\s*duplicate|reprint)\b"),
    ),
    (
        "sample",
        re.compile(
            r"(?i)\b(not\s+(?:valid\s+)?for\s+payment|sample(?:\s+(?:document|invoice|bill|receipt))?|specimen)\b"
        ),
    ),
)


def detect_watermark_status(text: str) -> tuple[str, str | None]:
    """Detect watermark/stamp markings (SAMPLE, VOID, CANCELLED, PROFORMA, DUPLICATE COPY) in OCR text."""
    if not text or not text.strip():
        return "original", None
    for status_name, pattern in _WATERMARK_RULES:
        match = pattern.search(text)
        if match:
            return status_name, match.group(0).strip()
    return "original", None


def _parse_date(raw: str) -> date | None:
    cleaned = raw.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y", "%d/%m/%y", "%d-%m-%y"):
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
        elif field_name in {"vendor_gstin", "buyer_gstin"}:
            extracted[field_name] = re.sub(r"[\s\-]+", "", raw_val).upper()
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
    document_status: str = "original"
    document_status_evidence: str | None = None
    discount: Decimal = Decimal("0.00")
    round_off: Decimal = Decimal("0.00")
    gst_breakup: dict[str, str] = field(default_factory=dict)
    line_items: list[dict[str, Any]] = field(default_factory=list)
    token_usage: dict[str, int] = field(
        default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    )
    cost_inr: float = 0.0
    used_fallback: bool = False
    model_used: str | None = None


def _prepare_png_bytes(data: bytes, *, max_side: int = 1600) -> bytes | None:
    try:
        with Image.open(io.BytesIO(data)) as img:
            transposed = ImageOps.exif_transpose(img).convert("RGB")
            w, h = transposed.size
            if max(w, h) > max_side:
                scale = max_side / float(max(w, h))
                transposed = transposed.resize(
                    (max(1, int(w * scale)), max(1, int(h * scale))),
                    Image.Resampling.LANCZOS,
                )
            buf = io.BytesIO()
            transposed.save(buf, format="PNG")
            return buf.getvalue()
    except Exception:
        return None


def _render_pdf_pages_png(data: bytes, *, max_pages: int = 5, dpi: int = 200) -> list[bytes]:
    try:
        import pymupdf

        pages_png: list[bytes] = []
        with pymupdf.open(stream=data, filetype="pdf") as pdf_doc:
            for page_idx in range(min(len(pdf_doc), max_pages)):
                pix = pdf_doc[page_idx].get_pixmap(dpi=dpi, alpha=False)
                pages_png.append(pix.tobytes("png"))
        return pages_png
    except Exception:
        return []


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
    """OCR pipeline: pypdf native text -> PyMuPDF/Tesseract -> LlamaParse v2 -> Vision LLM fallback."""

    def __init__(
        self,
        mode: Literal["auto", "hybrid", "tesseract", "text_only"] = "auto",
        *,
        max_pdf_pages: int = 5,
        min_confidence: float = 0.5,
        vision_provider: Any | None = None,
        llamaparse_api_key: str | None = None,
        llamaparse_base_url: str = "https://api.cloud.llamaindex.ai",
        llamaparse_tier: str = "agentic",
        llamaparse_timeout_seconds: float = 30.0,
    ) -> None:
        self.mode = mode
        self.max_pdf_pages = max(1, max_pdf_pages)
        self.min_confidence = min_confidence
        self.vision_provider = vision_provider
        self.llamaparse_api_key = (llamaparse_api_key or "").strip() or None
        self.llamaparse_base_url = llamaparse_base_url.rstrip("/")
        self.llamaparse_tier = llamaparse_tier.strip() or "agentic"
        self.llamaparse_timeout_seconds = max(5.0, float(llamaparse_timeout_seconds))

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
        doc_status, doc_evidence = detect_watermark_status(text)
        confidence = 0.85 if len(text) >= 20 else (0.45 if text else 0.1)
        return OcrExtractionResult(
            raw_text=text,
            confidence=confidence,
            extracted_fields=fields,
            engine="tesseract",
            document_status=doc_status,
            document_status_evidence=doc_evidence,
        )

    def _extract_via_llamaparse(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str,
    ) -> OcrExtractionResult | None:
        if self.mode in {"text_only", "tesseract"} or not self.llamaparse_api_key:
            return None
        headers = {"Authorization": f"Bearer {self.llamaparse_api_key}"}
        upload_url = f"{self.llamaparse_base_url}/api/v2/parse/upload"
        config_json = json.dumps({"tier": self.llamaparse_tier, "version": "latest"})
        deadline = time.monotonic() + self.llamaparse_timeout_seconds

        try:
            with httpx.Client(timeout=min(self.llamaparse_timeout_seconds, 20.0)) as client:
                up = client.post(
                    upload_url,
                    headers=headers,
                    files={"file": (filename, data, content_type or "application/octet-stream")},
                    data={"configuration": config_json},
                )
                up.raise_for_status()
                up_json = up.json()
                job_id = str(up_json.get("id") or (up_json.get("job") or {}).get("id") or "").strip()
                if not job_id:
                    return OcrExtractionResult(
                        raw_text="",
                        confidence=0.1,
                        extracted_fields={},
                        engine="llamaparse_error",
                        warnings=["LlamaParse upload succeeded without returning a job id."],
                        used_fallback=True,
                    )

                poll_url = f"{self.llamaparse_base_url}/api/v2/parse/{job_id}?expand=markdown"
                payload: dict[str, Any] = {}
                while time.monotonic() < deadline:
                    poll = client.get(poll_url, headers={**headers, "Accept": "application/json"})
                    poll.raise_for_status()
                    payload = poll.json()
                    status_str = str(
                        (payload.get("job") or {}).get("status") or payload.get("status") or ""
                    ).lower()
                    if status_str in {"completed", "success"}:
                        break
                    if status_str in {"failed", "error", "cancelled"}:
                        return OcrExtractionResult(
                            raw_text="",
                            confidence=0.1,
                            extracted_fields={},
                            engine="llamaparse_error",
                            warnings=[f"LlamaParse job {job_id} ended with status '{status_str}'."],
                            used_fallback=True,
                        )
                    time.sleep(1.0)
                else:
                    return OcrExtractionResult(
                        raw_text="",
                        confidence=0.1,
                        extracted_fields={},
                        engine="llamaparse_error",
                        warnings=[f"LlamaParse job {job_id} timed out."],
                        used_fallback=True,
                    )
        except Exception as exc:
            return OcrExtractionResult(
                raw_text="",
                confidence=0.1,
                extracted_fields={},
                engine="llamaparse_error",
                warnings=[f"LlamaParse request failed: {exc}"],
                used_fallback=True,
            )

        md_block = payload.get("markdown") or {}
        pages = md_block.get("pages") if isinstance(md_block, dict) else []
        page_texts = [
            str(p.get("markdown") or "").strip()
            for p in (pages or [])
            if isinstance(p, dict) and str(p.get("markdown") or "").strip()
        ]
        raw_text = "\n\n".join(page_texts).strip()
        if not raw_text and isinstance(payload.get("markdown"), str):
            raw_text = payload["markdown"].strip()
        if not raw_text:
            return None

        cleaned_for_regex = re.sub(r"[*#`]+", "", raw_text)
        cleaned_for_regex = cleaned_for_regex.replace("|", " : ")
        fields = parse_invoice_fields(cleaned_for_regex)
        doc_status, doc_evidence = detect_watermark_status(raw_text)
        conf = 0.9 if len(fields) >= 3 else (0.78 if len(raw_text) >= 40 else 0.45)
        return OcrExtractionResult(
            raw_text=raw_text,
            confidence=conf,
            extracted_fields=fields,
            engine="llamaparse",
            document_status=doc_status,
            document_status_evidence=doc_evidence,
            model_used=f"llamaparse:{self.llamaparse_tier}",
        )

    def _extract_via_vision(self, images_png: list[bytes], filename: str) -> OcrExtractionResult | None:
        if self.mode == "text_only" or self.vision_provider is None or not images_png:
            return None
        extractor = getattr(self.vision_provider, "extract_receipt_vision", None)
        if extractor is None:
            return None
        try:
            vis = extractor(images_png=images_png, filename=filename)
        except Exception as exc:
            return OcrExtractionResult(
                raw_text="",
                confidence=0.1,
                extracted_fields={},
                engine="vision_error",
                warnings=[f"Vision OCR fallback failed: {exc}"],
                used_fallback=True,
            )

        if getattr(vis, "used_fallback", False) and not (
            getattr(vis, "vendor_name", None)
            or getattr(vis, "total_amount", None) is not None
            or getattr(vis, "document_status", "original") != "original"
        ):
            return None

        extracted: dict[str, Any] = {}
        if vis.vendor_name:
            extracted["vendor_name"] = vis.vendor_name.strip()
        if vis.vendor_gstin:
            extracted["vendor_gstin"] = re.sub(r"[\s\-]+", "", vis.vendor_gstin).upper()
        if vis.buyer_gstin:
            extracted["buyer_gstin"] = re.sub(r"[\s\-]+", "", vis.buyer_gstin).upper()
        if vis.invoice_number:
            extracted["invoice_number"] = vis.invoice_number.strip()
        if vis.invoice_date:
            parsed_dt = _parse_date(vis.invoice_date)
            if parsed_dt is not None:
                extracted["invoice_date"] = parsed_dt.isoformat()
        if vis.currency:
            ccy = vis.currency.strip().upper()
            aliases = {"RS": "INR", "RS.": "INR", "₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
            extracted["currency"] = aliases.get(ccy, ccy)
        if vis.subtotal is not None:
            extracted["subtotal"] = f"{Decimal(str(vis.subtotal)):.2f}"
        tax_total = vis.tax.total if vis.tax is not None else 0.0
        if tax_total > 0 or vis.subtotal is not None:
            extracted["tax_amount"] = f"{Decimal(str(tax_total)):.2f}"
        if vis.total_amount is not None:
            extracted["total_amount"] = f"{Decimal(str(vis.total_amount)):.2f}"
        if vis.expense_category:
            extracted["category"] = vis.expense_category.strip().lower().replace(" ", "_")

        gst_breakup: dict[str, str] = {}
        if vis.tax is not None:
            for k in ("cgst", "sgst", "igst", "cess", "other_tax"):
                val = getattr(vis.tax, k, None)
                if val is not None and val > 0:
                    gst_breakup[k] = f"{Decimal(str(val)):.2f}"

        line_items: list[dict[str, Any]] = []
        for it in getattr(vis, "line_items", []):
            amt = it.amount if it.amount is not None else ((it.quantity or 1.0) * (it.unit_price or 0.0))
            qty = it.quantity if it.quantity and it.quantity > 0 else 1.0
            unit_p = it.unit_price if it.unit_price is not None else (amt / qty if qty else 0.0)
            line_items.append(
                {
                    "description": it.description,
                    "quantity": f"{Decimal(str(qty)):.2f}",
                    "unit_price": f"{Decimal(str(unit_p)):.2f}",
                    "amount": f"{Decimal(str(amt)):.2f}",
                    "category": it.category,
                }
            )

        doc_status = getattr(vis, "document_status", "original")
        doc_evidence = getattr(vis, "document_status_evidence", None)
        if doc_status == "original" and vis.raw_text:
            doc_status, doc_evidence = detect_watermark_status(vis.raw_text)

        conf = float(vis.confidence) if getattr(vis, "is_receipt", True) else min(0.15, float(vis.confidence))
        warnings: list[str] = []
        if not getattr(vis, "is_receipt", True):
            warnings.append("Document does not appear to be a receipt or invoice.")

        return OcrExtractionResult(
            raw_text=vis.raw_text or "",
            confidence=conf,
            extracted_fields=extracted,
            engine="vision_llm",
            warnings=warnings,
            document_status=doc_status,
            document_status_evidence=doc_evidence,
            discount=Decimal(str(vis.discount or 0.0)).quantize(Decimal("0.01")),
            round_off=Decimal(str(vis.round_off or 0.0)).quantize(Decimal("0.01")),
            gst_breakup=gst_breakup,
            line_items=line_items,
            token_usage=dict(getattr(vis, "token_usage", {}) or {}),
            cost_inr=float(getattr(vis, "cost_inr", 0.0)),
            used_fallback=bool(getattr(vis, "used_fallback", False)),
            model_used=getattr(vis, "model_used", None),
        )

    def extract_document(
        self,
        *,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> OcrExtractionResult:
        ext = Path(filename).suffix.lower()

        if ext in {".txt", ".md"}:
            text = data.decode("utf-8", errors="replace").strip()
            fields = parse_invoice_fields(text)
            doc_status, doc_evidence = detect_watermark_status(text)
            conf = 0.98 if text else 0.1
            return OcrExtractionResult(
                raw_text=text,
                confidence=conf,
                extracted_fields=fields,
                engine="plain_text",
                document_status=doc_status,
                document_status_evidence=doc_evidence,
            )

        if ext == ".pdf":
            try:
                reader = PdfReader(io.BytesIO(data))
                page_texts = [(page.extract_text() or "").strip() for page in reader.pages]
                text = "\n".join(part for part in page_texts if part).strip()
                fields = parse_invoice_fields(text)
                doc_status, doc_evidence = detect_watermark_status(text)
                if len(text) >= 10:
                    if self.mode == "hybrid" and len(fields) < 2:
                        rendered = _render_pdf_pages_png(data, max_pages=self.max_pdf_pages)
                        vision_res = self._extract_via_vision(rendered, filename)
                        if vision_res is not None:
                            return vision_res
                    return OcrExtractionResult(
                        raw_text=text,
                        confidence=0.92,
                        extracted_fields=fields,
                        engine="pypdf",
                        document_status=doc_status,
                        document_status_evidence=doc_evidence,
                    )

                if self.mode != "text_only":
                    lp_res = self._extract_via_llamaparse(
                        data=data, filename=filename, content_type=content_type or "application/pdf"
                    )
                    if lp_res is not None and lp_res.engine == "llamaparse":
                        return lp_res
                    rendered_pages = _render_pdf_pages_png(data, max_pages=self.max_pdf_pages)
                    if rendered_pages:
                        tess_texts: list[str] = []
                        best_conf = 0.0
                        for pg_png in rendered_pages:
                            t_res = self._run_tesseract_on_image(pg_png)
                            if t_res.raw_text:
                                tess_texts.append(t_res.raw_text)
                            best_conf = max(best_conf, t_res.confidence)
                        combined_tess = "\n".join(tess_texts).strip()
                        if combined_tess and best_conf >= self.min_confidence:
                            t_status, t_ev = detect_watermark_status(combined_tess)
                            return OcrExtractionResult(
                                raw_text=combined_tess,
                                confidence=best_conf,
                                extracted_fields=parse_invoice_fields(combined_tess),
                                engine="pymupdf_tesseract",
                                document_status=t_status,
                                document_status_evidence=t_ev,
                            )
                        vision_res = self._extract_via_vision(rendered_pages, filename)
                        if vision_res is not None:
                            return vision_res

                return OcrExtractionResult(
                    raw_text=text,
                    confidence=0.2,
                    extracted_fields=fields,
                    engine="pypdf_empty",
                    warnings=["PDF contains little or no selectable text (scanned PDF requires OCR)."],
                )
            except Exception as exc:
                if self.mode != "text_only":
                    lp_res = self._extract_via_llamaparse(
                        data=data, filename=filename, content_type=content_type or "application/pdf"
                    )
                    if lp_res is not None and lp_res.engine == "llamaparse":
                        return lp_res
                    rendered_pages = _render_pdf_pages_png(data, max_pages=self.max_pdf_pages)
                    if rendered_pages:
                        vision_res = self._extract_via_vision(rendered_pages, filename)
                        if vision_res is not None:
                            return vision_res
                return OcrExtractionResult(
                    raw_text="",
                    confidence=0.05,
                    extracted_fields={},
                    engine="pypdf_error",
                    warnings=[f"Failed to parse PDF document: {exc}"],
                )

        if ext in {".png", ".jpg", ".jpeg", ".webp"}:
            tess_res = self._run_tesseract_on_image(data)
            img_lp_res: OcrExtractionResult | None = None
            if self.mode != "text_only" and (
                tess_res.confidence < self.min_confidence
                or (self.mode == "hybrid" and len(tess_res.extracted_fields) < 3)
            ):
                img_lp_res = self._extract_via_llamaparse(
                    data=data, filename=filename, content_type=content_type or "image/png"
                )
                if (
                    img_lp_res is not None
                    and img_lp_res.engine == "llamaparse"
                    and img_lp_res.confidence >= self.min_confidence
                    and len(img_lp_res.extracted_fields) >= 2
                ):
                    return img_lp_res
                png_frame = _prepare_png_bytes(data)
                if png_frame is not None:
                    vision_res = self._extract_via_vision([png_frame], filename)
                    if vision_res is not None and vision_res.engine == "vision_llm":
                        return vision_res
                    extra_warnings = [
                        *(img_lp_res.warnings if img_lp_res is not None else []),
                        *(vision_res.warnings if vision_res is not None else []),
                    ]
                    if img_lp_res is not None and img_lp_res.engine == "llamaparse" and img_lp_res.raw_text:
                        return img_lp_res
                    if extra_warnings:
                        return OcrExtractionResult(
                            raw_text=tess_res.raw_text,
                            confidence=tess_res.confidence,
                            extracted_fields=tess_res.extracted_fields,
                            engine=tess_res.engine
                            if tess_res.raw_text
                            else (
                                vision_res.engine
                                if vision_res is not None
                                else (img_lp_res.engine if img_lp_res is not None else tess_res.engine)
                            ),
                            warnings=[*tess_res.warnings, *extra_warnings],
                            used_fallback=True,
                        )
            return tess_res

        decoded = data.decode("utf-8", errors="ignore").strip()
        fields = parse_invoice_fields(decoded)
        doc_status, doc_evidence = detect_watermark_status(decoded)
        return OcrExtractionResult(
            raw_text=decoded,
            confidence=0.6 if fields else 0.25,
            extracted_fields=fields,
            engine="fallback_bytes",
            document_status=doc_status,
            document_status_evidence=doc_evidence,
        )
