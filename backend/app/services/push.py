import asyncio
import json
import logging
import uuid
from typing import Any

from pywebpush import WebPushException, webpush
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models import PushSubscription

logger = logging.getLogger(__name__)


async def upsert_push_subscription(
    db: AsyncSession,
    *,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_id: uuid.UUID | None,
    match_id: uuid.UUID | None,
    user_agent: str | None,
) -> PushSubscription:
    existing = await db.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == endpoint)
    )
    if existing is not None:
        existing.p256dh = p256dh
        existing.auth = auth
        existing.user_id = user_id or existing.user_id
        existing.match_id = match_id
        existing.user_agent = user_agent[:512] if user_agent else existing.user_agent
        await db.commit()
        await db.refresh(existing)
        return existing

    sub = PushSubscription(
        user_id=user_id,
        match_id=match_id,
        endpoint=endpoint,
        p256dh=p256dh,
        auth=auth,
        user_agent=user_agent[:512] if user_agent else None,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    return sub


async def delete_push_subscription(db: AsyncSession, *, endpoint: str) -> int:
    result = await db.execute(
        delete(PushSubscription).where(PushSubscription.endpoint == endpoint)
    )
    await db.commit()
    return int(result.rowcount or 0)


def _send_single_webpush(
    subscription_info: dict[str, Any],
    data: str,
    vapid_private_key: str,
    vapid_claims: dict[str, str],
) -> None:
    webpush(
        subscription_info=subscription_info,
        data=data,
        vapid_private_key=vapid_private_key,
        vapid_claims=vapid_claims,
        ttl=60,
    )


async def send_wicket_push_notifications(
    match_id: uuid.UUID,
    payload: dict[str, Any],
    db: AsyncSession | None = None,
) -> int:
    """Deliver Web Push notifications for a wicket event; returns successful send count."""
    settings = get_settings()
    if not settings.vapid_private_key or not settings.vapid_public_key:
        return 0

    async def _run_with_session(session: AsyncSession) -> int:
        subs = (
            await session.scalars(
                select(PushSubscription).where(
                    or_(
                        PushSubscription.match_id == match_id,
                        PushSubscription.match_id.is_(None),
                    )
                )
            )
        ).all()
        if not subs:
            return 0

        data_str = json.dumps(payload)
        claims = {"sub": settings.vapid_subject}
        sent = 0
        expired_ids: list[uuid.UUID] = []

        for sub in subs:
            sub_info = {
                "endpoint": sub.endpoint,
                "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
            }
            for attempt in range(2):
                try:
                    await asyncio.to_thread(
                        _send_single_webpush,
                        sub_info,
                        data_str,
                        settings.vapid_private_key,
                        claims,
                    )
                    sent += 1
                    break
                except WebPushException as exc:
                    status_code = getattr(getattr(exc, "response", None), "status_code", None)
                    if status_code in (404, 410):
                        expired_ids.append(sub.id)
                        break
                    if attempt == 0:
                        await asyncio.sleep(0.3)
                    else:
                        logger.warning("Web Push failed (%s): %s", status_code, exc)
                except Exception as exc:
                    logger.warning("Unexpected Web Push error: %s", exc)
                    break

        if expired_ids:
            await session.execute(
                delete(PushSubscription).where(PushSubscription.id.in_(expired_ids))
            )
            await session.commit()

        return sent

    if db is not None:
        return await _run_with_session(db)

    async with AsyncSessionLocal() as session:
        return await _run_with_session(session)
