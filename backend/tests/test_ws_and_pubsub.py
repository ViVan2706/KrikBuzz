import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.testclient import TestClient

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.models import Match
from app.services.scorecard import ingest_ball
from app.services.seed import seed_database
from app.services.ws_hub import (
    SLOW_CLIENT_SENTINEL,
    MatchWebSocketHub,
    publish_match_event,
    run_redis_pubsub_listener,
)


def test_websocket_replay_since_seq_via_testclient(
    tmp_path: Path, fake_redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "ws_replay.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    async def _init_db() -> None:
        eng = create_async_engine(db_url, echo=False)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)
        async with maker() as s:
            await seed_database(s)
            cwc = await s.scalar(select(Match).where(Match.slug == "demo"))
            assert cwc is not None
            for r in (4, 0, 6, 1):
                await ingest_ball(s, fake_redis, match_id=cwc.id, runs_batter=r)
        await eng.dispose()

    asyncio.run(_init_db())

    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "feed_api_base_url", "")
    app = create_app()
    app.state.redis = fake_redis
    app.state.ws_hub = MatchWebSocketHub()

    test_engine = create_async_engine(db_url, echo=False)
    test_maker = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    async def _override_db():
        async with test_maker() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db

    with TestClient(app) as tc:
        with tc.websocket_connect("/ws?matchId=demo&since=2") as ws:
            snap = json.loads(ws.receive_text())
            assert snap["type"] == "snapshot"

            b3 = json.loads(ws.receive_text())
            b4 = json.loads(ws.receive_text())
            assert b3["type"] == "ball" and b3["seq"] == 3 and b3["replayed"] is True
            assert b4["type"] == "ball" and b4["seq"] == 4 and b4["replayed"] is True

            done_frame = json.loads(ws.receive_text())
            assert done_frame["type"] == "replay_complete" and done_frame["seq"] == 4

            ws.send_text("ping")
            pong = json.loads(ws.receive_text())
            assert pong["type"] == "pong"

    asyncio.run(test_engine.dispose())


@pytest.mark.asyncio
async def test_two_hub_instances_stay_in_sync_via_redis_pubsub(fake_redis) -> None:
    """Verify two independent MatchWebSocketHub instances receive events via Redis Pub/Sub."""
    hub_instance_1 = MatchWebSocketHub()
    hub_instance_2 = MatchWebSocketHub()

    task_1 = asyncio.create_task(run_redis_pubsub_listener(fake_redis, hub_instance_1))
    task_2 = asyncio.create_task(run_redis_pubsub_listener(fake_redis, hub_instance_2))
    await asyncio.sleep(0.05)

    try:
        q1 = hub_instance_1.register("match-abc")
        q2 = hub_instance_2.register("match-abc")

        await publish_match_event(
            fake_redis,
            "match-abc",
            {"type": "ball", "seq": 10, "runs_batter": 6},
        )
        await asyncio.sleep(0.05)

        msg1 = json.loads(q1.get_nowait())
        msg2 = json.loads(q2.get_nowait())
        assert msg1["seq"] == 10 and msg1["runs_batter"] == 6
        assert msg2["seq"] == 10 and msg2["runs_batter"] == 6
    finally:
        task_1.cancel()
        task_2.cancel()
        await asyncio.gather(task_1, task_2, return_exceptions=True)


def test_slow_client_isolation_does_not_block_fast_client() -> None:
    hub = MatchWebSocketHub(max_queue_size=2)
    slow_q = hub.register("m1")
    fast_q = hub.register("m1")

    hub.broadcast_local("m1", json.dumps({"seq": 1}))
    hub.broadcast_local("m1", json.dumps({"seq": 2}))
    assert json.loads(fast_q.get_nowait())["seq"] == 1
    assert json.loads(fast_q.get_nowait())["seq"] == 2

    hub.broadcast_local("m1", json.dumps({"seq": 3}))
    assert json.loads(fast_q.get_nowait())["seq"] == 3
    items = []
    while not slow_q.empty():
        items.append(slow_q.get_nowait())
    assert SLOW_CLIENT_SENTINEL in items
    assert hub.client_count("m1") == 1


@pytest.mark.asyncio
async def test_50_concurrent_ws_clients_fanout_under_1s(fake_redis) -> None:
    """Verify 50 concurrent subscribers receive a broadcast ball via Redis Pub/Sub in < 1s."""
    hub = MatchWebSocketHub()
    listener_task = asyncio.create_task(run_redis_pubsub_listener(fake_redis, hub))
    await asyncio.sleep(0.05)

    queues = [hub.register("match-50") for _ in range(50)]
    try:
        t0 = asyncio.get_running_loop().time()
        await publish_match_event(
            fake_redis,
            "match-50",
            {"type": "ball", "seq": 99, "runs_batter": 4},
        )

        async def _recv(q: asyncio.Queue[str]) -> dict:
            raw = await asyncio.wait_for(q.get(), timeout=1.0)
            return json.loads(raw)

        results = await asyncio.gather(*(_recv(q) for q in queues))
        elapsed = asyncio.get_running_loop().time() - t0
        assert elapsed < 1.0
        assert all(item["type"] == "ball" and item["seq"] == 99 for item in results)
    finally:
        listener_task.cancel()
        await asyncio.gather(listener_task, return_exceptions=True)
