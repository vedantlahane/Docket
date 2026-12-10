"""Keyset cursor encoding/decoding helpers for stable pagination."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from uuid import UUID

from backend.app.core.exceptions import DomainValidationError
from backend.app.db.base import ensure_utc


def encode_time_uuid_cursor(timestamp: datetime, row_id: UUID) -> str:
    """Encode a (timestamp, uuid) pair as a URL-safe base64 cursor token."""
    ts = ensure_utc(timestamp).isoformat()
    payload = json.dumps({"ts": ts, "id": str(row_id)}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_time_uuid_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode a base64 keyset cursor token into (UTC datetime, UUID)."""
    try:
        padded = cursor + "=" * ((4 - len(cursor) % 4) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        ts = ensure_utc(datetime.fromisoformat(str(data["ts"])))
        row_id = UUID(str(data["id"]))
        return ts, row_id
    except Exception as exc:
        raise DomainValidationError("Invalid pagination cursor.") from exc
