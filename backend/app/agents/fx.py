"""Static versioned FX conversion utilities (no live network calls; Decimal only)."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.exceptions import DomainValidationError
from backend.app.db.models import FxRate

STATIC_FX_VERSION = "2026-Q4"
STATIC_FX_EFFECTIVE_DATE = date(2026, 10, 1)

# 1 unit of currency -> INR (static versioned baseline, never fetched over network)
_STATIC_RATES_TO_INR: dict[str, Decimal] = {
    "INR": Decimal("1.000000"),
    "USD": Decimal("84.500000"),
    "EUR": Decimal("90.250000"),
    "GBP": Decimal("106.750000"),
    "SGD": Decimal("63.100000"),
    "AED": Decimal("23.010000"),
    "CAD": Decimal("60.800000"),
    "AUD": Decimal("55.200000"),
}


class FxConversionResult(BaseModel):
    """Typed currency conversion output with exact Decimal precision."""

    source_amount: Decimal
    source_currency: str
    target_amount: Decimal
    target_currency: str
    rate: Decimal
    version: str


def _lookup_rate_to_inr(
    currency: str,
    *,
    db: Session | None = None,
    version: str = STATIC_FX_VERSION,
) -> Decimal:
    ccy = currency.strip().upper()
    if ccy == "INR":
        return Decimal("1.000000")
    if db is not None:
        db_rate = db.scalar(
            select(FxRate.rate).where(
                FxRate.base_currency == ccy,
                FxRate.quote_currency == "INR",
                FxRate.version == version,
            )
        )
        if db_rate is not None:
            return Decimal(str(db_rate))
    static_rate = _STATIC_RATES_TO_INR.get(ccy)
    if static_rate is None:
        raise DomainValidationError(f"Unsupported currency '{ccy}' in static FX table ({version}).")
    return static_rate


def get_fx_rate(
    from_currency: str,
    to_currency: str,
    *,
    db: Session | None = None,
    version: str = STATIC_FX_VERSION,
) -> Decimal:
    """Compute Decimal conversion rate from `from_currency` to `to_currency`."""
    src = from_currency.strip().upper()
    dst = to_currency.strip().upper()
    if src == dst:
        return Decimal("1.000000")

    if db is not None:
        direct = db.scalar(
            select(FxRate.rate).where(
                FxRate.base_currency == src,
                FxRate.quote_currency == dst,
                FxRate.version == version,
            )
        )
        if direct is not None:
            return Decimal(str(direct))

    src_inr = _lookup_rate_to_inr(src, db=db, version=version)
    dst_inr = _lookup_rate_to_inr(dst, db=db, version=version)
    return (src_inr / dst_inr).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def convert_currency(
    amount: Decimal,
    from_currency: str,
    to_currency: str,
    *,
    db: Session | None = None,
    version: str = STATIC_FX_VERSION,
) -> FxConversionResult:
    """Convert monetary Decimal amount deterministically via static versioned FX rates."""
    src = from_currency.strip().upper()
    dst = to_currency.strip().upper()
    rate = get_fx_rate(src, dst, db=db, version=version)
    converted = (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return FxConversionResult(
        source_amount=amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        source_currency=src,
        target_amount=converted,
        target_currency=dst,
        rate=rate,
        version=version,
    )
