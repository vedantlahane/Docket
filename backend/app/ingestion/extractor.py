"""PDF, DOCX, Markdown, and plain-text policy document extraction."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

from backend.app.core.exceptions import DomainValidationError


@dataclass(frozen=True)
class ExtractedPage:
    """Single extracted policy page preserving page number and detected headings."""

    page_number: int
    text: str
    headings: list[str] = field(default_factory=list)


def _extract_pdf_pages(data: bytes) -> list[ExtractedPage]:
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise DomainValidationError(f"Unable to read policy PDF: {exc}") from exc

    pages: list[ExtractedPage] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(ExtractedPage(page_number=idx, text=text))

    if not pages:
        try:
            import pymupdf

            with pymupdf.open(stream=data, filetype="pdf") as pdf_doc:
                for idx, mpage in enumerate(pdf_doc, start=1):
                    text = (mpage.get_text("text") or "").strip()
                    if text:
                        pages.append(ExtractedPage(page_number=idx, text=text))
        except Exception as exc:
            raise DomainValidationError(f"Unable to read policy PDF: {exc}") from exc

    if not pages:
        raise DomainValidationError("Policy PDF contains no extractable text.")
    return pages


def _has_page_break(paragraph: Paragraph) -> bool:
    for elem in paragraph._element.iter():
        if (
            elem.tag.endswith("}br")
            and elem.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}type") == "page"
        ):
            return True
    return False


def _extract_docx_pages(data: bytes) -> list[ExtractedPage]:
    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise DomainValidationError(f"Unable to read policy DOCX: {exc}") from exc

    pages: list[ExtractedPage] = []
    current_lines: list[str] = []
    current_headings: list[str] = []
    page_num = 1

    body = doc.element.body
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            style_name = (para.style.name if para.style else "") or ""

            if text:
                if style_name.startswith("Heading"):
                    level_digits = "".join(ch for ch in style_name if ch.isdigit())
                    hashes = "#" * min(max(int(level_digits or "1"), 1), 4)
                    current_lines.append(f"{hashes} {text}")
                    current_headings.append(text)
                else:
                    current_lines.append(text)

            if _has_page_break(para) and current_lines:
                pages.append(
                    ExtractedPage(
                        page_number=page_num,
                        text="\n".join(current_lines).strip(),
                        headings=list(current_headings),
                    )
                )
                current_lines.clear()
                current_headings.clear()
                page_num += 1

        elif isinstance(child, CT_Tbl):
            table = Table(child, doc)
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    current_lines.append(" | ".join(cells))

    if current_lines:
        pages.append(
            ExtractedPage(
                page_number=page_num,
                text="\n".join(current_lines).strip(),
                headings=list(current_headings),
            )
        )

    if not pages:
        raise DomainValidationError("Policy DOCX contains no extractable text.")
    return pages


def _extract_text_pages(data: bytes) -> list[ExtractedPage]:
    text = data.decode("utf-8", errors="replace").strip()
    if not text:
        raise DomainValidationError("Policy text document is empty.")

    raw_pages = [part.strip() for part in text.split("\f") if part.strip()]
    return [
        ExtractedPage(page_number=idx, text=page_text) for idx, page_text in enumerate(raw_pages, start=1)
    ]


def extract_policy_pages(*, filename: str, data: bytes) -> list[ExtractedPage]:
    """Extract page-preserving text from PDF, DOCX, Markdown, or plain-text policy files."""
    if not data:
        raise DomainValidationError("Policy document bytes are empty.")

    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _extract_pdf_pages(data)
    if ext == ".docx":
        return _extract_docx_pages(data)
    if ext in {".md", ".txt"}:
        return _extract_text_pages(data)
    raise DomainValidationError(f"Unsupported policy document format '{ext}' for text extraction.")
