import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, auth, health, matches, push, ws
from app.core.config import get_settings
from app.core.database import engine
from app.core.middleware import RequestContextAndSecurityMiddleware
from app.core.redis import create_redis_client
from app.services.simulator import run_demo_simulator_loop
from app.services.ws_hub import (
    CommentaryWorker,
    MatchWebSocketHub,
    run_redis_pubsub_listener,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    owns_redis = getattr(app.state, "redis", None) is None
    redis = await create_redis_client() if owns_redis else app.state.redis
    hub = getattr(app.state, "ws_hub", None) or MatchWebSocketHub()
    commentary_worker = getattr(app.state, "commentary_worker", None) or CommentaryWorker(redis)

    app.state.redis = redis
    app.state.ws_hub = hub
    app.state.commentary_worker = commentary_worker

    tasks: list[asyncio.Task] = [
        asyncio.create_task(run_redis_pubsub_listener(redis, hub)),
        asyncio.create_task(commentary_worker.run()),
    ]
    if settings.simulator_enabled and settings.app_env != "test":
        tasks.append(asyncio.create_task(run_demo_simulator_loop(redis, commentary_worker)))

    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if owns_redis:
            await redis.aclose()
            await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextAndSecurityMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(matches.router)
    app.include_router(push.router)
    app.include_router(ws.router)

    return app


app = create_app()
