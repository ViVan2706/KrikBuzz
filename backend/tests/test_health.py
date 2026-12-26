import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Ball, Match, User


def test_database_url_normalization_for_render_postgres() -> None:
    s1 = Settings(database_url="postgres://user:pass@dpg-host:5432/krikbuzz?sslmode=require")
    s2 = Settings(database_url="postgresql://user:pass@dpg-host:5432/krikbuzz")
    assert s1.database_url == "postgresql+asyncpg://user:pass@dpg-host:5432/krikbuzz?ssl=require"
    assert s2.database_url == "postgresql+asyncpg://user:pass@dpg-host:5432/krikbuzz"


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
    cwc_match = await db_session.scalar(select(Match).where(Match.slug == "demo"))

    assert admin is not None and admin.role == "admin"
    assert fan is not None and fan.role == "fan"
    assert cwc_match is not None and cwc_match.is_demo is True
    assert cwc_match.format == "ODI"
    assert cwc_match.overs_limit == 50

    balls = (
        await db_session.scalars(
            select(Ball).where(Ball.match_id == cwc_match.id).order_by(Ball.seq)
        )
    ).all()
    assert balls == []
