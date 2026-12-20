"""Authentication, registration, and user profile schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.common import UserRole


class UserRegisterIn(BaseModel):
    """Payload to register a new Docket user."""

    email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    role: UserRole = UserRole.EMPLOYEE


class UserLoginIn(BaseModel):
    """Credentials payload for token issuance."""

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    """Public user representation (never exposes password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None = None
    email: str
    full_name: str
    role: UserRole
    department: str | None = None
    grade: str | None = None
    location: str | None = None
    country_code: str | None = None
    cost_center_code: str | None = None
    manager_id: UUID | None = None
    is_active: bool
    created_at: datetime


class TokenOut(BaseModel):
    """JWT bearer token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: UserOut


class LogoutOut(BaseModel):
    """Logout confirmation response."""

    status: str = "logged_out"


class BootstrapStatusOut(BaseModel):
    """Public check indicating whether initial admin bootstrap is still open."""

    admin_exists: bool
    bootstrap_available: bool
