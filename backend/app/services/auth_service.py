"""Authentication, user provisioning, and RBAC helpers."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings
from backend.app.core.exceptions import AuthenticationError, AuthorizationError, ConflictError
from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.db.models import User
from backend.app.schemas.auth import TokenOut, UserLoginIn, UserOut, UserRegisterIn
from backend.app.schemas.common import ActorType, UserRole
from backend.app.services.audit_service import AuditService


class AuthService:
    """Handles user registration, login, and role-safe provisioning."""

    @staticmethod
    def create_user(
        db: Session,
        *,
        payload: UserRegisterIn,
        allow_privileged_roles: bool = False,
        actor_id: User | None = None,
    ) -> User:
        """Create a new user account, enforcing RBAC on privileged role assignment."""
        if not allow_privileged_roles and payload.role != UserRole.EMPLOYEE:
            raise AuthorizationError(
                "Self-registration is restricted to the 'employee' role."
            )

        normalized_email = payload.email.strip().lower()
        existing = db.scalar(select(User).where(User.email == normalized_email))
        if existing is not None:
            raise ConflictError(f"A user with email '{normalized_email}' already exists.")

        user = User(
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
            event_type="user.created",
            actor_type=ActorType.USER if actor_id else ActorType.SYSTEM,
            actor_id=actor_id.id if actor_id else user.id,
            payload={"created_user_id": str(user.id), "role": user.role.value},
        )
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def authenticate(db: Session, *, payload: UserLoginIn, settings: Settings) -> TokenOut:
        """Authenticate email/password credentials and mint a JWT bearer token."""
        normalized_email = payload.email.strip().lower()
        user = db.scalar(select(User).where(User.email == normalized_email))
        if user is None or not verify_password(payload.password, user.password_hash):
            raise AuthenticationError("Invalid email or password.")
        if not user.is_active:
            raise AuthenticationError("User account is inactive.")

        token = create_access_token(
            subject=str(user.id),
            role=user.role.value,
            secret_key=settings.secret_key,
            expires_minutes=settings.access_token_expire_minutes,
        )
        return TokenOut(
            access_token=token,
            expires_in_seconds=settings.access_token_expire_minutes * 60,
            user=UserOut.model_validate(user),
        )

    @classmethod
    def bootstrap_first_admin(cls, db: Session, *, payload: UserRegisterIn) -> User:
        """Provision the very first Policy Admin when no admin account exists yet."""
        admin_count = int(
            db.scalar(select(func.count(User.id)).where(User.role == UserRole.ADMIN)) or 0
        )
        if admin_count > 0:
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
