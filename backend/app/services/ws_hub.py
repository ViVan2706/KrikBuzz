import asyncio
import json
import logging
import uuid
from collections import defaultdict
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import update

from app.core.database import AsyncSessionLocal
from app.models import Ball
from app.services import groq_ai

logger = logging.getLogger(__name__)

SLOW_CLIENT_SENTINEL = "__SLOW_CLIENT_DROP__"


def match_channel(match_id: uuid.UUID | str) -> str:
    return f"match:{match_id}:events"


async def publish_match_event(
    redis: Redis, match_id: uuid.UUID | str, event: dict[str, Any]
) -> None:
    """Publish a JSON event frame to Redis Pub/Sub for cross-instance fan-out."""
    payload = json.dumps(event, default=str)
    await redis.publish(match_channel(match_id), payload)


class MatchWebSocketHub:
    """In-process WebSocket fan-out registry with bounded queues for slow-client isolation."""

    def __init__(self, max_queue_size: int = 1024) -> None:
        self._max_queue_size = max_queue_size
        self._clients: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)

    def register(self, match_id: str) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=self._max_queue_size)
        self._clients[match_id].add(queue)
        return queue

    def unregister(self, match_id: str, queue: asyncio.Queue[str]) -> None:
        clients = self._clients.get(match_id)
        if not clients:
            return
        clients.discard(queue)
        if not clients:
            self._clients.pop(match_id, None)

    def client_count(self, match_id: str | None = None) -> int:
        if match_id is not None:
            return len(self._clients.get(match_id, ()))
        return sum(len(qset) for qset in self._clients.values())

    def broadcast_local(self, match_id: str, payload: str) -> None:
        """Non-blocking fan-out to all local sockets subscribed to match_id.

        Slow clients whose bounded queue overflows are evicted so healthy clients
        never stall.
        """
        clients = list(self._clients.get(match_id, ()))
        for queue in clients:
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                logger.warning("Dropping slow WebSocket client on match %s", match_id)
                self.unregister(match_id, queue)
                try:
                    # Make room for sentinel if needed
                    _ = queue.get_nowait()
                    queue.put_nowait(SLOW_CLIENT_SENTINEL)
                except asyncio.QueueEmpty:
                    pass


async def run_redis_pubsub_listener(redis: Redis, hub: MatchWebSocketHub) -> None:
    """Subscribe to match:*:events on Redis Pub/Sub and fan out to local WebSockets."""
    while True:
        pubsub = redis.pubsub()
        try:
            await pubsub.psubscribe("match:*:events")
            async for message in pubsub.listen():
                if message is None:
                    continue
                if message.get("type") != "pmessage":
                    continue
                channel = message.get("channel", "")
                data = message.get("data")
                if not isinstance(channel, str) or not isinstance(data, str):
                    continue
                parts = channel.split(":")
                if len(parts) == 3 and parts[0] == "match" and parts[2] == "events":
                    hub.broadcast_local(parts[1], data)
        except asyncio.CancelledError:
            await pubsub.aclose()
            raise
        except Exception as exc:
            logger.warning("Redis Pub/Sub listener error: %s; reconnecting in 1s", exc)
            try:
                await pubsub.aclose()
            except Exception:
                pass
            await asyncio.sleep(1.0)


class CommentaryWorker:
    """Non-blocking background queue for async 1-line Groq ball commentary."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)

    def enqueue(self, item: dict[str, Any]) -> None:
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            logger.warning("Commentary queue full; dropping seq=%s", item.get("seq"))

    async def run(self) -> None:
        while True:
            try:
                item = await self._queue.get()
                try:
                    commentary = await groq_ai.generate_ball_commentary(item["ball_data"])
                    match_id = uuid.UUID(str(item["match_id"]))
                    ball_id = uuid.UUID(str(item["ball_id"]))

                    async with AsyncSessionLocal() as db:
                        await db.execute(
                            update(Ball)
                            .where(Ball.id == ball_id)
                            .values(commentary=commentary)
                        )
                        await db.commit()

                    await publish_match_event(
                        self._redis,
                        match_id,
                        {
                            "type": "commentary",
                            "match_id": str(match_id),
                            "ball_id": str(ball_id),
                            "seq": item["seq"],
                            "commentary": commentary,
                        },
                    )
                except Exception as exc:
                    logger.warning("Commentary worker failed for ball %s: %s", item.get("seq"), exc)
                finally:
                    self._queue.task_done()
            except asyncio.CancelledError:
                raise
