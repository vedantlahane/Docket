"""Domain exception hierarchy for Docket."""

from __future__ import annotations

from typing import Any


class DocketError(Exception):
    """Base application exception mapped to structured HTTP error responses."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.details = details


class AuthenticationError(DocketError):
    """Raised when credentials or bearer tokens are missing, malformed, or expired."""

    status_code = 401
    error_code = "authentication_failed"


class AccountLockedError(DocketError):
    """Raised when repeated failed logins trigger temporary account lockout."""

    status_code = 423
    error_code = "account_locked"


class RateLimitExceededError(DocketError):
    """Raised when a client exceeds configured API rate limits."""

    status_code = 429
    error_code = "rate_limit_exceeded"

    def __init__(
        self,
        message: str,
        *,
        details: Any = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message, details=details)
        self.retry_after = retry_after


class AuthorizationError(DocketError):
    """Raised when an authenticated actor lacks required RBAC permissions."""

    status_code = 403
    error_code = "forbidden"


class NotFoundError(DocketError):
    """Raised when a requested entity cannot be located."""

    status_code = 404
    error_code = "not_found"


class ConflictError(DocketError):
    """Raised on conflicting state or duplicate unique resource creation."""

    status_code = 409
    error_code = "conflict"


class InvalidStateTransitionError(ConflictError):
    """Raised when a claim or policy workflow transition is not permitted."""

    error_code = "invalid_state_transition"


class DomainValidationError(DocketError):
    """Raised when business or file validation rules are violated."""

    status_code = 422
    error_code = "validation_error"


class StorageBackendError(DocketError):
    """Raised when object storage or vector index persistence fails."""

    status_code = 502
    error_code = "storage_error"


class TransientProcessingError(DocketError):
    """Raised on transient worker/external errors eligible for bounded retries."""

    status_code = 503
    error_code = "transient_processing_error"
