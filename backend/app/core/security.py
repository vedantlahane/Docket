"""Password hashing (Argon2id + legacy PBKDF2), opaque token hashing, and HS256 JWT helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.app.core.exceptions import AuthenticationError

_ARGON2_HASHER = PasswordHasher()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return _ARGON2_HASHER.hash(password)


def _verify_legacy_pbkdf2(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_str, salt_b64, digest_b64 = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
    except (ValueError, TypeError):
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id or legacy PBKDF2 hash."""
    if stored_hash.startswith("$argon2"):
        try:
            return bool(_ARGON2_HASHER.verify(stored_hash, password))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    if stored_hash.startswith("pbkdf2_sha256$"):
        return _verify_legacy_pbkdf2(password, stored_hash)
    return False


def password_needs_rehash(stored_hash: str) -> bool:
    """Return True if a stored hash uses legacy PBKDF2 or outdated Argon2 parameters."""
    if not stored_hash.startswith("$argon2"):
        return True
    try:
        return bool(_ARGON2_HASHER.check_needs_rehash(stored_hash))
    except InvalidHashError:
        return True


def generate_opaque_token(n_bytes: int = 32) -> str:
    """Generate a high-entropy URL-safe random token."""
    return secrets.token_urlsafe(n_bytes)


def hash_opaque_token(token: str) -> str:
    """Return SHA-256 hex digest of an opaque refresh or CSRF token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    subject: str,
    role: str,
    secret_key: str,
    expires_minutes: int = 60,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Sign a compact HS256 JWT access token."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": now + expires_minutes * 60,
    }
    if extra_claims:
        payload.update(extra_claims)

    encoded_header = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"


def decode_access_token(token: str, *, secret_key: str) -> dict[str, Any]:
    """Validate an HS256 JWT signature and expiration and return its payload."""
    try:
        encoded_header, encoded_payload, encoded_sig = token.split(".")
    except ValueError as exc:
        raise AuthenticationError("Malformed access token.") from exc

    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()

    try:
        provided_sig = _b64url_decode(encoded_sig)
        header = json.loads(_b64url_decode(encoded_header))
        payload = json.loads(_b64url_decode(encoded_payload))
    except Exception as exc:
        raise AuthenticationError("Invalid access token encoding.") from exc

    if header.get("alg") != "HS256" or not hmac.compare_digest(provided_sig, expected_sig):
        raise AuthenticationError("Invalid access token signature.")

    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise AuthenticationError("Access token has expired.")

    if not isinstance(payload, dict) or not payload.get("sub") or not payload.get("role"):
        raise AuthenticationError("Access token is missing required claims.")

    return payload
