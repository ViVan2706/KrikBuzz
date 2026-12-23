import asyncio
import logging
import random

from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.redis import distributed_lock
from app.models import Match
from app.services.scorecard import ingest_ball, reset_demo_match
from app.services.ws_hub import CommentaryWorker

logger = logging.getLogger(__name__)

# Weighted realistic T20/T5 ball outcome generator
_OUTCOMES: list[tuple[dict, float]] = [
    ({"runs_batter": 0, "extras_type": None, "extras_runs": 0, "is_wicket": False}, 0.28),
    ({"runs_batter": 1, "extras_type": None, "extras_runs": 0, "is_wicket": False}, 0.31),
    ({"runs_batter": 2, "extras_type": None, "extras_runs": 0, "is_wicket": False}, 0.10),
    ({"runs_batter": 3, "extras_type": None, "extras_runs": 0, "is_wicket": False}, 0.02),
    ({"runs_batter": 4, "extras_type": None, "extras_runs": 0, "is_wicket": False}, 0.12),
    ({"runs_batter": 6, "extras_type": None, "extras_runs": 0, "is_wicket": False}, 0.06),
    ({"runs_batter": 0, "extras_type": "wide", "extras_runs": 1, "is_wicket": False}, 0.04),
    ({"runs_batter": 1, "extras_type": "noball", "extras_runs": 1, "is_wicket": False}, 0.01),
    (
        {
            "runs_batter": 0,
            "extras_type": None,
            "extras_runs": 0,
            "is_wicket": True,
            "wicket_kind": "caught",
        },
        0.04,
    ),
    (
        {
            "runs_batter": 0,
            "extras_type": None,
            "extras_runs": 0,
            "is_wicket": True,
            "wicket_kind": "bowled",
        },
        0.02,
    ),
]


def pick_random_ball_outcome() -> dict:
    choices = [item[0] for item in _OUTCOMES]
    weights = [item[1] for item in _OUTCOMES]
    return dict(random.choices(choices, weights=weights, k=1)[0])


async def run_demo_simulator_loop(
    redis: Redis,
    commentary_worker: CommentaryWorker,
) -> None:
    """Background loop ticking all active demo matches at least once every 3 seconds."""
    settings = get_settings()
    interval = max(0.5, settings.simulator_interval_seconds)

    while True:
        try:
            async with distributed_lock(
                redis, "demo_simulator_leader", ttl_seconds=max(5, int(interval * 2))
            ) as is_leader:
                if is_leader:
                    async with AsyncSessionLocal() as db:
                        demo_matches = (
                            await db.scalars(select(Match).where(Match.is_demo.is_(True)))
                        ).all()

                        for demo_match in demo_matches:
                            if await redis.get(f"sim:paused:{demo_match.id}"):
                                continue
                            if demo_match.status == "completed":
                                # Wait one tick so fans see the final score & summary before looping
                                cooldown_key = f"sim:reset_wait:{demo_match.id}"
                                if await redis.get(cooldown_key) is None:
                                    await redis.set(cooldown_key, "1", ex=30)
                                    continue
                                await redis.delete(cooldown_key)
                                await reset_demo_match(db, redis, demo_match)
                                continue

                            if demo_match.status == "live":
                                outcome = pick_random_ball_outcome()
                                await ingest_ball(
                                    db,
                                    redis,
                                    match_id=demo_match.id,
                                    commentary_worker=commentary_worker,
                                    **outcome,
                                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Demo simulator tick error: %s", exc)

        await asyncio.sleep(interval)
