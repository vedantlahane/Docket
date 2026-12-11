"""Tests for Milestone B7 ops utilities: backup/restore verification, secret rotation, demo reset & load."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from backend.app.core.config import Settings
from backend.app.db.base import utcnow
from backend.app.db.models import RefreshToken, User
from backend.app.db.session import create_db_engine, create_session_factory
from scripts.backup_restore import verify_backup_and_restore
from scripts.reset_demo import reset_demo_state
from scripts.rotate_secrets import rotate_secret_key
from scripts.run_load_benchmark import run_concurrent_benchmark
from scripts.seed_demo import seed_demo_data


def test_backup_restore_verification_and_ops_scripts(tmp_path: Path) -> None:
    db_file = tmp_path / "docket.db"
    cfg = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        local_storage_dir=tmp_path / "s3",
        faiss_index_path=tmp_path / "faiss" / "policies.index",
    )
    seeded = seed_demo_data(cfg)
    assert seeded["claims"] == 2

    # 1. Verify full backup -> isolated restore -> cryptographic audit hash chain intact
    restore_summary = verify_backup_and_restore(cfg, output_dir=tmp_path / "backups")
    assert restore_summary["audit_chain_intact"] is True
    assert restore_summary["audit_checked_count"] >= 5
    assert restore_summary["row_counts"]["users"] == 3
    assert restore_summary["row_counts"]["claims"] == 2
    assert restore_summary["row_counts"]["policies"] == 1
    assert restore_summary["faiss_restored"] is True

    # 2. Rotate secret key: revokes active refresh tokens and rewrites temp env file
    engine = create_db_engine(cfg.database_url)
    sf = create_session_factory(engine)
    try:
        with sf() as db:
            admin = db.scalar(select(User).where(User.email == "admin@docket.local"))
            assert admin is not None
            rt = RefreshToken(
                user_id=UUID(str(admin.id)),
                family_id=uuid4(),
                token_hash="demo-token-hash-001",
                expires_at=utcnow() + timedelta(days=7),
            )
            db.add(rt)
            db.commit()
    finally:
        engine.dispose()

    env_path = tmp_path / ".env.test"
    env_path.write_text("APP_ENV=test\nSECRET_KEY=old-insecure-placeholder\n", encoding="utf-8")
    new_secret, revoked = rotate_secret_key(cfg, env_file=env_path)
    assert len(new_secret) >= 32
    assert revoked == 1
    assert f"SECRET_KEY={new_secret}" in env_path.read_text(encoding="utf-8")

    # 3. Demo reset cleanly rebuilds fresh demo state in test, blocked in production
    reset_counts = reset_demo_state(cfg)
    assert reset_counts == {"fx_rates": 4, "users": 3, "policies": 1, "rules": 2, "claims": 2}

    prod_cfg = Settings(
        app_env="production",
        debug=False,
        secret_key="x" * 32,
        database_url="postgresql+psycopg://u:p@localhost:5432/docket",
        cors_origins=["https://docket.example.com"],
    )
    with pytest.raises(RuntimeError):
        reset_demo_state(prod_cfg)


def test_concurrent_20_claim_benchmark_within_targets() -> None:
    metrics = run_concurrent_benchmark(concurrency=20, process_batch=20)
    assert metrics["submit_errors"] == 0
    assert metrics["concurrent_claims_submitted"] == 20
    assert metrics["worker_batch_processed"] == 20
    assert metrics["worker_batch_total_sec"] < 30.0
    assert metrics["read_p95_ms"] < 300.0
    assert metrics["concurrent_submit_errors"] == 0
