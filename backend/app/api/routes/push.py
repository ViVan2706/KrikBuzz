from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models import User
from app.schemas.common import MessageResponse
from app.schemas.push import (
    PushSubscribeRequest,
    PushSubscriptionOut,
    PushUnsubscribeRequest,
    VapidPublicKeyResponse,
)
from app.services.push import delete_push_subscription, upsert_push_subscription

router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/vapid-public-key", response_model=VapidPublicKeyResponse)
async def get_vapid_public_key() -> VapidPublicKeyResponse:
    settings = get_settings()
    enabled = bool(settings.vapid_public_key and settings.vapid_private_key)
    return VapidPublicKeyResponse(public_key=settings.vapid_public_key, enabled=enabled)


@router.post("/subscribe", response_model=PushSubscriptionOut, status_code=201)
async def subscribe_push(
    payload: PushSubscribeRequest,
    request: Request,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> PushSubscriptionOut:
    sub = await upsert_push_subscription(
        db,
        endpoint=str(payload.endpoint),
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
        user_id=current_user.id if current_user else None,
        match_id=payload.match_id,
        user_agent=request.headers.get("User-Agent"),
    )
    return PushSubscriptionOut.model_validate(sub)


@router.delete("/subscribe", response_model=MessageResponse)
async def unsubscribe_push(
    payload: PushUnsubscribeRequest,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    removed = await delete_push_subscription(db, endpoint=str(payload.endpoint))
    return MessageResponse(message=f"Removed {removed} subscription(s)")
