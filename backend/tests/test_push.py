from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from pywebpush import WebPushException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Match, PushSubscription
from app.services import push as push_service


@pytest.mark.asyncio
async def test_push_subscribe_unsubscribe_and_wicket_dispatch(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", "test-public-key")
    monkeypatch.setattr(settings, "vapid_private_key", "test-private-key")

    key_resp = await client.get("/api/push/vapid-public-key")
    assert key_resp.status_code == 200
    assert key_resp.json() == {"public_key": "test-public-key", "enabled": True}

    demo = await db_session.scalar(select(Match).where(Match.slug == "cwc-2023-final"))
    assert demo is not None

    sub_resp = await client.post(
        "/api/push/subscribe",
        json={
            "endpoint": "https://push.example.com/sub/1",
            "keys": {"p256dh": "BEl62iUYgUivxIkv69yViEuiBIa", "auth": "tBHItJI5svbpez7KI"},
            "match_id": str(demo.id),
        },
    )
    assert sub_resp.status_code == 201

    sub_gone = await client.post(
        "/api/push/subscribe",
        json={
            "endpoint": "https://push.example.com/sub/gone",
            "keys": {"p256dh": "BEl62iUYgUivxIkv69yViEuiBIb", "auth": "tBHItJI5svbpez7KJ"},
            "match_id": str(demo.id),
        },
    )
    assert sub_gone.status_code == 201

    delivered: list[str] = []

    def _fake_webpush(sub_info, data, priv, claims):
        if sub_info["endpoint"].endswith("/gone"):
            raise WebPushException("Gone", response=SimpleNamespace(status_code=410))
        delivered.append(sub_info["endpoint"])

    monkeypatch.setattr(push_service, "_send_single_webpush", _fake_webpush)

    sent_count = await push_service.send_wicket_push_notifications(
        demo.id,
        {"title": "WICKET!", "body": "Out!"},
        db=db_session,
    )
    assert sent_count == 1
    assert delivered == ["https://push.example.com/sub/1"]

    # Expired 410 subscription must be pruned automatically
    remaining = (await db_session.scalars(select(PushSubscription))).all()
    assert [r.endpoint for r in remaining] == ["https://push.example.com/sub/1"]

    del_resp = await client.request(
        "DELETE",
        "/api/push/subscribe",
        json={"endpoint": "https://push.example.com/sub/1"},
    )
    assert del_resp.status_code == 200
    assert (await db_session.scalars(select(PushSubscription))).all() == []
