"""Idempotent default organization and baseline category seeding helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config_engine.constants import (
    DEFAULT_CATEGORY_DEFINITIONS,
    DEFAULT_TENANT_ID,
    DEFAULT_TENANT_NAME,
    DEFAULT_TENANT_SLUG,
)
from backend.app.db.models import ExpenseCategory, Organization


def seed_baseline_categories(db: Session, *, tenant_id: UUID) -> int:
    """Seed baseline expense categories for a tenant when it has none yet."""
    existing = db.scalar(select(ExpenseCategory.id).where(ExpenseCategory.tenant_id == tenant_id).limit(1))
    if existing is not None:
        return 0
    created = 0
    for cat in DEFAULT_CATEGORY_DEFINITIONS:
        raw_aliases = cat["aliases"]
        aliases = [str(a) for a in raw_aliases] if isinstance(raw_aliases, list) else []
        raw_order = cat["display_order"]
        order = int(raw_order) if isinstance(raw_order, (int, str)) else 100
        db.add(
            ExpenseCategory(
                tenant_id=tenant_id,
                code=str(cat["code"]),
                label=str(cat["label"]),
                canonical_archetype=str(cat["canonical_archetype"]),
                aliases_json=aliases,
                display_order=order,
                requires_receipt_default=True,
                is_active=True,
            )
        )
        created += 1
    db.flush()
    return created


def ensure_default_organization(db: Session) -> Organization:
    """Ensure the backwards-compatible default organization and baseline categories exist."""
    org = db.get(Organization, DEFAULT_TENANT_ID)
    if org is None:
        org = db.scalar(select(Organization).where(Organization.slug == DEFAULT_TENANT_SLUG))
    if org is None:
        org = Organization(
            id=DEFAULT_TENANT_ID,
            slug=DEFAULT_TENANT_SLUG,
            name=DEFAULT_TENANT_NAME,
            is_active=True,
            default_currency="INR",
            country_code="IN",
            tax_regime="india_gst",
            settings_json={},
        )
        db.add(org)
        db.flush()
    seed_baseline_categories(db, tenant_id=org.id)
    return org
