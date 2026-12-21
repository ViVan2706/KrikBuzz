import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Request
from redis.asyncio import Redis

from app.core.config import get_settings

# Atomic sliding-window rate limiter using Redis sorted sets.
# Returns [allowed (1 or 0), current_count, retry_after_ms].
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window_ms)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if #oldest >= 2 then
        retry_ms = math.max(1, window_ms - (now - tonumber(oldest[2])))
    end
    return {0, count, retry_ms}
end

redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window_ms)
return {1, count + 1, 0}
"""


async def create_redis_client() -> Redis:
    settings = get_settings()
    return Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


async def check_rate_limit(
    redis: Redis,
    key: str,
    limit: int,
    window_seconds: int,
) -> tuple[bool, int, int]:
    """Check an atomic sliding-window rate limit.

    Returns (allowed, remaining, retry_after_seconds).
    """
    now_ms = int(time.time() * 1000)
    window_ms = window_seconds * 1000
    member = f"{now_ms}:{uuid.uuid4().hex}"
    allowed, count, retry_ms = await redis.eval(
        _SLIDING_WINDOW_LUA,
        1,
        key,
        str(now_ms),
        str(window_ms),
        str(limit),
        member,
    )
    is_allowed = bool(int(allowed))
    remaining = max(0, limit - int(count))
    retry_after_s = max(1, (int(retry_ms) + 999) // 1000) if not is_allowed else 0
    return is_allowed, remaining, retry_after_s


@asynccontextmanager
async def distributed_lock(
    redis: Redis,
    lock_name: str,
    ttl_seconds: int = 15,
) -> AsyncIterator[bool]:
    """Acquire a non-blocking Redis distributed lock and release safely on exit."""
    token = uuid.uuid4().hex
    key = f"lock:{lock_name}"
    acquired = bool(await redis.set(key, token, ex=ttl_seconds, nx=True))
    try:
        yield acquired
    finally:
        if acquired:
            release_script = (
                "if redis.call('GET', KEYS[1]) == ARGV[1] then "
                "return redis.call('DEL', KEYS[1]) else return 0 end"
            )
            await redis.eval(release_script, 1, key, token)
