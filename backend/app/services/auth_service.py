"""Authentication, user provisioning, rotating refresh sessions, and RBAC helpers."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.config_engine.constants import DEFAULT_TENANT_ID
from backend.app.config_engine.defaults import ensure_default_organization
from backend.app.core.config import Settings
from backend.app.core.exceptions import (
    AccountLockedError,
    AuthenticationError,
    AuthorizationError,
    ConflictError,
)
from backend.app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from backend.app.db.base import ensure_utc, utcnow
from backend.app.db.models import Organization, RefreshToken, User
from backend.app.schemas.auth import (
    BootstrapStatusOut,
    TokenOut,
    UserLoginIn,
    UserOut,
    UserRegisterIn,
)
from backend.app.schemas.common import ActorType, UserRole
from backend.app.services.audit_service import AuditService


class AuthService:
    """Handles user registration, Argon2 login, lockout, and rotating refresh tokens."""

    @staticmethod
    def create_user(
        db: Session,
        *,
        payload: UserRegisterIn,
        allow_privileged_roles: bool = False,
        actor_id: User | None = None,
        tenant_id: UUID | None = None,
    ) -> User:
        """Create a new user account, enforcing RBAC and tenant membership."""
        if not allow_privileged_roles and payload.role != UserRole.EMPLOYEE:
            raise AuthorizationError("Self-registration is restricted to the 'employee' role.")

        normalized_email = payload.email.strip().lower()
        existing = db.scalar(select(User).where(User.email == normalized_email))
        if existing is not None:
            raise ConflictError(f"A user with email '{normalized_email}' already exists.")

        resolved_tenant_id = tenant_id or (actor_id.tenant_id if actor_id is not None else DEFAULT_TENANT_ID)
        if resolved_tenant_id == DEFAULT_TENANT_ID:
            ensure_default_organization(db)
        else:
            org = db.get(Organization, resolved_tenant_id)
            if org is None or not org.is_active:
                raise AuthorizationError("Target organization does not exist or is inactive.")

        user = User(
            tenant_id=resolved_tenant_id,
            email=normalized_email,
            full_name=payload.full_name.strip(),
            role=payload.role,
            password_hash=hash_password(payload.password),
            is_active=True,
        )
        db.add(user)
        db.flush()

        AuditService.record_event(
            db,
            tenant_id=resolved_tenant_id,
            event_type="user.created",
            actor_type=ActorType.USER if actor_id else ActorType.SYSTEM,
            actor_id=actor_id.id if actor_id else user.id,
            payload={"created_user_id": str(user.id), "role": user.role.value},
        )
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def _mint_access_token_response(user: User, *, settings: Settings) -> TokenOut:
        token = create_access_token(
            subject=str(user.id),
            role=user.role.value,
            secret_key=settings.secret_key,
            expires_minutes=settings.access_token_expire_minutes,
            extra_claims={"tenant_id": str(user.tenant_id)},
        )
        return TokenOut(
            access_token=token,
            expires_in_seconds=settings.access_token_expire_minutes * 60,
            user=UserOut.model_validate(user),
        )

    @classmethod
    def issue_session_tokens(
        cls,
        db: Session,
        *,
        payload: UserLoginIn,
        settings: Settings,
    ) -> tuple[TokenOut, str, str]:
        """Authenticate credentials, rotate failure counters, and mint access + refresh + CSRF tokens."""
        normalized_email = payload.email.strip().lower()
        user = db.scalar(select(User).where(User.email == normalized_email))

        now = utcnow()
        if user is not None and user.locked_until is not None:
            if ensure_utc(user.locked_until) > now:
                raise AccountLockedError("Account temporarily locked due to repeated failed login attempts.")
            user.locked_until = None
            user.failed_login_attempts = 0

        if user is None or not verify_password(payload.password, user.password_hash):
            if user is not None:
                user.failed_login_attempts += 1
                if user.failed_login_attempts >= settings.login_lockout_threshold:
                    user.locked_until = now + timedelta(seconds=settings.login_lockout_seconds)
                AuditService.record_event(
                    db,
                    tenant_id=user.tenant_id,
                    event_type="auth.login_failed",
                    actor_type=ActorType.USER,
                    actor_id=user.id,
                    payload={
                        "failed_attempts": user.failed_login_attempts,
                        "locked": user.locked_until is not None,
                    },
                )
                db.commit()
            raise AuthenticationError("Invalid email or password.")

        if not user.is_active:
            raise AuthenticationError("User account is inactive.")

        user.failed_login_attempts = 0
        user.locked_until = None
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(payload.password)

        raw_refresh = generate_opaque_token(32)
        csrf_token = generate_opaque_token(24)
        db.add(
            RefreshToken(
                id=uuid4(),
                user_id=user.id,
                family_id=uuid4(),
                token_hash=hash_opaque_token(raw_refresh),
                expires_at=now + timedelta(days=settings.refresh_token_expire_days),
            )
        )
        db.commit()
        db.refresh(user)
        return cls._mint_access_token_response(user, settings=settings), raw_refresh, csrf_token

    @classmethod
    def authenticate(cls, db: Session, *, payload: UserLoginIn, settings: Settings) -> TokenOut:
        """Authenticate email/password credentials and return TokenOut."""
        token_out, _, _ = cls.issue_session_tokens(db, payload=payload, settings=settings)
        return token_out

    @classmethod
    def refresh_session(
        cls,
        db: Session,
        *,
        raw_refresh_token: str,
        settings: Settings,
    ) -> tuple[TokenOut, str, str]:
        """Rotate an active refresh token; revoke entire session family on reuse."""
        token_hash = hash_opaque_token(raw_refresh_token)
        row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
        if row is None:
            raise AuthenticationError("Invalid refresh token.")

        now = utcnow()
        if row.revoked_at is not None:
            db.execute(
                update(RefreshToken)
                .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            AuditService.record_event(
                db,
                tenant_id=row.user.tenant_id if row.user is not None else DEFAULT_TENANT_ID,
                event_type="auth.refresh_reuse_detected",
                actor_type=ActorType.USER,
                actor_id=row.user_id,
                payload={"family_id": str(row.family_id), "reused_token_id": str(row.id)},
            )
            db.commit()
            raise AuthenticationError("Refresh token reuse detected; session family revoked.")

        if ensure_utc(row.expires_at) <= now:
            raise AuthenticationError("Refresh token has expired.")

        user = db.get(User, row.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User account is inactive or missing.")

        new_raw_refresh = generate_opaque_token(32)
        new_csrf = generate_opaque_token(24)
        new_id = uuid4()
        db.add(
            RefreshToken(
                id=new_id,
                user_id=user.id,
                family_id=row.family_id,
                token_hash=hash_opaque_token(new_raw_refresh),
                expires_at=now + timedelta(days=settings.refresh_token_expire_days),
            )
        )
        db.flush()
        row.revoked_at = now
        row.replaced_by_id = new_id
        db.commit()
        return cls._mint_access_token_response(user, settings=settings), new_raw_refresh, new_csrf

    @staticmethod
    def logout_session(db: Session, *, raw_refresh_token: str | None) -> None:
        """Revoke the caller's refresh token family if present."""
        if not raw_refresh_token:
            return
        token_hash = hash_opaque_token(raw_refresh_token)
        row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
        if row is None:
            return
        now = utcnow()
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        AuditService.record_event(
            db,
            tenant_id=row.user.tenant_id if row.user is not None else DEFAULT_TENANT_ID,
            event_type="auth.logout",
            actor_type=ActorType.USER,
            actor_id=row.user_id,
            payload={"family_id": str(row.family_id)},
        )
        db.commit()

    @staticmethod
    def has_admin(db: Session, *, tenant_id: UUID | None = None) -> bool:
        """Return whether at least one administrator account exists (optionally within a tenant)."""
        stmt = select(func.count(User.id)).where(User.role == UserRole.ADMIN)
        if tenant_id is not None:
            stmt = stmt.where(User.tenant_id == tenant_id)
        admin_count = int(db.scalar(stmt) or 0)
        return admin_count > 0

    @classmethod
    def bootstrap_status(cls, db: Session) -> BootstrapStatusOut:
        """Return public availability status for initial admin bootstrap."""
        admin_exists = cls.has_admin(db)
        return BootstrapStatusOut(
            admin_exists=admin_exists,
            bootstrap_available=not admin_exists,
        )

    @classmethod
    def bootstrap_first_admin(cls, db: Session, *, payload: UserRegisterIn) -> User:
        """Provision the very first Policy Admin when no admin account exists yet."""
        if cls.has_admin(db):
            raise AuthorizationError(
                "An administrator account already exists; use admin user provisioning instead."
            )
        admin_payload = UserRegisterIn(
            email=payload.email,
            full_name=payload.full_name,
            password=payload.password,
            role=UserRole.ADMIN,
        )
        return cls.create_user(db, payload=admin_payload, allow_privileged_roles=True)
