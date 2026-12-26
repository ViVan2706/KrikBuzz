import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal, get_db
from app.models import Ball
from app.schemas.match import BallOut
from app.services import scorecard
from app.services.ws_hub import SLOW_CLIENT_SENTINEL, MatchWebSocketHub

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])


@asynccontextmanager
async def _short_lived_ws_db(websocket: WebSocket) -> AsyncIterator[AsyncSession]:
    """Checkout a DB session ONLY for initial resolve + replay, then release immediately."""
    override = websocket.app.dependency_overrides.get(get_db)
    if override is not None:
        gen = override()
        db = await gen.__anext__()
        try:
            yield db
        finally:
            await gen.aclose()
        return

    async with AsyncSessionLocal() as db:
        yield db


@router.websocket("/ws")
async def match_websocket(
    websocket: WebSocket,
    matchId: str = Query(..., min_length=1),
    since: int = Query(default=0, ge=0),
) -> None:
    """Replay missed balls (seq > since) from PostgreSQL, then stream live Redis Pub/Sub."""
    async with _short_lived_ws_db(websocket) as db:
        try:
            match = await scorecard.resolve_match(db, matchId)
        except HTTPException:
            await websocket.close(code=4004, reason="Match not found")
            return

        hub: MatchWebSocketHub = websocket.app.state.ws_hub
        redis = websocket.app.state.redis
        match_key = str(match.id)

        # Subscribe BEFORE querying Postgres so zero balls are missed in the gap
        queue = hub.register(match_key)
        await websocket.accept()
        send_lock = asyncio.Lock()

        async def _send_json_text(text: str) -> None:
            async with send_lock:
                await websocket.send_text(text)

        try:
            detail = await scorecard.build_match_detail(db, redis, match)
            await _send_json_text(
                json.dumps(
                    {
                        "type": "snapshot",
                        "match_id": match_key,
                        "detail": detail.model_dump(mode="json"),
                    }
                )
            )

            # Replay all missed balls strictly in ascending seq order
            missed_balls = (
                await db.scalars(
                    select(Ball)
                    .where(Ball.match_id == match.id, Ball.seq > since)
                    .order_by(Ball.seq.asc())
                )
            ).all()
        except WebSocketDisconnect:
            hub.unregister(match_key, queue)
            return
        except BaseException:
            hub.unregister(match_key, queue)
            raise

    # DB session is now released back to the pool before streaming live events
    try:
        high_water_seq = since
        for b in missed_balls:
            ball_out = BallOut.model_validate(b)
            await _send_json_text(
                json.dumps(
                    {
                        "type": "ball",
                        "seq": b.seq,
                        "match_id": match_key,
                        "replayed": True,
                        "ball": ball_out.model_dump(mode="json"),
                    }
                )
            )
            if b.seq > high_water_seq:
                high_water_seq = b.seq

        # Drain buffered Pub/Sub events that arrived during DB replay, deduplicating by seq
        while not queue.empty():
            raw = queue.get_nowait()
            if raw == SLOW_CLIENT_SENTINEL:
                await websocket.close(code=1008, reason="Slow consumer evicted")
                return
            try:
                parsed = json.loads(raw)
                if parsed.get("type") == "ball" and int(parsed.get("seq", 0)) <= high_water_seq:
                    continue
                if parsed.get("type") == "ball":
                    high_water_seq = max(high_water_seq, int(parsed.get("seq", 0)))
            except Exception:
                pass
            await _send_json_text(raw)

        await _send_json_text(
            json.dumps({"type": "replay_complete", "match_id": match_key, "seq": high_water_seq})
        )

        async def _writer() -> None:
            nonlocal high_water_seq
            while True:
                raw_msg = await queue.get()
                if raw_msg == SLOW_CLIENT_SENTINEL:
                    await websocket.close(code=1008, reason="Slow consumer evicted")
                    return
                try:
                    parsed = json.loads(raw_msg)
                    if parsed.get("type") == "ball":
                        seq_val = int(parsed.get("seq", 0))
                        if seq_val <= high_water_seq:
                            continue
                        high_water_seq = seq_val
                except Exception:
                    pass
                await _send_json_text(raw_msg)

        async def _reader() -> None:
            while True:
                text = await websocket.receive_text()
                if text == "ping":
                    await _send_json_text(json.dumps({"type": "pong"}))

        writer_task = asyncio.create_task(_writer())
        reader_task = asyncio.create_task(_reader())
        done, pending = await asyncio.wait(
            {writer_task, reader_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        for task in done:
            exc = task.exception()
            if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                logger.debug("WS task ended with exception: %s", exc)
    except WebSocketDisconnect:
        pass
    finally:
        hub.unregister(match_key, queue)
