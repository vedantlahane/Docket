"""Section-aware policy chunking preserving section titles and page numbers."""

from __future__ import annotations

import re

from backend.app.ingestion.extractor import ExtractedPage
from backend.app.schemas.policy import PolicyChunkIn

_MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*$")
_NUMBERED_HEADING_RE = re.compile(
    r"^\s*(?:section\s+)?\d+(?:\.\d+)*[\.\):]?\s+[A-Z][A-Za-z0-9 &/\-]{2,80}\s*$",
    re.IGNORECASE,
)


def _detect_heading(line: str) -> str | None:
    stripped = line.strip()
    if not stripped:
        return None

    md_match = _MD_HEADING_RE.match(stripped)
    if md_match:
        return md_match.group(2).strip()

    if len(stripped) <= 90 and not stripped.endswith("."):
        if _NUMBERED_HEADING_RE.match(stripped):
            return stripped
        alpha_chars = [ch for ch in stripped if ch.isalpha()]
        if len(alpha_chars) >= 4 and stripped.upper() == stripped and "|" not in stripped:
            return stripped.title()
    return None


def _split_long_block(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    text_len = len(text)
    while start < text_len:
        end = min(text_len, start + max_chars)
        if end < text_len:
            # Prefer breaking on paragraph, sentence, or whitespace boundary
            for sep in ("\n\n", "\n", ". ", " "):
                boundary = text.rfind(sep, start + max_chars // 2, end)
                if boundary > start:
                    end = boundary + (1 if sep == ". " else 0)
                    break
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= text_len:
            break
        start = max(end - overlap_chars, start + 1)
    return chunks


def chunk_policy_pages(
    pages: list[ExtractedPage],
    *,
    max_chars: int = 900,
    overlap_chars: int = 120,
) -> list[PolicyChunkIn]:
    """Split extracted policy pages into section-aware chunks with page/section metadata."""
    chunks: list[PolicyChunkIn] = []
    current_section = "General"

    for page in pages:
        sections_on_page: list[tuple[str, list[str]]] = []
        active_lines: list[str] = []

        for raw_line in page.text.splitlines():
            heading = _detect_heading(raw_line)
            if heading is not None:
                if active_lines:
                    sections_on_page.append((current_section, active_lines))
                    active_lines = []
                current_section = heading
            elif raw_line.strip():
                active_lines.append(raw_line.strip())

        if active_lines:
            sections_on_page.append((current_section, active_lines))

        for section_title, lines in sections_on_page:
            body_text = "\n".join(lines).strip()
            if not body_text:
                continue
            for piece in _split_long_block(body_text, max_chars=max_chars, overlap_chars=overlap_chars):
                chunks.append(
                    PolicyChunkIn(
                        section=section_title[:200],
                        page_number=page.page_number,
                        content=piece,
                        metadata_json={
                            "section": section_title[:200],
                            "page_number": page.page_number,
                            "char_count": len(piece),
                        },
                    )
                )
    return chunks
