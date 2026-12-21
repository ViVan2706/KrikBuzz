from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.schemas.common import HealthResponse, ReadyResponse

router = APIRouter(tags=["health"])


@router.get("/api/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/api/health/ready", response_model=ReadyResponse)
async def readiness_check(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReadyResponse:
    settings = get_settings()
    redis = get_redis(request)

    try:
        await db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not ready",
        ) from exc

    try:
        pong = await redis.ping()
        redis_status = "ok" if pong else "error"
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis is not ready",
        ) from exc

    return ReadyResponse(
        status="ok",
        database=db_status,
        redis=redis_status,
        instance_id=settings.instance_id,
    )
