import asyncio
from collections import defaultdict
from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.main import create_app
from app.services.seed import seed_database


class FakeRedis:
    """In-memory async Redis stand-in for unit/contract tests."""

    def __init__(self) -> None:
        self._kv: dict[str, str] = {}
        self._zsets: dict[str, list[tuple[str, int]]] = defaultdict(list)

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self._kv.get(key)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self._kv:
            return False
        self._kv[key] = value
        return True

    async def delete(self, key: str) -> int:
        return 1 if self._kv.pop(key, None) is not None else 0

    async def eval(self, script: str, numkeys: int, *args: str):
        # Sliding-window Lua script emulation
        if "ZREMRANGEBYSCORE" in script:
            key = args[0]
            now = int(args[1])
            window_ms = int(args[2])
            limit = int(args[3])
            member = args[4]

            entries = [item for item in self._zsets[key] if item[1] > now - window_ms]
            self._zsets[key] = entries
            if len(entries) >= limit:
                oldest_score = entries[0][1]
                retry_ms = max(1, window_ms - (now - oldest_score))
                return [0, len(entries), retry_ms]
            entries.append((member, now))
            return [1, len(entries), 0]

        # Distributed lock release script emulation
        key = args[0]
        token = args[1]
        if self._kv.get(key) == token:
            del self._kv[key]
            return 1
        return 0

    async def aclose(self) -> None:
        return None


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_database(session)
        yield session

    await engine.dispose()


@pytest.fixture
def fake_redis() -> FakeRedis:
    return FakeRedis()


@pytest.fixture
async def client(
    db_session: AsyncSession, fake_redis: FakeRedis
) -> AsyncGenerator[AsyncClient, None]:
    app = create_app()
    app.state.redis = fake_redis

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client

    app.dependency_overrides.clear()
    await asyncio.sleep(0)
