"""Tests for Alembic reversible migrations and tamper-evident audit hash chain."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError, IntegrityError

from alembic import command
from backend.app.db.session import create_db_engine, install_audit_immutability_triggers
from backend.app.schemas.common import ActorType
from backend.app.services.audit_service import AuditService


def test_alembic_upgrade_downgrade_upgrade_roundtrip(tmp_path: Path) -> None:
    """Verify 0001 initial migration applies cleanly, rolls back completely, and re-applies."""
    db_file = tmp_path / "alembic_roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    command.check(cfg)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.check(cfg)

    engine = create_db_engine(db_url)
    with engine.connect() as conn:
        tables = {
            row[0]
            for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
        }
    assert {"users", "claims", "audit_events", "refresh_tokens", "idempotency_keys"} <= tables
    engine.dispose()


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_URL"),
    reason="Set TEST_POSTGRES_URL to run PostgreSQL migration & audit trigger verification.",
)
def test_postgres_alembic_roundtrip_and_audit_trigger(tmp_path: Path) -> None:
    """Run reversible Alembic upgrade/downgrade/upgrade, audit chain, and trigger tests on PostgreSQL."""
    from backend.app.core.config import Settings
    from backend.app.factory import create_app
    from backend.app.schemas.auth import UserRegisterIn
    from backend.app.schemas.common import UserRole
    from backend.app.services.auth_service import AuthService

    pg_url = os.environ["TEST_POSTGRES_URL"]
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", pg_url)

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.check(cfg)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    pg_app = create_app(
        Settings(
            app_env="test",
            database_url=pg_url,
            local_storage_dir=tmp_path / "pg_s3",
            faiss_index_path=tmp_path / "pg_faiss" / "policies.index",
            llm_provider="fallback",
        )
    )
    with pg_app.state.session_factory() as db:
        AuthService.create_user(
            db,
            payload=UserRegisterIn(
                email="pg.reviewer@example.com",
                full_name="PG Reviewer",
                password="Password123!",
                role=UserRole.REVIEWER,
            ),
            allow_privileged_roles=True,
        )

    with TestClient(pg_app) as pg_client:
        login = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "pg.reviewer@example.com", "password": "Password123!"},
        )
        assert login.status_code == 200
        hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}
        claim = pg_client.post(
            "/api/v1/claims",
            headers={**hdrs, "Idempotency-Key": "pg-idem-1"},
            json={
                "vendor_name": "PG Vendor",
                "invoice_number": "PG-001",
                "invoice_date": "2026-12-01",
                "currency": "USD",
                "subtotal": "50.00",
                "tax_amount": "5.00",
                "total_amount": "55.00",
                "category": "meals",
            },
        )
        assert claim.status_code == 201
        verify = pg_client.get("/api/v1/audit/verify", headers=hdrs)
        assert verify.status_code == 200
        assert verify.json()["intact"] is True
        assert verify.json()["checkedCount"] >= 3

        # Quality-gate interrupt on PostgresSaver, then resume from a brand-new app instance
        incomplete = pg_client.post(
            "/api/v1/claims",
            headers=hdrs,
            json={
                "currency": "USD",
                "total_amount": "0.00",
                "category": "meals",
                "enqueue_processing": False,
            },
        ).json()
        p1 = pg_client.post(f"/api/v1/claims/{incomplete['id']}/process", headers=hdrs)
        assert p1.status_code == 200
        assert p1.json()["status"] == "needs_manual_correction"
        assert pg_app.state.orchestrator.has_pending_interrupt(p1.json()["checkpoint_thread_id"])

    pg_app.state.engine.dispose()

    pg_app2 = create_app(
        Settings(
            app_env="test",
            database_url=pg_url,
            local_storage_dir=tmp_path / "pg_s3",
            faiss_index_path=tmp_path / "pg_faiss" / "policies.index",
            llm_provider="fallback",
        )
    )
    with TestClient(pg_app2) as pg_client2:
        login2 = pg_client2.post(
            "/api/v1/auth/login",
            json={"email": "pg.reviewer@example.com", "password": "Password123!"},
        )
        hdrs2 = {"Authorization": f"Bearer {login2.json()['access_token']}"}
        resumed = pg_client2.post(
            f"/api/v1/claims/{incomplete['id']}/resume",
            headers=hdrs2,
            json={
                "vendorName": "PG Resumed Bistro",
                "invoiceNumber": "PG-RES-1",
                "invoiceDate": "2026-12-01",
                "subtotal": "40.00",
                "taxAmount": "4.00",
                "totalAmount": "44.00",
                "requeueProcessing": True,
            },
        )
        assert resumed.status_code == 200
        assert resumed.json()["passedQualityGate"] is True
        assert resumed.json()["status"] == "compliant"

    engine = pg_app2.state.engine
    with pytest.raises(DatabaseError), engine.begin() as conn:
        conn.execute(text("UPDATE audit_events SET event_type = 'tampered' WHERE seq = 1"))
    with pytest.raises(DatabaseError), engine.begin() as conn:
        conn.execute(text("DELETE FROM audit_events WHERE seq = 1"))
    with pytest.raises((DatabaseError, IntegrityError)), engine.begin() as conn:
        conn.execute(text("UPDATE claims SET status = 'bogus_status'"))
    engine.dispose()

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_claim_db_check_constraints_enforce_valid_status_and_non_negative_amounts(app: FastAPI) -> None:
    """Verify DB CheckConstraints block invalid statuses and negative money amounts."""
    engine = app.state.engine
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO users (id, tenant_id, email, full_name, role, password_hash, is_active, failed_login_attempts, created_at)
                VALUES ('00000000-0000-0000-0000-000000000010', '00000000000000000000000000000001', 'ck@example.com', 'CK User', 'employee', 'hash', 1, 0, CURRENT_TIMESTAMP)
                """
            )
        )
    with pytest.raises((DatabaseError, IntegrityError)), engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO claims (
                    id, tenant_id, claim_number, submitter_id, status, currency,
                    subtotal, tax_amount, total_amount, category, metadata_json, declarations_json, approval_chain_snapshot, created_at, updated_at
                ) VALUES (
                    '00000000-0000-0000-0000-000000000011', '00000000000000000000000000000001', 'CLM-CK-1',
                    '00000000-0000-0000-0000-000000000010', 'invalid_state', 'USD',
                    10.00, 0.00, 10.00, 'meals', '{}', '{}', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
                """
            )
        )
    with pytest.raises((DatabaseError, IntegrityError)), engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO claims (
                    id, tenant_id, claim_number, submitter_id, status, currency,
                    subtotal, tax_amount, total_amount, category, metadata_json, declarations_json, approval_chain_snapshot, created_at, updated_at
                ) VALUES (
                    '00000000-0000-0000-0000-000000000012', '00000000000000000000000000000001', 'CLM-CK-2',
                    '00000000-0000-0000-0000-000000000010', 'submitted', 'USD',
                    10.00, 0.00, -5.00, 'meals', '{}', '{}', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
                """
            )
        )


