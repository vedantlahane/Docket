"""Authentication, registration, and admin user provisioning endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from backend.app.api.deps import get_app_settings, get_current_user, get_db, require_roles
from backend.app.core.config import Settings
from backend.app.db.models import User
from backend.app.schemas.auth import TokenOut, UserLoginIn, UserOut, UserRegisterIn
from backend.app.schemas.common import UserRole
from backend.app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Auth & RBAC"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register_employee(
    payload: UserRegisterIn,
    db: Session = Depends(get_db),
) -> User:
    """Register a new employee submitter account."""
    return AuthService.create_user(db, payload=payload, allow_privileged_roles=False)


@router.post("/login", response_model=TokenOut)
def login(
    payload: UserLoginIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenOut:
    """Authenticate user credentials and return a JWT access token."""
    return AuthService.authenticate(db, payload=payload, settings=settings)


@router.get("/me", response_model=UserOut)
def read_profile(current_user: User = Depends(get_current_user)) -> User:
    """Return the authenticated caller's profile and role."""
    return current_user


@router.post("/bootstrap-admin", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def bootstrap_first_admin(
    payload: UserRegisterIn,
    db: Session = Depends(get_db),
) -> User:
    """Create the initial Policy Administrator account if none exists yet."""
    return AuthService.bootstrap_first_admin(db, payload=payload)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def admin_create_user(
    payload: UserRegisterIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> User:
    """Provision an employee, finance reviewer, or policy admin account (Admin only)."""
    return AuthService.create_user(
        db,
        payload=payload,
        allow_privileged_roles=True,
        actor_id=admin_user,
    )
