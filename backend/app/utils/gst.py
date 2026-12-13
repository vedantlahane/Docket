"""Indian GST validation utilities: GSTIN format, mod-36 checksum, state codes, and tax breakup."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

GSTIN_PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_CHECK_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman and Diu",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (old)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
    "99": "Centre Jurisdiction",
}


def clean_gstin(raw: str | None) -> str | None:
    """Normalize GSTIN string by stripping whitespace/hyphens and upper-casing."""
    if not raw:
        return None
    cleaned = re.sub(r"[\s\-]+", "", str(raw)).upper()
    return cleaned or None


def gstin_check_char(first14: str) -> str:
    """Compute Indian GST portal mod-36 checksum character over the first 14 characters."""
    total = 0
    for idx, ch in enumerate(first14):
        val = _CHECK_CHARS.index(ch)
        product = val * (2 if idx % 2 else 1)
        total += (product // 36) + (product % 36)
    return _CHECK_CHARS[(36 - (total % 36)) % 36]


def gstin_format_ok(gstin: str | None) -> bool:
    """Check whether `gstin` conforms to the 15-character Indian GSTIN regex."""
    cleaned = clean_gstin(gstin)
    return bool(cleaned and GSTIN_PATTERN.match(cleaned))


def gstin_state(gstin: str | None) -> str | None:
    """Return 2-digit GSTIN state code if recognized, else None."""
    cleaned = clean_gstin(gstin)
    if not cleaned or len(cleaned) < 2:
        return None
    code = cleaned[:2]
    return code if code in STATE_CODES else None


def gstin_checksum_ok(gstin: str | None) -> bool:
    """Return True if GSTIN format, state code, and mod-36 check digit all validate."""
    cleaned = clean_gstin(gstin)
    if not cleaned or not gstin_format_ok(cleaned) or gstin_state(cleaned) is None:
        return False
    return gstin_check_char(cleaned[:14]) == cleaned[14]


def _dec(val: Any) -> Decimal:
    if val is None or val == "":
        return Decimal("0.00")
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def normalize_gst_breakup(
    raw_breakup: dict[str, Any] | None,
    *,
    vendor_gstin: str | None = None,
    buyer_gstin: str | None = None,
) -> dict[str, Any]:
    """Normalize CGST/SGST/IGST/CESS components, splitting combined GST when state codes exist."""
    raw = raw_breakup or {}
    cgst = _dec(raw.get("cgst"))
    sgst = _dec(raw.get("sgst"))
    igst = _dec(raw.get("igst"))
    cess = _dec(raw.get("cess"))
    other_tax = _dec(raw.get("other_tax"))
    note: str | None = None

    vendor_state = gstin_state(vendor_gstin)
    buyer_state = gstin_state(buyer_gstin)
    if other_tax > Decimal("0.00") and cgst == sgst == igst == Decimal("0.00") and vendor_state is not None:
        if buyer_state is not None and buyer_state != vendor_state:
            igst = other_tax
            note = f"Combined GST {other_tax:.2f} classified as IGST (inter-state {vendor_state} -> {buyer_state})."
        else:
            half = (other_tax / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cgst = half
            sgst = (other_tax - half).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            note = f"Combined GST {other_tax:.2f} split into CGST {cgst:.2f} + SGST {sgst:.2f}."
        other_tax = Decimal("0.00")

    gst_total = (cgst + sgst + igst).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = (gst_total + cess + other_tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "cgst": cgst,
        "sgst": sgst,
        "igst": igst,
        "cess": cess,
        "other_tax": other_tax,
        "gst_total": gst_total,
        "total": total,
        "vendor_state": vendor_state,
        "buyer_state": buyer_state,
        "note": note,
    }
