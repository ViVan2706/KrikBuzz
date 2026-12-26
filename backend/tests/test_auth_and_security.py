import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import AuditLog


@pytest.mark.asyncio
async def test_signup_enforces_password_policy_and_fan_role(client: AsyncClient) -> None:
    short_resp = await client.post(
        "/api/auth/signup",
        json={"email": "weak@example.com", "password": "short", "name": "Weak User"},
    )
    assert short_resp.status_code == 422

    simple_resp = await client.post(
        "/api/auth/signup",
        json={
            "email": "simple@example.com",
            "password": "password123",
            "name": "Simple User",
        },
    )
    assert simple_resp.status_code == 201
    assert simple_resp.json()["user"]["role"] == "fan"

    ok_resp = await client.post(
        "/api/auth/signup",
        json={
            "email": "ViratFan@Example.com",
            "password": "StrongPassword!123",
            "name": "Virat Fan",
            "role": "admin",  # Should be ignored; server always assigns 'fan'
        },
    )
    assert ok_resp.status_code == 201
    data = ok_resp.json()
    assert data["user"]["email"] == "viratfan@example.com"
    assert data["user"]["role"] == "fan"
    assert data["token"]
    assert get_settings().refresh_cookie_name in ok_resp.cookies


@pytest.mark.asyncio
async def test_login_me_refresh_rotation_and_reuse_detection(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    settings = get_settings()
    login_resp = await client.post(
        "/api/auth/login",
        json={"email": settings.seed_fan_email, "password": settings.seed_fan_password},
    )
    assert login_resp.status_code == 200
    token_1 = login_resp.json()["token"]
    cookie_1 = login_resp.cookies.get(settings.refresh_cookie_name)
    assert cookie_1

    # /me succeeds with access token
    me_resp = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_1}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == settings.seed_fan_email

    # Refresh rotates cookie_1 -> cookie_2
    client.cookies.set(settings.refresh_cookie_name, cookie_1)
    refresh_resp = await client.post("/api/auth/refresh")
    assert refresh_resp.status_code == 200
    cookie_2 = refresh_resp.cookies.get(settings.refresh_cookie_name)
    assert cookie_2 and cookie_2 != cookie_1

    # Re-presenting old rotated cookie_1 triggers reuse detection and revokes entire family
    client.cookies.set(settings.refresh_cookie_name, cookie_1)
    reuse_resp = await client.post("/api/auth/refresh")
    assert reuse_resp.status_code == 401
    assert "reuse" in reuse_resp.json()["detail"].lower()

    # Even cookie_2 from the same family is now revoked
    client.cookies.set(settings.refresh_cookie_name, cookie_2)
    after_reuse_resp = await client.post("/api/auth/refresh")
    assert after_reuse_resp.status_code == 401

    reuse_audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "auth.refresh_reuse_detected")
    )
    assert reuse_audit is not None


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token(client: AsyncClient) -> None:
    settings = get_settings()
    login_resp = await client.post(
        "/api/auth/login",
        json={"email": settings.seed_fan_email, "password": settings.seed_fan_password},
    )
    cookie_val = login_resp.cookies.get(settings.refresh_cookie_name)
    assert cookie_val

    client.cookies.set(settings.refresh_cookie_name, cookie_val)
    logout_resp = await client.post("/api/auth/logout")
    assert logout_resp.status_code == 200

    # Refreshing after logout must fail
    client.cookies.set(settings.refresh_cookie_name, cookie_val)
    refresh_resp = await client.post("/api/auth/refresh")
    assert refresh_resp.status_code == 401


@pytest.mark.asyncio
async def test_rbac_enforcement_for_admin_routes(client: AsyncClient) -> None:
    settings = get_settings()
    match_id = uuid.uuid4()

    # Unauthenticated -> 401
    unauth_sim = await client.post(f"/api/matches/{match_id}/simulate")
    assert unauth_sim.status_code == 401

    # Fan -> 403
    fan_login = await client.post(
        "/api/auth/login",
        json={"email": settings.seed_fan_email, "password": settings.seed_fan_password},
    )
    fan_token = fan_login.json()["token"]
    fan_sim = await client.post(
        f"/api/matches/{match_id}/simulate",
        headers={"Authorization": f"Bearer {fan_token}"},
    )
    assert fan_sim.status_code == 403

    fan_logs = await client.get(
        "/api/admin/audit-logs",
        headers={"Authorization": f"Bearer {fan_token}"},
    )
    assert fan_logs.status_code == 403

    # Admin -> passes RBAC guard (audit logs 200, simulate 200 on demo match)
    admin_login = await client.post(
        "/api/auth/login",
        json={"email": settings.seed_admin_email, "password": settings.seed_admin_password},
    )
    admin_token = admin_login.json()["token"]
    admin_sim = await client.post(
        "/api/matches/demo/simulate",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"action": "ball", "runs_batter": 4},
    )
    assert admin_sim.status_code == 200
    assert admin_sim.json()["emitted_balls"][0]["runs_batter"] == 4

    admin_logs = await client.get(
        "/api/admin/audit-logs",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_logs.status_code == 200
    actions = [row["action"] for row in admin_logs.json()]
    assert "admin.simulate" in actions


@pytest.mark.asyncio
async def test_sliding_window_rate_limiter_blocks_excess_logins(client: AsyncClient) -> None:
    for _ in range(10):
        resp = await client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "wrong"},
        )
        assert resp.status_code == 401

    blocked = await client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrong"},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
