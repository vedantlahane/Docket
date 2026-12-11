"""Backup, restore, and verified-restore harness for Docket DB, FAISS index, and object storage."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.core.config import Settings, get_settings  # noqa: E402
from backend.app.db.models import AuditEvent, Claim, Policy, User  # noqa: E402
from backend.app.db.session import create_db_engine, create_session_factory  # noqa: E402
from backend.app.services.audit_service import AuditService  # noqa: E402


def _sqlite_path_from_url(database_url: str) -> Path | None:
    prefix = "sqlite:///"
    if database_url.startswith(prefix):
        raw = database_url[len(prefix) :]
        if raw == ":memory:":
            return None
        return Path(raw)
    return None


def create_backup_archive(
    settings: Settings,
    *,
    output_dir: Path,
    s3_bucket: str | None = None,
) -> Path:
    """Create a timestamped `.tar.gz` backup containing DB dump, FAISS index, and local S3 dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    archive_path = output_dir / f"docket-backup-{stamp}.tar.gz"

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "bundle"
        stage.mkdir(parents=True, exist_ok=True)
        meta: dict[str, Any] = {
            "created_at": datetime.now(UTC).isoformat(),
            "database_backend": "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
            "faiss_present": False,
            "local_storage_present": False,
        }

        sqlite_file = _sqlite_path_from_url(settings.database_url)
        if sqlite_file is not None and sqlite_file.is_file():
            dst_db = stage / "database.sqlite3"
            with (
                closing(sqlite3.connect(str(sqlite_file))) as src,
                closing(sqlite3.connect(str(dst_db))) as dst,
            ):
                src.backup(dst)
        elif meta["database_backend"] == "postgresql":
            dump_file = stage / "database.sql"
            pg_url = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
            subprocess.run(
                ["pg_dump", pg_url, "--clean", "--if-exists", "-f", str(dump_file)],
                check=True,
                timeout=300,
            )

        faiss_path = Path(settings.faiss_index_path)
        if faiss_path.is_file():
            dst_faiss = stage / "faiss" / faiss_path.name
            dst_faiss.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(faiss_path, dst_faiss)
            meta["faiss_present"] = True

        storage_dir = Path(settings.local_storage_dir)
        if storage_dir.is_dir():
            shutil.copytree(storage_dir, stage / "local_s3", dirs_exist_ok=True)
            meta["local_storage_present"] = True

        (stage / "manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        with tarfile.open(archive_path, "w:gz") as tar:
            for item in sorted(stage.rglob("*")):
                tar.add(item, arcname=item.relative_to(stage).as_posix(), recursive=False)

    if s3_bucket:
        import boto3

        client = boto3.client("s3", region_name=settings.aws_region)
        s3_key = f"backups/{archive_path.name}"
        client.upload_file(
            str(archive_path),
            s3_bucket,
            s3_key,
            ExtraArgs={"ServerSideEncryption": "AES256"},
        )

    return archive_path


def restore_backup_archive(
    archive_path: Path,
    target_settings: Settings,
) -> dict[str, Any]:
    """Restore a `.tar.gz` backup archive into `target_settings` locations cleanly."""
    with tempfile.TemporaryDirectory() as tmp:
        unpack = Path(tmp) / "unpacked"
        unpack.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(unpack, filter="data")

        sqlite_target = _sqlite_path_from_url(target_settings.database_url)
        sqlite_dump = unpack / "database.sqlite3"
        sql_dump = unpack / "database.sql"
        if sqlite_target is not None and sqlite_dump.is_file():
            sqlite_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sqlite_dump, sqlite_target)
        elif sql_dump.is_file() and target_settings.database_url.startswith("postgresql"):
            pg_url = target_settings.database_url.replace("postgresql+psycopg://", "postgresql://")
            subprocess.run(
                ["psql", pg_url, "-v", "ON_ERROR_STOP=1", "-f", str(sql_dump)],
                check=True,
                timeout=300,
            )

        faiss_src_dir = unpack / "faiss"
        if faiss_src_dir.is_dir():
            target_faiss = Path(target_settings.faiss_index_path)
            target_faiss.parent.mkdir(parents=True, exist_ok=True)
            for f_file in faiss_src_dir.iterdir():
                if f_file.is_file():
                    shutil.copy2(f_file, target_faiss)

        storage_src = unpack / "local_s3"
        if storage_src.is_dir():
            target_storage = Path(target_settings.local_storage_dir)
            shutil.copytree(storage_src, target_storage, dirs_exist_ok=True)

        engine = create_db_engine(target_settings.database_url, statement_timeout_ms=10000)
        session_factory = create_session_factory(engine)
        try:
            with session_factory() as db:
                verify = AuditService.verify_chain(db)
                counts = {
                    "users": int(db.scalar(select(func.count()).select_from(User)) or 0),
                    "claims": int(db.scalar(select(func.count()).select_from(Claim)) or 0),
                    "policies": int(db.scalar(select(func.count()).select_from(Policy)) or 0),
                    "audit_events": int(db.scalar(select(func.count()).select_from(AuditEvent)) or 0),
                }
        finally:
            engine.dispose()

        return {
            "archive": archive_path.name,
            "audit_chain_intact": verify.intact,
            "audit_checked_count": verify.checkedCount,
            "row_counts": counts,
            "faiss_restored": Path(target_settings.faiss_index_path).is_file(),
        }


def verify_backup_and_restore(settings: Settings, *, output_dir: Path) -> dict[str, Any]:
    """Run an end-to-end backup -> isolated restore -> integrity verification drill."""
    archive = create_backup_archive(settings, output_dir=output_dir)
    with tempfile.TemporaryDirectory() as verify_tmp:
        root = Path(verify_tmp)
        target_cfg = Settings(
            app_env="test",
            database_url=f"sqlite:///{(root / 'restored.db').as_posix()}"
            if settings.database_url.startswith("sqlite")
            else settings.database_url,
            local_storage_dir=root / "s3_restored",
            faiss_index_path=root / "faiss_restored" / "policies.index",
        )
        summary = restore_backup_archive(archive, target_cfg)
        if not summary["audit_chain_intact"]:
            raise RuntimeError("Backup restore verification failed: audit hash chain is broken.")
        return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup, restore, and verify Docket state.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    b_p = sub.add_parser("backup", help="Create backup tarball")
    b_p.add_argument("--out-dir", default="deploy/backups")
    b_p.add_argument("--s3-bucket", default=os.getenv("S3_BACKUP_BUCKET", ""))

    r_p = sub.add_parser("restore", help="Restore backup tarball into current Settings")
    r_p.add_argument("--archive", required=True)

    v_p = sub.add_parser("verify-restore", help="Run full backup -> isolated restore verification drill")
    v_p.add_argument("--out-dir", default="deploy/backups")

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.cmd == "backup":
        archive = create_backup_archive(
            settings,
            output_dir=Path(args.out_dir),
            s3_bucket=args.s3_bucket.strip() or None,
        )
        print(json.dumps({"archive": str(archive)}))
        return 0
    if args.cmd == "restore":
        res = restore_backup_archive(Path(args.archive), settings)
        print(json.dumps(res, indent=2))
        return 0 if res["audit_chain_intact"] else 1

    res = verify_backup_and_restore(settings, output_dir=Path(args.out_dir))
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
