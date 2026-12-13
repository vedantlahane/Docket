"""Object storage backends (AWS S3 and safe local filesystem fallback) with file validation."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Protocol

from backend.app.core.exceptions import DomainValidationError, NotFoundError, StorageBackendError

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".txt", ".md"}
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_BLOCKED_MIME_TYPES = frozenset(
    {
        "application/x-msdownload",
        "application/x-dosexec",
        "application/x-executable",
        "application/x-sh",
        "text/html",
        "application/javascript",
        "text/javascript",
    }
)
_DANGEROUS_PREFIXES: tuple[bytes, ...] = (
    b"MZ",
    b"\x7fELF",
    b"\xca\xfe\xba\xbe",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"#!",
)


def _check_upload_magic_bytes(
    *,
    ext: str,
    data: bytes,
    resolved_type: str,
    verify_magic_bytes: bool,
) -> None:
    """Reject executables/active scripts universally and validate file headers when enabled."""
    mime_base = resolved_type.split(";", 1)[0].strip().lower()
    if mime_base in _BLOCKED_MIME_TYPES:
        raise DomainValidationError(f"Unsupported or potentially unsafe content type '{resolved_type}'.")

    head_stripped = data[:64].lstrip()
    for prefix in _DANGEROUS_PREFIXES:
        if data.startswith(prefix) or head_stripped.startswith(prefix):
            raise DomainValidationError("Executable or script payloads are not allowed.")

    head_lower = data[:512].lstrip().lower()
    if head_lower.startswith((b"<!doctype html", b"<html", b"<script")):
        raise DomainValidationError("Active HTML or script payloads are not allowed.")

    if not verify_magic_bytes:
        return

    if ext == ".pdf":
        if not head_stripped.startswith(b"%PDF-"):
            raise DomainValidationError("Invalid PDF file header: expected '%PDF-' magic signature.")
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DomainValidationError("Invalid PNG file header: expected PNG magic signature.")
    elif ext in {".jpg", ".jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise DomainValidationError("Invalid JPEG file header: expected JPEG magic signature.")
    elif ext == ".docx":
        if not data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            raise DomainValidationError("Invalid DOCX file header: expected ZIP container signature.")
    elif ext in {".txt", ".md"} and b"\x00" in data[:2048]:
        raise DomainValidationError(f"Invalid text file for '{ext}': unexpected binary NUL bytes.")


def validate_and_prepare_upload(
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    max_size_bytes: int,
    verify_magic_bytes: bool = False,
) -> tuple[str, str, str]:
    """Validate uploaded document bytes and return (safe_filename, content_type, sha256_hex)."""
    if not filename:
        raise DomainValidationError("Uploaded file must include a filename.")
    if not data:
        raise DomainValidationError("Uploaded file must not be empty.")
    if len(data) > max_size_bytes:
        raise DomainValidationError(f"Uploaded file exceeds maximum allowed size of {max_size_bytes} bytes.")

    base_name = Path(filename).name
    ext = Path(base_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DomainValidationError(
            f"Unsupported file extension '{ext}'. Allowed extensions: {sorted(ALLOWED_EXTENSIONS)}"
        )

    safe_name = _SAFE_FILENAME_RE.sub("_", base_name).strip("._") or f"document{ext}"
    if not safe_name.lower().endswith(ext):
        safe_name = f"{safe_name}{ext}"

    resolved_type = (content_type or "application/octet-stream").strip() or "application/octet-stream"
    _check_upload_magic_bytes(
        ext=ext,
        data=data,
        resolved_type=resolved_type,
        verify_magic_bytes=verify_magic_bytes,
    )
    checksum = hashlib.sha256(data).hexdigest()
    return safe_name, resolved_type, checksum


class ObjectStorageBackend(Protocol):
    """Contract for binary document storage (AWS S3 or local disk)."""

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """Persist bytes at `key` and return the canonical storage key."""

    def get_object(self, key: str) -> bytes:
        """Retrieve raw bytes for `key`."""

    def delete_object(self, key: str) -> None:
        """Remove object at `key` if present."""

    def healthcheck(self) -> bool:
        """Return True if the storage backend is reachable and writable."""


class LocalObjectStorage:
    """Local directory implementation mirroring AWS S3 object keys."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_key(self, key: str) -> Path:
        clean_key = key.lstrip("/").replace("\\", "/")
        target = (self.base_dir / clean_key).resolve()
        if not target.is_relative_to(self.base_dir):
            raise DomainValidationError("Invalid storage key path.")
        return target

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        del content_type  # Stored in relational metadata for local backend
        target = self._resolve_key(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key.lstrip("/")

    def get_object(self, key: str) -> bytes:
        target = self._resolve_key(key)
        if not target.is_file():
            raise NotFoundError(f"Stored object '{key}' not found.")
        return target.read_bytes()

    def delete_object(self, key: str) -> None:
        target = self._resolve_key(key)
        if target.is_file():
            target.unlink()

    def healthcheck(self) -> bool:
        return self.base_dir.exists() and self.base_dir.is_dir()


class S3ObjectStorage:
    """AWS S3 implementation backed by boto3."""

    def __init__(self, bucket_name: str, region_name: str = "us-east-1") -> None:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError

        self._boto_errors = (BotoCoreError, ClientError)
        self.bucket_name = bucket_name
        self.client = boto3.client("s3", region_name=region_name)

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        clean_key = key.lstrip("/")
        try:
            self.client.put_object(
                Bucket=self.bucket_name,
                Key=clean_key,
                Body=data,
                ContentType=content_type,
            )
            return clean_key
        except self._boto_errors as exc:
            raise StorageBackendError(f"Failed to store object in S3: {exc}") from exc

    def get_object(self, key: str) -> bytes:
        clean_key = key.lstrip("/")
        try:
            response = self.client.get_object(Bucket=self.bucket_name, Key=clean_key)
            return bytes(response["Body"].read())
        except self._boto_errors as exc:
            raise StorageBackendError(f"Failed to fetch object from S3: {exc}") from exc

    def delete_object(self, key: str) -> None:
        clean_key = key.lstrip("/")
        try:
            self.client.delete_object(Bucket=self.bucket_name, Key=clean_key)
        except self._boto_errors as exc:
            raise StorageBackendError(f"Failed to delete object from S3: {exc}") from exc

    def healthcheck(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket_name)
            return True
        except self._boto_errors:
            return False
