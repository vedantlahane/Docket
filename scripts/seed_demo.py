"""Idempotent synthetic demo data seed script for Docket."""

from __future__ import annotations

import os
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

# Ensure repository root is importable when invoked as `python scripts/seed_demo.py`.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.core.config import Settings, get_settings  # noqa: E402
from backend.app.db.models import FxRate, Policy, PolicyRule, User  # noqa: E402
from backend.app.factory import build_runtime_container  # noqa: E402
from backend.app.schemas.auth import UserRegisterIn  # noqa: E402
from backend.app.schemas.claim import ClaimCreateIn, ClaimLineItemIn  # noqa: E402
from backend.app.schemas.common import UserRole  # noqa: E402
from backend.app.schemas.rule import PolicyRuleCreateIn  # noqa: E402
from backend.app.services.audit_service import AuditService  # noqa: E402
from backend.app.services.auth_service import AuthService  # noqa: E402
from backend.app.services.claim_service import ClaimService  # noqa: E402
from backend.app.services.policy_service import PolicyService  # noqa: E402
from backend.app.services.rule_service import RuleService  # noqa: E402

_STATIC_FX_RATES: tuple[tuple[str, str, str], ...] = (
    ("INR", "INR", "1.000000"),
    ("USD", "INR", "84.500000"),
    ("EUR", "INR", "90.250000"),
    ("GBP", "INR", "106.750000"),
)

_SAMPLE_POLICY_TEXT = (
    b"Section 1. Meals & Entertainment\n"
    b"Employee meals during business travel are reimbursed up to 75.00 USD per day. "
    b"Receipts are required for all meal expenses exceeding 15.00 USD.\n\n"
    b"Section 2. Lodging\n"
    b"Standard hotel stays are capped at 250.00 USD per night unless pre-approved by a reviewer.\n"
)


def _demo_credential() -> str:
    return os.getenv("DOCKET_DEMO_PASSWORD", "DocketDemo!2026")


def seed_demo_data(settings: Settings | None = None) -> dict[str, int]:
    """Populate static FX rates, demo users, sample policy/rules, and synthetic claims idempotently."""
    container = build_runtime_container(settings or get_settings())
    demo_secret = _demo_credential()
    created_counts = {"fx_rates": 0, "users": 0, "policies": 0, "rules": 0, "claims": 0}

    with container.session_factory() as db:
        for base_ccy, quote_ccy, rate_str in _STATIC_FX_RATES:
            exists = db.scalar(
                select(FxRate).where(
                    FxRate.base_currency == base_ccy,
                    FxRate.quote_currency == quote_ccy,
                    FxRate.version == "2026-Q4",
                )
            )
            if exists is None:
                db.add(
                    FxRate(
                        base_currency=base_ccy,
                        quote_currency=quote_ccy,
                        rate=Decimal(rate_str),
                        version="2026-Q4",
                        effective_date=date(2026, 10, 1),
                    )
                )
                created_counts["fx_rates"] += 1
        db.commit()

        users_by_email: dict[str, User] = {}
        demo_users = (
            ("admin@docket.local", "Demo Policy Admin", UserRole.ADMIN),
            ("reviewer@docket.local", "Demo Finance Reviewer", UserRole.REVIEWER),
            ("employee@docket.local", "Demo Employee", UserRole.EMPLOYEE),
        )
        for email, full_name, role in demo_users:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = AuthService.create_user(
                    db,
                    payload=UserRegisterIn(
                        email=email,
                        full_name=full_name,
                        password=demo_secret,
                        role=role,
                    ),
                    allow_privileged_roles=True,
                )
                created_counts["users"] += 1
            users_by_email[email] = user

        admin = users_by_email["admin@docket.local"]
        employee = users_by_email["employee@docket.local"]

        policy = db.scalar(
            select(Policy).where(Policy.title == "Corporate Travel & Expense Policy", Policy.version == "1.0")
        )
        if policy is None:
            policy = PolicyService.upload_policy(
                db,
                admin=admin,
                title="Corporate Travel & Expense Policy",
                category="travel",
                version="1.0",
                effective_date=date(2026, 1, 1),
                filename="corporate_travel_expense_v1.txt",
                content_type="text/plain",
                data=_SAMPLE_POLICY_TEXT,
                storage=container.storage,
                queue=container.queue,
                settings=container.settings,
            )
            created_counts["policies"] += 1
            container.ingestion_pipeline.ingest_policy(policy.id, actor=admin)

        rule_specs = (
            ("DEMO_MEALS_CAP", "Daily Business Meal Limit", "meals", "75.00", "15.00"),
            ("DEMO_LODGING_CAP", "Standard Lodging Nightly Cap", "lodging", "250.00", "25.00"),
        )
        for code, name, cat, max_amt, receipt_over in rule_specs:
            existing_rule = db.scalar(
                select(PolicyRule).where(PolicyRule.rule_code == code, PolicyRule.is_active.is_(True))
            )
            if existing_rule is None:
                rule = RuleService.create_rule(
                    db,
                    actor=admin,
                    payload=PolicyRuleCreateIn(
                        policy_id=policy.id,
                        rule_code=code,
                        name=name,
                        category=cat,
                        max_amount=Decimal(max_amt),
                        currency="USD",
                        requires_receipt_over=Decimal(receipt_over),
                        approval_role_required=UserRole.REVIEWER,
                        effective_date=date(2026, 1, 1),
                    ),
                )
                RuleService.verify_rule(db, rule_id=rule.id, actor=admin)
                created_counts["rules"] += 1

        demo_claims = (
            (
                "demo-claim-clean-1",
                ClaimCreateIn(
                    vendor_name="Metro Bistro",
                    invoice_number="INV-DEMO-101",
                    invoice_date=date(2026, 12, 1),
                    currency="USD",
                    subtotal=Decimal("42.00"),
                    tax_amount=Decimal("4.20"),
                    total_amount=Decimal("46.20"),
                    category="meals",
                    description="Client dinner during onsite sprint",
                    line_items=[
                        ClaimLineItemIn(
                            description="Dinner meal",
                            quantity=Decimal("1"),
                            unit_price=Decimal("42.00"),
                            amount=Decimal("42.00"),
                            category="meals",
                        )
                    ],
                    enqueue_processing=False,
                ),
            ),
            (
                "demo-claim-overlimit-2",
                ClaimCreateIn(
                    vendor_name="Grand Skyline Suites",
                    invoice_number="INV-DEMO-202",
                    invoice_date=date(2026, 12, 2),
                    currency="USD",
                    subtotal=Decimal("320.00"),
                    tax_amount=Decimal("32.00"),
                    total_amount=Decimal("352.00"),
                    category="lodging",
                    description="Conference hotel stay",
                    line_items=[
                        ClaimLineItemIn(
                            description="Executive suite 1 night",
                            quantity=Decimal("1"),
                            unit_price=Decimal("320.00"),
                            amount=Decimal("320.00"),
                            category="lodging",
                        )
                    ],
                    enqueue_processing=False,
                ),
            ),
        )
        for idem_key, claim_in in demo_claims:
            _, created = ClaimService.create_claim(
                db,
                submitter=employee,
                payload=claim_in,
                idempotency_key=idem_key,
                queue=container.queue,
                settings=container.settings,
            )
            if created:
                created_counts["claims"] += 1

        verify = AuditService.verify_chain(db)
        if not verify.intact:
            raise RuntimeError(f"Seeded audit hash chain failed verification: {verify.brokenReason}")

    container.engine.dispose()
    return created_counts


if __name__ == "__main__":
    summary = seed_demo_data()
    print(f"Seed complete (idempotent): {summary}")