def test_audit_hash_chain_verify_export_and_db_immutability(
    app: FastAPI,
    client: TestClient,
    employee_headers: dict[str, str],
    reviewer_headers: dict[str, str],
) -> None:
    # Employee cannot inspect or verify audit trail
    assert client.get("/api/v1/audit/verify", headers=employee_headers).status_code == 403
    assert client.get("/api/v1/audit/export.csv", headers=employee_headers).status_code == 403

    # Reviewer verifies chain created during user seeding + claim creation
    claim_resp = client.post(
        "/api/v1/claims",
        headers=employee_headers,
        json={
            "vendor_name": "Ledger Vendor",
            "invoice_number": "=CMD|calc",
            "currency": "USD",
            "total_amount": "150.00",
            "category": "meals",
        },
    )
    assert claim_resp.status_code == 201

    verify_ok = client.get("/api/v1/audit/verify", headers=reviewer_headers)
    assert verify_ok.status_code == 200
    body = verify_ok.json()
    assert body["intact"] is True
    assert body["checkedCount"] >= 2
    assert body["brokenEventId"] is None
    assert body["brokenReason"] is None

    events_resp = client.get("/api/v1/audit/events?limit=2", headers=reviewer_headers)
    assert events_resp.status_code == 200
    page1 = events_resp.json()
    assert len(page1) == 2
    assert page1[0]["seq"] > page1[1]["seq"]
    assert len(page1[0]["hash"]) == 64
    assert page1[0]["prev_hash"] == page1[1]["hash"]

    if "X-Next-Cursor" in events_resp.headers:
        page2 = client.get(
            f"/api/v1/audit/events?limit=2&cursor={events_resp.headers['X-Next-Cursor']}",
            headers=reviewer_headers,
        )
        assert page2.status_code == 200
        assert all(ev["seq"] < page1[-1]["seq"] for ev in page2.json())

    # Export CSV includes headers and neutralizes formula injection if present
    with app.state.session_factory() as db:
        AuditService.record_event(
            db,
            event_type="=formula.event",
            actor_type=ActorType.SYSTEM,
            payload={"note": "+danger"},
        )
        db.commit()

    csv_resp = client.get("/api/v1/audit/export.csv", headers=reviewer_headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "seq,id,created_at,event_type" in csv_resp.text
    assert "'=formula.event" in csv_resp.text

    # DB triggers block UPDATE and DELETE directly at storage layer
    engine = app.state.engine
    with pytest.raises((DatabaseError, IntegrityError)), engine.begin() as conn:
        conn.execute(text("UPDATE audit_events SET event_type = 'tampered' WHERE seq = 1"))
    with pytest.raises((DatabaseError, IntegrityError)), engine.begin() as conn:
        conn.execute(text("DELETE FROM audit_events WHERE seq = 1"))

    # Simulate physical storage tampering (drop trigger -> mutate -> reinstall trigger -> verify detects break)
    with engine.begin() as conn:
        first_id = conn.execute(text("SELECT id FROM audit_events WHERE seq = 2")).scalar_one()
        conn.execute(text("DROP TRIGGER IF EXISTS trg_audit_events_prevent_update"))
        conn.execute(text("UPDATE audit_events SET event_type = 'forged.event' WHERE seq = 2"))
    install_audit_immutability_triggers(engine)

    tampered = client.get("/api/v1/audit/verify", headers=reviewer_headers)
    assert tampered.status_code == 200
    t_body = tampered.json()
    assert t_body["intact"] is False
    assert t_body["brokenEventId"] == str(uuid.UUID(str(first_id)))
    assert "mismatch" in (t_body["brokenReason"] or "").lower()
