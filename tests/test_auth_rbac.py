"""Tests for authentication, JWT verification, and RBAC enforcement."""

from __future__ import annotations

from fastapi.testclient import TestClient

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

    second = client.post(
        "/api/v1/auth/bootstrap-admin",
        json={
            "email": "second.admin@example.com",
            "full_name": "Second Admin",
            "password": "Password123!",
        },
    )
    assert second.status_code == 403
