"""Tests for authentication, JWT verification, and RBAC enforcement."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.core.config import Settings
from backend.app.core.security import verify_password
from backend.app.db.models import AuditEvent, User
from backend.app.factory import create_app
from tests.conftest import login_headers


def test_employee_self_registration_and_login(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "new.emp@example.com",
            "full_name": "New Employee",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "new.emp@example.com"
    assert body["role"] == "employee"
    assert "password_hash" not in body

    headers = login_headers(client, "new.emp@example.com", "Password123!")
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "new.emp@example.com"


def test_self_registration_blocks_privileged_roles(client: TestClient) -> None:
    for role in ("admin", "reviewer"):
        resp = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"{role}.attempt@example.com",
                "full_name": "Privilege Escalation",
                "password": "Password123!",
                "role": role,
            },
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "forbidden"


def test_duplicate_email_and_invalid_credentials(client: TestClient) -> None:
    payload = {
        "email": "dup@example.com",
        "full_name": "Dup User",
        "password": "Password123!",
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    dup_resp = client.post("/api/v1/auth/register", json=payload)
    assert dup_resp.status_code == 409

    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "dup@example.com", "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401

    unauth = client.get("/api/v1/auth/me")
    assert unauth.status_code == 401


def test_admin_can_provision_reviewer_and_non_admin_blocked(
    client: TestClient,
    admin_headers: dict[str, str],
    employee_headers: dict[str, str],
) -> None:
    forbidden = client.post(
        "/api/v1/auth/users",
        headers=employee_headers,
        json={
            "email": "rev2@example.com",
            "full_name": "Reviewer Two",
            "password": "Password123!",
            "role": "reviewer",
        },
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={
            "email": "rev2@example.com",
            "full_name": "Reviewer Two",
            "password": "Password123!",
            "role": "reviewer",
        },
    )
    assert created.status_code == 201
    assert created.json()["role"] == "reviewer"


def test_bootstrap_admin_only_allowed_once(client: TestClient) -> None:
    status_before = client.get("/api/v1/auth/bootstrap-status")
    assert status_before.status_code == 200
    assert status_before.json() == {"admin_exists": False, "bootstrap_available": True}

    first = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "email": "first.admin@example.com",
            "full_name": "First Admin",
            "password": "Password123!",
        },
    )
    assert first.status_code == 201
    assert first.json()["role"] == "admin"

    status_after = client.get("/api/v1/auth/bootstrap-status")
    assert status_after.status_code == 200
    assert status_after.json() == {"admin_exists": True, "bootstrap_available": False}

    second = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "email": "second.admin@example.com",
            "full_name": "Second Admin",
            "password": "Password123!",
        },
    )
    assert second.status_code == 403


def test_admin_can_create_additional_admin_and_non_admin_blocked(
    client: TestClient,
    admin_headers: dict[str, str],
    employee_headers: dict[str, str],
) -> None:
    forbidden = client.post(
        "/api/v1/auth/users",
        headers=employee_headers,
        json={
            "email": "blocked.admin@example.com",
            "full_name": "Blocked Admin",
            "password": "Password123!",
            "role": "admin",
        },
    )
    assert forbidden.status_code == 403

    resp = client.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={
            "email": "another.admin@example.com",
            "full_name": "Another Admin",
            "password": "Password123!",
            "role": "admin",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "admin"


def test_public_registration_disabled_by_default_outside_test_env(tmp_path) -> None:
    dev_app = create_app(
        Settings(
            app_env="development",
            database_url=f"sqlite:///{(tmp_path / 'dev_auth.db').as_posix()}",
            local_storage_dir=tmp_path / "s3",
            faiss_index_path=tmp_path / "faiss" / "policies.index",
        )
    )
    tc = TestClient(dev_app)
    resp = tc.post(
        "/api/v1/auth/register",
        json={
            "email": "blocked.emp@example.com",
            "full_name": "Blocked Employee",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"


def test_argon2_hashing_and_legacy_pbkdf2_rehash_on_login(
    app: FastAPI,
    client: TestClient,
) -> None:
    import base64
    import hashlib
    import os

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "argon@example.com",
            "full_name": "Argon User",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201

    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "argon@example.com"))
        assert user is not None
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password("Password123!", user.password_hash)

        # Downgrade stored hash to legacy PBKDF2 to verify transparent upgrade on next login
        salt = os.urandom(16)
        derived = hashlib.pbkdf2_hmac("sha256", b"Password123!", salt, 200_000)
        b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")  # noqa: E731
        user.password_hash = f"pbkdf2_sha256$200000${b64(salt)}${b64(derived)}"
        db.commit()

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "argon@example.com", "password": "Password123!"},
    )
    assert login_resp.status_code == 200

    with app.state.session_factory() as db:
        upgraded = db.scalar(select(User).where(User.email == "argon@example.com"))
        assert upgraded is not None
        assert upgraded.password_hash.startswith("$argon2id$")


def test_refresh_cookie_rotation_csrf_reuse_detection_and_logout(
    app: FastAPI,
    client: TestClient,
) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "rotate@example.com",
            "full_name": "Rotate User",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@example.com", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    assert login_resp.headers["cache-control"] == "no-store"
    assert login_resp.headers["x-content-type-options"] == "nosniff"
    assert login_resp.headers["x-frame-options"] == "DENY"

    set_cookies = login_resp.headers.get_list("set-cookie")
    refresh_cookie_hdr = next(h for h in set_cookies if "docket_refresh_token=" in h)
    assert "httponly" in refresh_cookie_hdr.lower()
    assert "samesite=strict" in refresh_cookie_hdr.lower()

    refresh1 = login_resp.cookies["docket_refresh_token"]
    csrf1 = login_resp.cookies["docket_csrf_token"]

    # Missing CSRF header is rejected with 403
    no_csrf = client.post("/api/v1/auth/refresh")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "forbidden"

    # Valid CSRF rotates refresh token
    refreshed = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf1})
    assert refreshed.status_code == 200
    refresh2 = refreshed.cookies["docket_refresh_token"]
    csrf2 = refreshed.cookies["docket_csrf_token"]
    assert refresh2 != refresh1

    # Replaying consumed refresh1 triggers family revocation + audit event
    attacker_client = TestClient(app)
    attacker_client.cookies.set("docket_refresh_token", refresh1, path="/api/v1/auth")
    attacker_client.cookies.set("docket_csrf_token", csrf1, path="/")
    reused = attacker_client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf1})
    assert reused.status_code == 401

    from backend.app.db.models import RefreshToken

    with app.state.session_factory() as db:
        family_tokens = list(db.scalars(select(RefreshToken)).all())
        assert len(family_tokens) == 2
        assert all(rt.revoked_at is not None for rt in family_tokens)

    # Legitimate rotated token refresh2 is now also revoked because the family was compromised
    revoked_client = TestClient(app)
    revoked_client.cookies.set("docket_refresh_token", refresh2, path="/api/v1/auth")
    revoked_client.cookies.set("docket_csrf_token", csrf2, path="/")
    after_reuse = revoked_client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf2})
    assert after_reuse.status_code == 401

    with app.state.session_factory() as db:
        reuse_events = list(
            db.scalars(select(AuditEvent).where(AuditEvent.event_type == "auth.refresh_reuse_detected")).all()
        )
        assert len(reuse_events) == 2

    # Fresh login + logout enforces CSRF and clears cookies
    fresh = TestClient(app)
    fresh_login = fresh.post(
        "/api/v1/auth/login",
        json={"email": "rotate@example.com", "password": "Password123!"},
    )
    assert fresh_login.status_code == 200
    assert fresh.post("/api/v1/auth/logout").status_code == 403
    logout_ok = fresh.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": fresh_login.cookies["docket_csrf_token"]},
    )
    assert logout_ok.status_code == 200
    assert logout_ok.json() == {"status": "logged_out"}


def test_login_lockout_and_rate_limit(tmp_path) -> None:
    app = create_app(
        Settings(
            app_env="test",
            database_url=f"sqlite:///{(tmp_path / 'auth_limits.db').as_posix()}",
            local_storage_dir=tmp_path / "s3",
            faiss_index_path=tmp_path / "faiss" / "policies.index",
            login_lockout_threshold=3,
            login_lockout_seconds=120,
            login_rate_limit="4/minute",
        )
    )
    tc = TestClient(app)
    tc.post(
        "/api/v1/auth/register",
        json={
            "email": "lock@example.com",
            "full_name": "Lock User",
            "password": "Password123!",
        },
    )

    for _ in range(3):
        resp = tc.post(
            "/api/v1/auth/login",
            json={"email": "lock@example.com", "password": "WrongPassword!"},
        )
        assert resp.status_code == 401

    # 4th attempt hits account lockout even with the right password
    locked = tc.post(
        "/api/v1/auth/login",
        json={"email": "lock@example.com", "password": "Password123!"},
    )
    assert locked.status_code == 423
    assert locked.json()["error"]["code"] == "account_locked"

    # 5th attempt hits slowapi/limits rate limit
    rate_limited = tc.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": "Password123!"},
    )
    assert rate_limited.status_code == 429
    assert rate_limited.json()["error"]["code"] == "rate_limit_exceeded"
    assert "retry-after" in rate_limited.headers


def test_cross_origin_https_settings_resolve_samesite_none_and_expose_csrf(tmp_path) -> None:
    prod_cfg = Settings(
        app_env="production",
        debug=False,
        secret_key="prod-secret-key-at-least-32-bytes-long",
        database_url="postgresql+psycopg://u:p@localhost:5432/docket",
        cors_origins=["https://docket.vercel.app"],
    )
    assert prod_cfg.resolved_cookie_secure is True
    assert prod_cfg.resolved_cookie_samesite == "none"

    app = create_app(
        Settings(
            app_env="test",
            cookie_secure=True,
            cookie_samesite="none",
            cors_origins=["https://docket.vercel.app"],
            database_url=f"sqlite:///{(tmp_path / 'cors_auth.db').as_posix()}",
            local_storage_dir=tmp_path / "s3",
            faiss_index_path=tmp_path / "faiss" / "policies.index",
        )
    )
    tc = TestClient(app)
    tc.post(
        "/api/v1/auth/register",
        json={"email": "cors@example.com", "full_name": "Cors User", "password": "Password123!"},
    )
    login_resp = tc.post(
        "/api/v1/auth/login",
        headers={"Origin": "https://docket.vercel.app"},
        json={"email": "cors@example.com", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    assert login_resp.headers.get("X-CSRF-Token")
    assert "X-CSRF-Token" in login_resp.headers.get("access-control-expose-headers", "")
    set_cookies = login_resp.headers.get_list("set-cookie")
    refresh_hdr = next(h for h in set_cookies if "docket_refresh_token=" in h)
    assert "samesite=none" in refresh_hdr.lower()
    assert "secure" in refresh_hdr.lower()
