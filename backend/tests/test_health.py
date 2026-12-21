import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ball, Match, User


@pytest.mark.asyncio
async def test_health_and_security_headers(client: AsyncClient) -> None:
    resp = await client.get("/api/health", headers={"X-Request-ID": "req-test-123"})
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert resp.headers["X-Request-ID"] == "req-test-123"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]


@pytest.mark.asyncio
async def test_readiness_endpoint(client: AsyncClient) -> None:
    resp = await client.get("/api/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["redis"] == "ok"


@pytest.mark.asyncio
async def test_seed_data_present_and_idempotent(db_session: AsyncSession) -> None:
    admin = await db_session.scalar(select(User).where(User.email == "admin@krikbuzz.dev"))
    fan = await db_session.scalar(select(User).where(User.email == "fan@krikbuzz.dev"))
    demo_match = await db_session.scalar(select(Match).where(Match.slug == "demo-live-t20"))

    assert admin is not None and admin.role == "admin"
    assert fan is not None and fan.role == "fan"
    assert demo_match is not None and demo_match.is_demo is True

    balls = (
        await db_session.scalars(
            select(Ball).where(Ball.match_id == demo_match.id).order_by(Ball.seq)
        )
    ).all()
    assert [b.seq for b in balls] == [1, 2, 3, 4]
