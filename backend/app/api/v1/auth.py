"""Authentication, registration, rotating refresh cookies, and user provisioning endpoints."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from backend.app.api.deps import get_app_settings, get_current_user, get_db, require_roles
from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthenticationError, AuthorizationError
from backend.app.core.rate_limit import enforce_login_rate_limit
from backend.app.db.models import User
from backend.app.schemas.auth import (
    BootstrapStatusOut,
    LogoutOut,
    TokenOut,
    UserLoginIn,
    UserOut,
    UserRegisterIn,
)
from backend.app.schemas.common import UserRole
from backend.app.schemas.org_config import OrgOnboardIn, OrgOnboardOut
from backend.app.services.auth_service import AuthService
from backend.app.services.org_config_service import OrgConfigService

router = APIRouter(prefix="/auth", tags=["Auth & RBAC"])


def _set_auth_cookies(
    response: Response,
    *,
    refresh_token: str,
    csrf_token: str,
    settings: Settings,
) -> None:
    max_age = settings.refresh_token_expire_days * 86400
    samesite = settings.resolved_cookie_samesite
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_token,
        max_age=max_age,
        path="/api/v1/auth",
        httponly=True,
        secure=settings.resolved_cookie_secure,
        samesite=samesite,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=settings.resolved_cookie_secure,
        samesite=samesite,
    )
    response.headers["X-CSRF-Token"] = csrf_token


def _clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    samesite = settings.resolved_cookie_samesite
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/api/v1/auth",
        httponly=True,
        secure=settings.resolved_cookie_secure,
        samesite=samesite,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        httponly=False,
        secure=settings.resolved_cookie_secure,
        samesite=samesite,
    )


def _enforce_csrf(request: Request, *, settings: Settings) -> None:
    csrf_cookie = (request.cookies.get(settings.csrf_cookie_name) or "").strip()
    csrf_header = (request.headers.get("X-CSRF-Token") or "").strip()
    if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
        raise AuthorizationError("Invalid or missing CSRF token.")


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register_employee(
    payload: UserRegisterIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Register a new employee submitter account when public self-registration is enabled."""
    if not settings.resolved_allow_public_registration:
        raise AuthorizationError(
            "Public self-registration is disabled; contact an administrator to create an employee account."
        )
    return AuthService.create_user(db, payload=payload, allow_privileged_roles=False)


@router.post(
    "/login",
    response_model=TokenOut,
    dependencies=[Depends(enforce_login_rate_limit)],
)
def login(
    payload: UserLoginIn,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenOut:
    """Authenticate credentials, return JWT access token, and set rotating httpOnly refresh cookie."""
    token_out, raw_refresh, csrf_token = AuthService.issue_session_tokens(
        db, payload=payload, settings=settings
    )
    _set_auth_cookies(
        response,
        refresh_token=raw_refresh,
        csrf_token=csrf_token,
        settings=settings,
    )
    return token_out


@router.post("/refresh", response_model=TokenOut)
def refresh_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenOut:
    """Rotate the httpOnly refresh cookie (requires matching double-submit CSRF token)."""
    _enforce_csrf(request, settings=settings)
    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    if not raw_refresh:
        raise AuthenticationError("Refresh token cookie is missing.")

    token_out, new_refresh, new_csrf = AuthService.refresh_session(
        db, raw_refresh_token=raw_refresh, settings=settings
    )
    _set_auth_cookies(
        response,
        refresh_token=new_refresh,
        csrf_token=new_csrf,
        settings=settings,
    )
    return token_out


@router.post("/logout", response_model=LogoutOut)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LogoutOut:
    """Revoke refresh token family and clear auth cookies (requires CSRF token)."""
    _enforce_csrf(request, settings=settings)
    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    AuthService.logout_session(db, raw_refresh_token=raw_refresh)
    _clear_auth_cookies(response, settings=settings)
    return LogoutOut()


@router.get("/me", response_model=UserOut)
def read_profile(current_user: User = Depends(get_current_user)) -> User:
    """Return the authenticated caller's profile and role."""
    return current_user


@router.get("/bootstrap-status", response_model=BootstrapStatusOut)
def get_bootstrap_status(db: Session = Depends(get_db)) -> BootstrapStatusOut:
    """Return whether initial administrator creation is still available."""
    return AuthService.bootstrap_status(db)


@router.post("/bootstrap-admin", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def bootstrap_first_admin(
    payload: UserRegisterIn,
    db: Session = Depends(get_db),
) -> User:
    """Create the initial Policy Administrator account if none exists yet."""
    return AuthService.bootstrap_first_admin(db, payload=payload)


@router.post("/register-org", response_model=OrgOnboardOut, status_code=status.HTTP_201_CREATED)
def register_organization(
    payload: OrgOnboardIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> OrgOnboardOut:
    """Onboard a brand-new isolated organization and its initial administrator account."""
    if not settings.resolved_allow_public_registration:
        raise AuthorizationError("Self-service organization onboarding is disabled in this environment.")
    org_out, admin_user = OrgConfigService.onboard_organization(db, payload=payload)
    return OrgOnboardOut(
        organization=org_out,
        admin_user_id=admin_user.id,
        admin_email=admin_user.email,
    )


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def admin_create_user(
    payload: UserRegisterIn,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> User:
    """Provision an employee, reviewer, or administrator account within the admin's organization."""
    return AuthService.create_user(
        db,
        payload=payload,
        allow_privileged_roles=True,
        actor_id=admin_user,
        tenant_id=admin_user.tenant_id,
    )
