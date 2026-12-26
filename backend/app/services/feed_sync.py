import logging
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Ball, Match
from app.services.scorecard import ingest_external_ball, reset_demo_match
from app.services.ws_hub import CommentaryWorker, publish_match_event

logger = logging.getLogger(__name__)


async def _set_feed_online(redis: Redis, match: Match, online: bool) -> None:
    key = f"feed:online:{match.id}"
    new_val = "1" if online else "0"
    prev = await redis.get(key)
    await redis.set(key, new_val, ex=60)
    if prev != new_val:
        await redis.delete(f"match:snapshot:{match.id}")
        await publish_match_event(
            redis,
            match.id,
            {
                "type": "feed_status",
                "match_id": str(match.id),
                "online": online,
            },
        )


async def fetch_external_balls_since(
    base_url: str, *, since: int, timeout_seconds: float = 5.0
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/api/balls"
    timeout = httpx.Timeout(timeout_seconds, connect=2.5)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        resp = await client.get(url, params={"since": since})
        resp.raise_for_status()
        return resp.json()


async def post_external_simulator(
    base_url: str, *, path: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}{path}"
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()


async def sync_match_from_external_api(
    db: AsyncSession,
    redis: Redis,
    match: Match,
    *,
    commentary_worker: CommentaryWorker | None = None,
) -> list[Ball]:
    """Pull revealed deliveries from FEED_API_BASE_URL and ingest into Postgres/WS."""
    settings = get_settings()
    base_url = settings.feed_api_base_url.strip()
    if not base_url:
        return []

    max_seq_stmt = select(func.coalesce(func.max(Ball.seq), 0)).where(
        Ball.match_id == match.id
    )
    local_max_seq = int((await db.scalar(max_seq_stmt)) or 0)

    try:
        payload = await fetch_external_balls_since(base_url, since=local_max_seq)
    except Exception as exc:
        logger.warning("External feed unreachable for %s: %s", match.slug, exc)
        await _set_feed_online(redis, match, False)
        return []

    await _set_feed_online(redis, match, True)
    remote_current_seq = int(payload.get("current_seq", 0))

    # If the external simulator looped back or was reset to an earlier seq, reset locally too
    if remote_current_seq < local_max_seq:
        logger.info(
            "External feed reset detected (remote=%s < local=%s); resetting match %s",
            remote_current_seq,
            local_max_seq,
            match.slug,
        )
        await reset_demo_match(db, redis, match)
        local_max_seq = 0
        try:
            payload = await fetch_external_balls_since(base_url, since=0)
        except Exception as exc:
            logger.warning("External feed reset fetch failed: %s", exc)
            await _set_feed_online(redis, match, False)
            return []

    incoming: list[dict[str, Any]] = payload.get("balls", [])
    if not incoming:
        return []

    ingested: list[Ball] = []
    # When catching up more than 3 balls (initial boot / jump), ingest backlog quietly
    # and emit live WS/commentary for the final ball.
    quiet_cutoff = len(incoming) - 1 if len(incoming) > 3 else -1
    for idx, ball_payload in enumerate(incoming):
        is_quiet = idx < quiet_cutoff
        b = await ingest_external_ball(
            db,
            redis,
            match_id=match.id,
            ball_payload=ball_payload,
            commentary_worker=None if is_quiet else commentary_worker,
            quiet=is_quiet,
        )
        ingested.append(b)

    return ingested
