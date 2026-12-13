"""Perceptual image hashing (256-bit dHash) for duplicate/edited bill screening."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps

HASH_SIZE = 16
IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"})


def _render_first_page_image(data: bytes, filename: str) -> Image.Image | None:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        try:
            import pymupdf

            with pymupdf.open(stream=data, filetype="pdf") as pdf_doc:
                if len(pdf_doc) == 0:
                    return None
                page = pdf_doc[0]
                pix = page.get_pixmap(dpi=150, alpha=False)
                return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        except Exception:
            return None

    if ext in IMAGE_EXTENSIONS:
        try:
            with Image.open(io.BytesIO(data)) as img:
                transposed = ImageOps.exif_transpose(img)
                return transposed.convert("L")
        except Exception:
            return None

    return None


def compute_image_dhash(data: bytes, filename: str, *, size: int = HASH_SIZE) -> str | None:
    """Compute a 256-bit (64-hex-char) difference hash for an image or first page of a PDF."""
    if not data:
        return None
    img = _render_first_page_image(data, filename)
    if img is None:
        return None

    try:
        gray = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
        raw = gray.tobytes()
        stride = size + 1
        bits = 0
        for y in range(size):
            row_offset = y * stride
            for x in range(size):
                bits = (bits << 1) | (1 if raw[row_offset + x] > raw[row_offset + x + 1] else 0)
        hex_width = (size * size) // 4
        return f"{bits:0{hex_width}x}"
    except Exception:
        return None


def dhash_hamming_distance(a: str | None, b: str | None) -> int | None:
    """Return Hamming bit distance between two equal-length hex dHash strings."""
    if not a or not b:
        return None
    clean_a = a.strip().lower()
    clean_b = b.strip().lower()
    if len(clean_a) != len(clean_b) or not clean_a:
        return None
    try:
        return (int(clean_a, 16) ^ int(clean_b, 16)).bit_count()
    except ValueError:
        return None
