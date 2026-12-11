"""Reset non-production demo database/storage state and re-run idempotent seed_demo."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.core.config import Settings, get_settings  # noqa: E402
from backend.app.db.base import Base  # noqa: E402
from backend.app.db.session import create_db_engine  # noqa: E402
from scripts.seed_demo import seed_demo_data  # noqa: E402


def reset_demo_state(settings: Settings | None = None) -> dict[str, int]:
    """Wipe local SQLite/storage/FAISS or drop/recreate schema in dev/test and re-seed demo data."""
    cfg = settings or get_settings()
    if cfg.app_env == "production":
        raise RuntimeError("Refusing to reset demo state when APP_ENV='production'.")

    if cfg.local_storage_dir.exists():
        shutil.rmtree(cfg.local_storage_dir, ignore_errors=True)
    if cfg.faiss_index_path.exists():
        cfg.faiss_index_path.unlink(missing_ok=True)

    engine = create_db_engine(cfg.database_url, statement_timeout_ms=cfg.db_statement_timeout_ms)
    try:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
    finally:
        engine.dispose()

    return seed_demo_data(cfg)


if __name__ == "__main__":
    summary = reset_demo_state()
    print(f"Demo reset & seeded: {summary}")
