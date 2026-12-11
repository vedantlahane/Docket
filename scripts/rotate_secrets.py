"""Rotate JWT signing key and revoke active refresh tokens safely."""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

from sqlalchemy import update

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.core.config import Settings, get_settings  # noqa: E402
from backend.app.db.base import utcnow  # noqa: E402
from backend.app.db.models import RefreshToken  # noqa: E402
from backend.app.db.session import create_db_engine, create_session_factory  # noqa: E402


def rotate_secret_key(
    settings: Settings | None = None,
    *,
    env_file: Path | None = None,
) -> tuple[str, int]:
    """Revoke all active refresh tokens and generate a new 64-char cryptographic SECRET_KEY."""
    cfg = settings or get_settings()
    new_secret = secrets.token_urlsafe(48)

    engine = create_db_engine(cfg.database_url, statement_timeout_ms=cfg.db_statement_timeout_ms)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            res = db.execute(
                update(RefreshToken).where(RefreshToken.revoked_at.is_(None)).values(revoked_at=utcnow())
            )
            revoked_count = int(getattr(res, "rowcount", 0) or 0)
            db.commit()
    finally:
        engine.dispose()

    if env_file is not None and env_file.is_file():
        lines = env_file.read_text(encoding="utf-8").splitlines()
        replaced = False
        new_lines: list[str] = []
        for line in lines:
            if line.startswith("SECRET_KEY="):
                new_lines.append(f"SECRET_KEY={new_secret}")
                replaced = True
            else:
                new_lines.append(line)
        if not replaced:
            new_lines.append(f"SECRET_KEY={new_secret}")
        env_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    return new_secret, revoked_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rotate SECRET_KEY and revoke active refresh tokens.")
    parser.add_argument("--env-file", default="", help="Optional .env file path to update in place")
    args = parser.parse_args(argv)
    target = Path(args.env_file) if args.env_file.strip() else None
    new_secret, revoked = rotate_secret_key(env_file=target)
    print(f"Revoked {revoked} active refresh token(s). New SECRET_KEY length={len(new_secret)}.")
    if target is not None:
        print(f"Updated SECRET_KEY in {target}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
