import asyncio
import fnmatch
from collections import defaultdict
from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.services.seed import seed_database
from app.services.ws_hub import MatchWebSocketHub


class FakePubSub:
    """In-memory async Redis Pub/Sub subscriber for unit & multi-instance tests."""

    def __init__(self, broker: "FakeRedis") -> None:
        self._broker = broker
        self._patterns: set[str] = set()
        self._queue: asyncio.Queue[dict] = asyncio.Queue()

    async def psubscribe(self, *patterns: str) -> None:
        self._patterns.update(patterns)
        self._broker._subscribers.add(self)

    def matches(self, channel: str) -> bool:
        return any(fnmatch.fnmatch(channel, pat) for pat in self._patterns)

    async def push(self, channel: str, data: str) -> None:
        await self._queue.put({"type": "pmessage", "channel": channel, "data": data})

    async def listen(self) -> AsyncGenerator[dict, None]:
        while True:
            msg = await self._queue.get()
            yield msg

    async def aclose(self) -> None:
        self._broker._subscribers.discard(self)


class FakeRedis:
    """In-memory async Redis stand-in supporting KV, Lua rate limits, locks, and Pub/Sub."""

    def __init__(self) -> None:
        self._kv: dict[str, str] = {}
        self._zsets: dict[str, list[tuple[str, int]]] = defaultdict(list)
        self._subscribers: set[FakePubSub] = set()
        self.published: list[tuple[str, str]] = []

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

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        deliveries = 0
        for sub in list(self._subscribers):
            if sub.matches(channel):
                await sub.push(channel, message)
                deliveries += 1
        return deliveries

    def pubsub(self) -> FakePubSub:
        return FakePubSub(self)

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
async def db_engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    session_factory = async_sessionmaker(
        bind=db_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        await seed_database(session)
        yield session


@pytest.fixture
def fake_redis() -> FakeRedis:
    return FakeRedis()


@pytest.fixture
def ws_app(db_session: AsyncSession, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "feed_api_base_url", "")
    app = create_app()
    app.state.redis = fake_redis
    app.state.ws_hub = MatchWebSocketHub()

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    return app


@pytest.fixture
async def client(ws_app) -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=ws_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
    ws_app.dependency_overrides.clear()
    await asyncio.sleep(0)
